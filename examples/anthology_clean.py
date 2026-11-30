#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""REFERENCE EXAMPLE — anthology / edited-volume cleanup, worked end to end on
a German multi-author psychotherapy volume (2016, ~23 contributed chapters).
The per-book data below is invented placeholder data of the same shape. Copy
into the work dir, adapt the per-book data, run.

Why this exists alongside clean_template.py: a multi-author Sammelband has one
`page-XX-0` anchor per contributed chapter, each with its own `Literatur` and its
own footnotes (restarting at 1). So we split at the anchors (not by heading
strings), re-level each chapter's headings by their numbering, drop running-header
artifacts, and convert footnotes per-chapter (the in-text refs are bare digits).
The DROP / BYLINE / SUBTITLE / STEMS sets and the ad-split are this book's
specifics — replace them; the machinery below is reusable.

NOTE (convention change since this example was written): write chapter files
as ASCII slugs (NN-slug.md) and carry the readable TOC label in the chapter's
"title" field in description.json — see slugify()/the description.json update
in clean_template.py and SKILL.md step 5. When adapting this script, make
STEMS slugs and emit the titles alongside."""
import os
import re

SRC = "<Book>.md"   # point at the pdf2epub markdown (or pdf2epub-source/<Book>.md)

# ---------------------------------------------------------------------------
# Per-book data
# ---------------------------------------------------------------------------

# Lost-space corrections (curated from audit). The )letter cases in this book
# were ALL legitimate hyphenated insertions ((Fach-)Psychotherapie etc.).
GLUED = {
    "denVater": "den Vater",
    "MiKroskop": "Mikroskop",
    "Bottom-upStrategie": "Bottom-up-Strategie",
    # compound-ellipsis glues whose first element does NOT end in -s
    "Kinderund": "Kinder- und",
    "Affektund": "Affekt- und",
    "Tiefenund": "Tiefen- und",
    "Schreiund": "Schrei- und",
    "Sichtund": "Sicht- und",
}

# Structural / footnote pre-fixes applied to raw text BEFORE the regex passes.
SPECIAL = [
    # lowercase glue that hides behind a parenthetical insertion
    ("Rück(en)haltgeben", "Rück(en)halt geben"),
    # a dead URL with "$cms$" — markdown unescapes \$..\$ and mark2epub then
    # turns it into MathML (epubcheck OPF-014). URL-encode the dollars.
    (r"files/\$cms\$/", "files/%24cms%24/"),
]

# Applied AFTER the punctuation regexes, to repair URLs the generic regexes split.
POST = [
    ("publikationen, did=", "publikationen,did="),
]

# Running-header artifacts (author name / repeated chapter title OCR'd into the
# middle of a Literatur list). Dropped. (Bylines are italic *Name* and survive.)
DROP = {
    "Peter Lang", "Anna Weber", "Karl Meier", "Eva Roth",
    "Jan Becker",
    "Titel des dreizehnten Kapitels",
}

# Byline headings -> plain italic paragraph.
BYLINE = {
    "*Mari Lindqvist*", "*Antonia Berger-Koch*",
    "*Paula Vogt, Sabine Maurer & Anja Wolf*", "*Thomas Keller*",
}

# Chapter subtitles that arrived as headings -> bold subtitle paragraph.
SUBTITLE = {
    "Theoretische Grundlagen, Praxis und Anwendungen",
    "Der Therapeutin über die Schultern geschaut",
    "Krisen als Ausdruck eines Mehrgenerationen-Konflikts",
    "Grundlagen und Praxis einer bindungsbasierten Therapie",
    "Ein Fallbeispiel aus der Krisenbegleitung",
    "Konzept und Leitfaden eines fundierten Behandlungsansatzes",
    "Die Entwicklung aus der Sicht der Methode ABC (ABC)[^1]",
    "Entspannung im therapeutischen Prozess mit Eltern und Kindern",
    "Warum es sich lohnt, früh zu investieren",
}

TOPLEVEL = {"Literatur", "Glossar", "Literatur zur Entspannung"}

# Unnumbered but clearly parallel subsections -> ### (consistency across a group).
NORM3_RE = [
    re.compile(p) for p in (
        r"^Punkt \d", r"^Beispiel\b", r"^Fallvignette\b", r"^Fallbeispiel\b",
        r"^Prinzip \d", r"^Exkurs\b", r"^Anna \(", r"^Der Fall\b",
        r"^\d+\. Stunde\b",
        r"^(Erste|Zweite|Dritte|Vierte|Fünfte|Sechste|Siebente|Siebte|Achte|Neunte|Zehnte)\b.*Episode",
    )
]

# Output filename stems in document/reading order (= TOC labels). No '.' (mark2epub
# splits the stem on the first '.'); en-dash -> '-' in filenames.
STEMS = [
    "02 Geleitwort",
    "03 Einleitung",
    "04 Erstes Kapitel - Titel des ersten Beitrags",
    "05 Zweites Kapitel - Titel des zweiten Beitrags",
    "06 Drittes Kapitel - Titel des dritten Beitrags",
    # ... one stem per contributed chapter, in reading order ...
    "23 Letztes Kapitel - Titel des letzten Beitrags",
    "24 Die Autorinnen und Autoren",
]

# The publisher's ad for another title, appended after the last chapter.
AD_FIRST_AUTHOR = "Erika Muster"                 # first line of the ad block
AD_AUTHORS = "Erika Muster, Max Beispiel, Anna Probe"
AD_TITLE = "Titel des beworbenen Buches – Untertitel"

UNUSED_IMG = re.compile(r"^!\[\]\(_page_(?:0_Picture_4|458_Picture_[67])\.jpeg\)\s*$")

# ---------------------------------------------------------------------------
# Generic text transforms
# ---------------------------------------------------------------------------
text = open(SRC, encoding="utf-8").read()

for old, new in SPECIAL:
    if old not in text:
        print("WARNING: special-case not found:", old[:50])
    text = text.replace(old, new)

for key in sorted(GLUED, key=len, reverse=True):
    text = text.replace(key, GLUED[key])

# normalise unclosed <br> from table cells to XHTML-valid <br/> (else epubcheck
# RSC-016 fatal: "br must be terminated by </br>").
text = re.sub(r'<br\s*/?>', '<br/>', text)

# compound ellipsis with Fugen-s: "Beziehungsund" -> "Beziehungs- und",
# "Geburtsoder" -> "Geburts- oder". {4,}s excludes "gesund"; trailing space
# pins the conjunction (so "Gesundheit", "Muttermund", "aufgrund" are safe).
text = re.sub(r'([A-Za-zäöüÄÖÜ]{4,}s)(und|oder) ', r'\1- \2 ', text)

# Footnotes are handled per-chapter (see convert_footnotes) so that a chapter with
# no footnote *definitions* never produces stray refs from incidental glued digits
# (e.g. the publisher "Verlag4 GmbH", or »7-Schritte«).

# punctuation glue, URL-masked so we never split a link
URL_RE = re.compile(r'(https?://\S+|www\.\S+)')
_urls = []
def _mask(m):
    _urls.append(m.group(0))
    return "\x00U%d\x00" % (len(_urls) - 1)
text = URL_RE.sub(_mask, text)
text = re.sub(r'([a-zäöüß]{3,})\.([A-ZÄÖÜ])', r'\1. \2', text)
text = re.sub(r'([a-zäöüß]),([A-Za-zäöüßÄÖÜ0-9])', r'\1, \2', text)
text = re.sub(r'([a-zäöüß]);([a-zäöüß])', r'\1; \2', text)
text = re.sub(r'\x00U(\d+)\x00', lambda m: _urls[int(m.group(1))], text)

for old, new in POST:
    text = text.replace(old, new)

# collapse runs of >=2 spaces left by removed anchors
text = re.sub(r'(?<=\S)  +(?=\S)', ' ', text)

# ---------------------------------------------------------------------------
# Locate chapter anchors, then strip spans
# ---------------------------------------------------------------------------
lines = text.split("\n")
anchors = []
for i, l in enumerate(lines):
    m = re.match(r'^#\s+<span id="page-\d+-0"></span>\s*(.*?)\s*$', l)
    if m:
        anchors.append((i, m.group(1)))
print("anchors:", len(anchors))
assert len(anchors) == len(STEMS), "anchor/stem count mismatch"

lines = [re.sub(r'<span id="page-\d+-\d+"></span>', '', l) for l in lines]

# ---------------------------------------------------------------------------
# Heading re-leveling
# ---------------------------------------------------------------------------
def strip_emph(s):
    s = s.strip()
    while True:
        m = (re.match(r'^\*\*(.*)\*\*$', s) or re.match(r'^\*(.*)\*$', s)
             or re.match(r'^_(.*)_$', s))
        if not m:
            return s
        s = m.group(1).strip()


def process_body(body):
    out = []
    for line in body:
        m = re.match(r'^(#{1,6})\s+(.*?)\s*$', line)
        if not m:
            out.append(line)
            continue
        hashes, core = m.group(1), m.group(2).strip()
        if core in DROP:
            continue
        if core in BYLINE:
            out.append(core)              # already *Name*
            continue
        bare = strip_emph(core)
        if bare in SUBTITLE:
            out.append("**" + bare + "**")
        elif bare in TOPLEVEL:
            out.append("## " + bare)
        elif re.match(r'^\d+\.\d+\.\d+', bare):
            out.append("#### " + bare)
        elif re.match(r'^\d+\.\d+(?!\d)', bare):
            out.append("### " + bare)
        elif re.match(r'^\d+(\s|$)', bare):
            out.append("## " + bare)
        elif any(rx.match(bare) for rx in NORM3_RE):
            out.append("### " + bare)
        else:
            lvl = max(2, len(hashes))     # demote stray H1, strip emphasis
            out.append("#" * lvl + " " + bare)
    return out


# In-text footnote refs lost their <sup> and became bare digits glued to a word
# ("Arbeit.1", "Prozess«.2", "Sicherheit3", "%.1", "ABC2", "XYZ1"). Restored
# per-chapter and restricted to numbers that actually have a definition here.
_CLOSE = r'a-zäöüß«”"\)'            # tier-1 conservative: lowercase / closing quote / )
_ABBR = (r'(?<!Abb)(?<!Tab)(?<!Kap)(?<!Nr)(?<!Bd)(?<!Vol)(?<!Aufl)(?<!Art)'
         r'(?<!Abs)(?<!Pkt)')


def convert_footnotes(s):
    defs = sorted(set(re.findall(r'^\*\*<sup>(\d+)</sup>\*\*', s, flags=re.M)), key=int)
    # tier 1 — conservative glue (single digit; lookahead bars years/multi-digit)
    for n in defs:
        s = re.sub(_ABBR + r'(?<=[' + _CLOSE + r'])\.(' + n + r')(?![\d.\w])',
                   r'.<sup>\1</sup>', s)
        s = re.sub(r'(?<=[' + _CLOSE + r'])(' + n + r')(?![\d.\w])',
                   r'<sup>\1</sup>', s)
    # convert defs + refs to [^n]
    s = re.sub(r'^\*\*<sup>(\d+)</sup>\*\*\s*', r'[^\1]: ', s, flags=re.M)
    s = re.sub(r'<sup>(\d+)</sup>', r'[^\1]', s)
    # tier 2 — for any def still lacking a ref, the first liberally-glued digit
    # (after %/;/uppercase acronym etc.); restricted to the missing number.
    have = set(re.findall(r'\[\^(\d+)\](?!:)', s))
    for n in defs:
        if n in have:
            continue
        # [^\s\d.] before the optional period keeps section numbers (2.1, 4.4.1)
        # from being mistaken for a ref, while %.1 / Arbeit.1 still match.
        m = re.search(r'(?<=[^\s\d.])(\.?)(?<!\[\^)(' + n + r')(?![\d.\w\]])', s)
        if m:
            s = s[:m.start()] + m.group(1) + '[^' + n + ']' + s[m.end():]
        else:
            print("  WARN: footnote", n, "ref not found")
    return s


def tidy(s):
    # No footnote renumbering: each chapter's notes are already sequential 1..k,
    # and renumbering corrupts the mapping whenever a ref is (still) missing.
    s = re.sub(r'\n{3,}', '\n\n', s).strip() + "\n"
    return s


def write_chapter(stem, title, body):
    # title is fed through too: some chapter titles carry a footnote ref (Themen1)
    ch = convert_footnotes("# " + title + "\n" + "\n".join(body)).split("\n")
    out = [ch[0], ""] + process_body(ch[1:])
    open(stem + ".md", "w", encoding="utf-8").write(tidy("\n".join(out)))


# ---------------------------------------------------------------------------
# Split & write
# ---------------------------------------------------------------------------
for k, (idx, title) in enumerate(anchors):
    start = idx + 1
    end = anchors[k + 1][0] if k + 1 < len(anchors) else len(lines)
    body = lines[start:end]
    stem = STEMS[k]

    if k == len(anchors) - 1:            # last chapter: split off ad + back cover
        cut = next((j for j, l in enumerate(body)
                    if l.strip().startswith(AD_FIRST_AUTHOR)), None)
        if cut is None:
            print("WARNING: ad start not found")
        else:
            ad_raw, body = body[cut:], body[:cut]
            ad = ["# " + AD_TITLE, ""]
            for l in ad_raw:
                s = l.strip()
                if s.startswith(AD_FIRST_AUTHOR):
                    ad.append("*" + AD_AUTHORS + "*")
                elif re.match(r'^#\s', l):
                    continue
                elif UNUSED_IMG.match(l):
                    continue
                else:
                    ad.append(l)
            open("25 " + AD_TITLE + " (Verlagsanzeige).md",
                 "w", encoding="utf-8").write(tidy("\n".join(ad)))

    write_chapter(stem, title, body)

print("wrote", len(anchors), "chapters + ad")
