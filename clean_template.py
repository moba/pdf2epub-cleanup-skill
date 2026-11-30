#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TEMPLATE — copy into the book's work dir as clean.py, fill the FILL-IN
sections from audit.py, then run:  python3 clean.py

It writes one markdown file per chapter as an ASCII slug (NN-slug.md) and
updates description.json's "chapters" with {"markdown": slug, "title": label}
pairs — the title is the TOC label, so filenames stay warning-free (PKG-010).
The machinery below the FILL-IN block is generic and safe; you normally only
edit the FILL-IN block. Tuned for German (umlaut-aware)."""
import json
import os
import re
import unicodedata

# ===========================================================================
# FILL-IN  (everything in this block is per-book; derive it from audit.py)
# ===========================================================================

SRC = "REPLACE_WITH_BOOK.md"

# 1) Lost-space corrections: full glued token -> corrected text.
#    Include EVERY internal split for multi-glue tokens.
GLUED = {
    # "JanBecker": "Jan Becker",
    # "meinerAbwesenheitfür": "meiner Abwesenheit für",
    # "denfolgenden": "den folgenden",
    # "(2015)in": "(2015) in",
}

# 2) Bibliography / page-break reassembly: exact (old, new) on raw text.
SPECIAL = [
    # ("...split title. Hei-\n- Other, X. (1999)...\n\ndelberg: Verlag.",
    #  "...split title. Heidelberg: Verlag.\n- Other, X. (1999)..."),
]

# 3) Headings.  H1 = chapter starts (each becomes its own file).
#    Give (source-heading-text, chapter-title). The title becomes the TOC
#    label (via description.json "title"); the filename is auto-generated as
#    an ASCII slug with a 2-digit order prefix.
H1 = [
    # ("Vorwort", "Vorwort"),
    # ("1 Some Chapter – Subtitle", "1 Some Chapter – Subtitle"),
    # ("Literatur", "Literatur"),
]
H2 = set()      # real section titles -> "## "
H3 = set()      # real subsection titles -> "### "
FALSE = set()   # lead-ins mis-tagged as headings -> demote to plain paragraph

# 4) Body range + front/back matter.
START_HEADING_RE = r"^##\s+Vorwort\s*$"   # first body heading
BACK_MARKER = None                          # exact line where back-matter ads start, or None

def write_front_and_back(backmatter_lines):
    """Write titelei.md (imprint/colophon/epigraph) and any 'Über die Autorin'.
    Returns ([(filename, title)] front, [(filename, title)] back) for the
    chapter list. Edit the literals below for this book. Pull bio/blurb out of
    backmatter so you don't retype (and inherit the global text fixes)."""
    titelei = """# REPLACE Title

**REPLACE subtitle**

REPLACE Author

---

REPLACE imprint / copyright / ISBNs (use <br/> for intra-block line breaks)

---

> REPLACE epigraph.
>
> — REPLACE source
"""
    open("titelei.md", "w", encoding="utf-8").write(titelei)
    front, back = [("titelei.md", "Titelei")], []
    # Example back-matter extraction (delete if not needed):
    # def find(prefix):
    #     return next(l.strip() for l in backmatter_lines if l.startswith(prefix))
    # bio = find("Author Name, ")
    # open("ueber-die-autorin.md", "w", encoding="utf-8").write(
    #     "# Über die Autorin\n\n![Porträt der Autorin](images/author.jpg)\n\n" + bio + "\n")
    # back.append(("ueber-die-autorin.md", "Über die Autorin"))
    return front, back

# ===========================================================================
# GENERIC MACHINERY  (rarely needs editing)
# ===========================================================================
text = open(SRC, encoding="utf-8").read()

# 1. structural special-cases first (so later passes see clean text)
for old, new in SPECIAL:
    if old not in text:
        print("WARNING: special-case not found:", old[:60], "...")
    text = text.replace(old, new)

# 2. glued words, longest key first (avoids partial-overlap)
for key in sorted(GLUED, key=len, reverse=True):
    text = text.replace(key, GLUED[key])

# 3. page-anchor spans (rejoins words split across page breaks)
text, n_spans = re.subn(r'<span id="page-\d+-\d+"></span>', "", text)

# 4. footnotes: <sup>N</sup> + **<sup>N</sup>** defs -> [^N].  NOTE: pdf2epub
#    usually strips <sup> from the in-text *ref*, leaving a bare glued digit
#    ("Arbeit.1", "Sicherheit3"). This pass only catches refs still in <sup>;
#    for bare-digit refs use convert_footnotes() from examples/anthology_clean.py.
text = re.sub(r'^\*\*<sup>(\d+)</sup>\*\*\s*', r'[^\1]: ', text, flags=re.M)
text = re.sub(r'<sup>(\d+)</sup>\s*([,.])', r'[^\1]\2', text)
text = re.sub(r'<sup>(\d+)</sup>', r'[^\1]', text)

# 5. unclosed <br> from table cells -> valid XHTML (else epubcheck RSC-016 fatal)
text = re.sub(r'<br\s*/?>', '<br/>', text)

# 6. punctuation glue (safe: >=3 lowercase before '.', uppercase after, etc.),
#    with http/www URLs masked so links are never split.
_urls = []
text = re.sub(r'(https?://\S+|www\.\S+)',
              lambda m: _urls.append(m.group(0)) or "\x00U%d\x00" % (len(_urls) - 1),
              text)
text = re.sub(r'([a-zäöüß]{3,})\.([A-ZÄÖÜ])', r'\1. \2', text)
text = re.sub(r'([a-zäöüß]),([A-Za-zäöüßÄÖÜ0-9])', r'\1, \2', text)
text = re.sub(r'([a-zäöüß]);([a-zäöüß])', r'\1; \2', text)
text = re.sub(r'\x00U(\d+)\x00', lambda m: _urls[int(m.group(1))], text)

# 7. collapse runs of >=2 spaces left by removed anchors
text = re.sub(r'(?<=\S)  +(?=\S)', ' ', text)

lines = text.split("\n")
H1_MAP = dict(H1)


def core_of(line):
    m = re.match(r'^(#{1,6})\s+(.*?)\s*$', line)
    if not m:
        return None
    t = m.group(2).strip()
    return re.sub(r'^\*\*(.*?)\*\*$', r'\1', t).strip()


start = next(i for i, l in enumerate(lines) if re.match(START_HEADING_RE, l))
back = (next(i for i, l in enumerate(lines) if l.strip() == BACK_MARKER)
        if BACK_MARKER else len(lines))
body, backmatter = lines[start:back], lines[back:]

files, order, cur = {}, [], None
for line in body:
    c = core_of(line)
    if c is not None:
        if c in H1_MAP:
            cur = H1_MAP[c]; files[cur] = ["# " + c]; order.append(cur); continue
        if c in H2:
            files[cur].append("## " + c); continue
        if c in H3:
            files[cur].append("### " + c); continue
        if c in FALSE:
            files[cur].append(c); continue
        print("WARNING: unclassified heading:", repr(line))
    files[cur].append(line)


def renumber_footnotes(s):
    seen = []
    for m in re.finditer(r'\[\^(\d+)\](?!:)', s):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    mp = {o: str(i + 1) for i, o in enumerate(seen)}
    return re.sub(r'\[\^(\d+)\](:?)',
                  lambda m: "[^%s]%s" % (mp.get(m.group(1), m.group(1)), m.group(2)),
                  s) if mp else s


def tidy(stem):
    s = renumber_footnotes("\n".join(files[stem]))
    s = re.sub(r'\n{3,}', '\n\n', s).strip() + "\n"
    if stem == "Literatur":                 # tight bibliography list
        out = []
        for l in s.split("\n"):
            if l.strip() == "" and out and out[-1].startswith("- "):
                continue
            out.append(l)
        s = "\n".join(out).replace("# Literatur\n- ", "# Literatur\n\n- ")
    return s


def slugify(title):
    t = unicodedata.normalize("NFKD", title)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("ß", "ss")
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return t or "kapitel"


body_chapters = []
for i, stem in enumerate(order, 1):
    fname = "%02d-%s.md" % (i, slugify(stem))
    open(fname, "w", encoding="utf-8").write(tidy(stem))
    body_chapters.append((fname, stem))

front, backfiles = write_front_and_back(backmatter)
chapters = front + body_chapters + backfiles

# Update description.json's chapter list (titles become the TOC labels).
# Everything else (metadata, cover_image, accessibility) is edited by hand.
if os.path.exists("description.json"):
    d = json.load(open("description.json", encoding="utf-8"))
    d["chapters"] = [{"markdown": f, "css": "style.css", "title": t}
                     for f, t in chapters]
    json.dump(d, open("description.json", "w", encoding="utf-8"),
              indent=2, ensure_ascii=False)
    print('description.json chapters updated — now set "bodymatter": true on '
          'the first content chapter and fill metadata/accessibility (SKILL.md step 5)')
else:
    print("description.json not found — create it with these chapters:")
    print(json.dumps([{"markdown": f, "css": "style.css", "title": t}
                      for f, t in chapters], indent=2, ensure_ascii=False))

print("page anchors removed:", n_spans)
print("chapter files:", [f for f, _ in chapters])
