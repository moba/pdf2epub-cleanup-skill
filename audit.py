#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only inventory of a pdf2epub markdown file.

Usage:  python3 audit.py "<Book>.md"

Prints every artifact and the per-book judgment calls needed to fill in
clean_template.py. Modifies nothing. The glue/heading regexes are tuned for
German books (umlaut-aware); adjust the character classes for other
languages. The anthology signal, scan-boilerplate, pseudo-heading and image
sections are language-agnostic and also cover English scans.
"""
import os
import re
import sys
from collections import Counter

if len(sys.argv) < 2:
    sys.exit("usage: python3 audit.py <book.md>")

text = open(sys.argv[1], encoding="utf-8").read()
lines = text.split("\n")
L = "[A-Za-zäöüßÄÖÜ]"        # word char
lc = "[a-zäöüß]"            # lower
uc = "[A-ZÄÖÜ]"            # upper

# words that look glued (lower->Upper) but are usually legitimate
LEGIT = re.compile(r"(Innen$|^[A-Z]{2,}|GmbH|^Mac|^Mc|TEC)")


def section(title):
    print("\n" + "=" * 4 + " " + title + " " + "=" * 4)


def uniq(rx):
    return sorted(set(re.findall(rx, text)))


section("page-anchor spans (removed automatically)")
print(len(re.findall(r'<span id="page-\d+-\d+"></span>', text)), "found")

section("anthology signal (anchor-split mode if edited volume)")
n_anchor = len(re.findall(r'<span id="page-\d+-0"></span>', text))
n_lit = sum(1 for l in lines if re.match(r"^#{1,6}\s+\**Literatur", l))
n_ref_en = sum(1 for l in lines
               if re.match(r"^#{1,6}\s+\**(References|Bibliography|Works Cited)\b", l))
print(f"chapter anchors (page-N-0): {n_anchor}   'Literatur' headings: {n_lit}"
      f"   English References/Bibliography headings: {n_ref_en}")
if n_lit > 1:
    print("-> looks like an EDITED VOLUME — use anchor-split mode (see SKILL.md)")
elif n_ref_en > 1:
    print("-> multiple English reference lists found. Scanned books have no "
          "page-N-0 anchors, so this alone does NOT mean anchor-split mode — "
          "it's just as likely a SINGLE author's collected papers/essays, each "
          "with its own References (see the single-author collected-papers case in SKILL.md). "
          "Check the printed TOC: one contributor byline per chapter and a "
          "flat chapter list -> still single-work classification, just with "
          "a #### References near the end of each chapter file.")
else:
    print("-> single work — template's heading classification is fine")

section("page-break paragraph splits (OCR scans WITHOUT page anchors)")
n_anchors_any = len(re.findall(r'<span id="page-\d+-\d+"></span>', text))


def is_plain_text(l):
    return l and not l.lstrip().startswith(("#", "|", "![", "---", "- ", "• ")) \
        and not re.match(r"\*\*Abbildung", l)


hyph = [(i, l) for i, l in enumerate(lines, 1)
        if is_plain_text(l) and re.search(rf"{L}-(\*\*)?$", l.rstrip())]
sent = []
for i, l in enumerate(lines, 1):
    if not is_plain_text(l) or not re.search(rf"({lc}|,)(\*\*)?$", l.rstrip()):
        continue
    nxt = next((x for x in lines[i:] if x.strip()), "")
    if nxt.lstrip().startswith(("- ", "• ")):
        continue                       # list lead-in ("wir wissen heute," -> "- dass …")
    if nxt and (nxt.lstrip("*»›\" ")[:1].islower()):
        sent.append((i, l))
print(f"{len(hyph)} paragraphs end mid-word ('-'), "
      f"{len(sent)} end mid-sentence with lowercase continuation")
for i, l in (hyph + sent)[:20]:
    print(f"{i:5}: …{l.rstrip()[-60:]}")
if n_anchors_any == 0 and (len(hyph) + len(sent)) > 10:
    print("  !! NO page anchors + many splits -> OCR-scanned dump: every PDF "
          "page boundary\n  became a paragraph break. Use the vocabulary-driven "
          "joiner (examples/ocr_pagebreak_join.py).")

section("two-column interleave scrambling (SILENT — epubcheck can't see it)")
# On a two-column page OCR sometimes reads ACROSS the gutter, alternating one
# line from each column into a single stream. Every word stays real and the
# markdown stays valid, so no automated check catches it. The tell is a
# hyphenated word fragment stranded INSIDE a line — a normal page-break split
# puts that hyphen at the END of the line.
# ...but NOT a coordinated compound ellipsis or a range, both correct in
# either language ("peri- und postnatale", "frauen- und familienzentriert",
# "zwei- bis dreistündigen", "pre- and postnatal") — there the hyphen is
# followed by a conjunction or range word.
CONJ = (r"(?:und|oder|bzw|beziehungsweise|sowie|wie|noch|als|bis"
        r"|and|or|to)\b")
mid_hyph = [(i, l) for i, l in enumerate(lines, 1)
            if is_plain_text(l)
            and re.search(rf"{L}{{2,}}- (?!{CONJ})[a-zäöüß]{{2,}}", l)
            and not re.search(rf"{L}-(\*\*)?$", l.rstrip())]
# A table row whose cells are word-salad. NOTE: a scrambled cell holds exactly
# the same words as the correct one, so word-length/frequency stats can never
# separate them — only ORDER can. Cheapest reliable signal: a phrase that ends
# (or begins) on a function word, which almost never happens in real prose but
# happens constantly once the word order is shuffled.
TAIL_STOP = {"a", "an", "the", "of", "to", "for", "in", "on", "at", "and",
             "or", "with", "as", "by", "from", "that", "is", "are", "was",
             "were", "und", "oder", "der", "die", "das", "von", "mit", "für"}
HEAD_STOP = {"of", "to", "for", "and", "or", "as", "by", "from", "an",
             "with", "that", "und", "oder", "von", "mit"}
scrambled_rows = []
for i, l in enumerate(lines, 1):
    if not l.startswith("|") or set(l.strip()) <= set("|- :"):
        continue
    for cell in [c.strip() for c in l.strip().strip("|").split("|")]:
        w = re.findall(r"[^\W\d_]+", cell.lower())
        if len(w) >= 5 and (w[-1] in TAIL_STOP or w[0] in HEAD_STOP):
            scrambled_rows.append((i, l))
            break
if mid_hyph or scrambled_rows:
    if mid_hyph:
        print(f"{len(mid_hyph)} line(s) with a MID-LINE hyphen fragment:")
        for i, l in mid_hyph[:8]:
            print(f"{i:5}: {l.strip()[:100]}")
    if scrambled_rows:
        print(f"{len(scrambled_rows)} table row(s) that look word-scrambled "
              "(one bad cell => assume the whole table is):")
        for i, l in scrambled_rows[:6]:
            print(f"{i:5}: {l.strip()[:100]}")
    print("  -> RENDER the printed page (pypdfium2) and retype from the image: "
          "the text alone\n     cannot be unscrambled, because the column "
          "boundaries are exactly what was lost.\n     Put the fix in clean.py "
          "as a POST/POST_TABLE replace, not just in the output.")
else:
    print("none detected (heuristic, not proof — still read the tables by eye)")

section("OCR damage spot-checks (scanned books)")
bad_heads = [(i, l) for i, l in enumerate(lines, 1)
             if re.match(r"^#{1,6}\s", l) and re.search(
                 r"^#{1,6}\s+\**(?:[ivxlgoIO]+\.|\d+[-. ][ivxlgoIO]+\b|\d+ \d+\b|[IO]+\.[IO\d]+)",
                 l)]
if bad_heads:
    print("heading numbers with letter/digit OCR confusion (i->1, g->9, io->10,"
          " '4 4'->4.4) — verify against the printed TOC:")
    for i, l in bad_heads:
        print(f"{i:5}: {l[:80]}")
for rx, hint in ((r"\blch\b", "lch -> Ich (l/I confusion, often after '>')"),
                 (r"\bls\b", "ls -> als/is"),
                 (r"\bseif\b", "seif -> self (English titles)"),
                 (r"\\/", r"\/ -> M (e.g. \/faße -> Maße)"),
                 (r"[a-zäöü]\^", "^ -> eaten '.‹' quote close"),
                 (rf"{lc}fuhren\b|\bverfugen\b", "u -> ü dropped umlaut")):
    hits = re.findall(rx, text)
    if hits:
        print(f"  {len(hits):3}x  {hint}")

section("inner quotes ›…‹ OCR'd as >…< (and unbalanced leftovers)")
pairs = re.findall(r">[^<>\n]{2,200}<", text)
_t = re.sub(r"<[^<>\n]*>", "", text)          # drop HTML tags / <URL> forms
_t = re.sub(r">[^<>\n]{2,200}<", "", _t)      # drop the quote pairs
print(f"{len(pairs)} >…< pairs (convert to ›…‹)   "
      f"lone '>': {_t.count('>')}  lone '<': {_t.count('<')} "
      "(unbalanced: OCR ate the closing mark — often as 'e'(.‹), 'h'(!‹), "
      "'s'(‹), '^'(.‹); repair by hand)")
for p in pairs[:8]:
    print("  ", p[:70])

section("library/archive scan boilerplate (drop — not book content)")
boiler_rx = (
    r"Digitized by the Internet Archive",
    r"with funding from [A-Z]",
    r"\bKahle/Austin Foundation\b",
    r"^[A-Z]{1,3}\s?\d+(\.\d+)?\s*\.?[A-Z]\d+\s+\d{4}$",   # LoC call number, e.g. "XY 123.4 .A567 2008"
    r"^\s*\d{1,3}\s*$",                                     # lone scanned page-number line
)
boiler_hits = sorted({i for rx in boiler_rx for i, l in enumerate(lines, 1)
                       if re.search(rx, l)})
for i in boiler_hits:
    print(f"{i:5}: {lines[i - 1][:80]}")
print("  -> scanning-service credits and library call numbers (e.g. an "
      "Internet Archive '\"Digitized by...\" / \"funding from...\"' line, or a "
      "Library of Congress call number like 'XY 123.4 .A567 2008') are scan "
      "artifacts, not book content — delete them, same treatment as the "
      "printed TOC table.")

section("isolated single characters (possible OCR 'I' misreads in dialogue)")
n_pipe = len(re.findall(r"(?<!\S)\|(?!\S)", text))
n_bang_colon = len(re.findall(r"[A-Za-z]+:!", text))
n_digit1 = len(re.findall(r"(?<!\S)1(?!\S)", text))
n_doubled_apos = len(re.findall(r"''m\b", text))
n_ill = len(re.findall(r"\bIll\b", text))
print(f"bare '|': {n_pipe}   ':!' after a speaker label: {n_bang_colon}   "
      f"standalone digit '1': {n_digit1}   \"''m\": {n_doubled_apos}   "
      f"bare 'Ill': {n_ill}")
rare = Counter(re.findall(r"(?<!\S)[A-Za-z](?!\S)", text))
for tok in ("a", "A", "I"):
    rare.pop(tok, None)
if any((n_pipe, n_bang_colon, n_digit1, n_doubled_apos, n_ill)) or rare:
    print("  -> a scanned book with dialogue/transcripts often OCRs the "
          "capital pronoun \"I\" as a pipe, an '!' after a speaker colon, the "
          "digit '1', or a doubled apostrophe — read every hit above (and "
          "below) before replacing, since a bare pipe can also be a genuine "
          "markdown table row, and an isolated letter can be a real formula "
          "like 'A (body) + B (brain) + …'.")
if rare:
    print("  other isolated single letters (eyeball each):")
    for tok, n in rare.most_common():
        print(f"    {tok!r}: {n}")

section("possible headings emitted as plain (untagged) text")
pseudo = [(i, l) for i, l in enumerate(lines, 1)
          if re.match(r"^(Introduction by|About the) [A-Z]", l.strip())
          and not l.lstrip().startswith("#")]
for i, l in pseudo:
    print(f"{i:5}: {l[:80]}")
if pseudo:
    print(f"  -> {len(pseudo)} line(s) look like section headings (byline / "
          "back-matter labels) that pdf2epub emitted as plain paragraph text "
          "instead of '#...' — font-size heading detection is unreliable and "
          "sometimes drops the markup entirely, not just the level. Promote "
          "these to real headings by hand; grep the front-matter contributor "
          "list for names this regex might miss.")

section("HEADINGS — classify each as H1 / H2 / H3 / FALSE(lead-in) / DROP")
prev_level = 0
skips = []
for i, l in enumerate(lines, 1):
    m = re.match(r"^(#{1,6})\s", l)
    if m:
        print(f"{i:5}: {l}")
        level = len(m.group(1))
        if prev_level and level > prev_level + 1:
            skips.append((i, prev_level, level))
        prev_level = level
if skips:
    print(f"  !! {len(skips)} heading-level skip(s) (e.g. # -> ###): screen "
          "readers lose the outline. After classifying, compress levels so "
          "each file descends without gaps:")
    for i, a, b in skips[:10]:
        print(f"     line {i}: h{a} -> h{b}")

section("footnotes (<sup>N</sup> markers + **<sup>N</sup>** defs)")
n_def = n_mark = 0
for i, l in enumerate(lines, 1):
    if re.search(r"<sup>\d+</sup>", l):
        is_def = l.lstrip().startswith("**<sup>")
        n_def += is_def
        n_mark += not is_def
        print(f"{i:5} {'DEF ' if is_def else 'mark'}: {l[:90]}")
if n_def and not n_mark:
    print(f"  !! {n_def} defs but 0 <sup> in-text refs -> refs are likely BARE "
          "DIGITS glued to words. Use convert_footnotes() "
          "(examples/anthology_clean.py); verify every [^n]: has a [^n].")

section("images (content images need ALT TEXT for accessibility)")
n_noalt = 0
for m in re.finditer(r"!\[([^\]]*)\]\(([^)]*)\)", text):
    alt, path = m.groups()
    n_noalt += not alt.strip()
    print(" ", path, ("" if alt.strip() else "  !! no alt text"))
if n_noalt:
    print(f"  -> {n_noalt} image(s) without alt text. Write a short alt in the "
          "book's language for every content image (figures, diagrams); leave "
          "alt empty ONLY for decorative images you keep deliberately.")

section("image content triage (blank scan noise vs. text graphic vs. real figure)")
img_dir = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "images")
if os.path.isdir(img_dir):
    from PIL import Image
    import statistics
    blanks, graphics, photos = [], [], []
    for fn in sorted(os.listdir(img_dir)):
        if not fn.lower().endswith((".jpeg", ".jpg", ".png")):
            continue
        with Image.open(os.path.join(img_dir, fn)) as im:
            im = im.convert("L")
            im.thumbnail((200, 200))
            px = list(im.getdata())
        std = statistics.pstdev(px)
        (blanks if std < 5 else graphics if std < 25 else photos).append((fn, std))
    print(f"{len(blanks)} likely BLANK/scan-noise pages (std<5) — move to "
          "images/unused/ and delete their refs:")
    for fn, std in blanks:
        print(f"    {fn}  (std={std:.1f})")
    print(f"{len(graphics)} sparse text/graphic pages (std 5-25) — usually "
          "decorative dividers or logos; a std here from a real photo is rare "
          "but check a couple:")
    for fn, std in graphics:
        print(f"    {fn}  (std={std:.1f})")
    print(f"{len(photos)} likely real photos/figures (std>=25) — these need "
          "genuine alt text:")
    for fn, std in photos:
        print(f"    {fn}  (std={std:.1f})")
    print("  -> Grayscale-thumbnail pixel std-dev is a cheap triage, not proof —"
          " LOOK at a few from each bucket before acting (a full-bleed photo "
          "can have low variance; a dense diagram can have high variance). In "
          "OCR-scanned books roughly half of extracted 'Picture' regions are "
          "pure scanner noise on an otherwise blank page; the sparse-graphic "
          "bucket often turns out to be a decorative 'Chapter N' divider whose "
          "real title text belongs in a heading, not an unreadable image — "
          "see 'Decorative chapter-divider pages' in SKILL.md.")
else:
    print(f"  (no images/ dir next to the markdown at {img_dir!r} — skipped)")

section("tables (printed TOC etc. — usually dropped)")
tbl = [i for i, l in enumerate(lines, 1) if l.lstrip().startswith("|")]
print(f"{len(tbl)} table rows", (f"(lines {tbl[0]}–{tbl[-1]})" if tbl else ""))

section("math / blockquote / XHTML risks")
print("'$' occurrences:", text.count("$"), "(a $…$ pair -> MathML -> epubcheck OPF-014)")
print("unclosed <br> (need <br/>):", len(re.findall(r"<br\s*>", text)),
      "(RSC-016 FATAL if left)")
print("blockquote lines:", sum(1 for l in lines if l.startswith(">")))

section("GLUED candidates — lower→Upper  (review; build GLUED map)")
for t in uniq(rf"{L}*{lc}{uc}{L}*"):
    tag = "  (likely legit)" if LEGIT.search(t) else ""
    print(" ", t + tag)

section("GLUED candidates — long all-lowercase tokens 12–20 (eyeball for glues)")
for t in uniq(rf"\b{lc}{{12,20}}\b"):
    print(" ", t)

section("GLUED candidates — 'für' glued to preceding word")
for t in uniq(rf"{L}+für\b"):
    if t.lower() not in ("dafür", "hierfür", "wofür", "worüber"):
        print(" ", t)

section("punctuation glues (auto-fixed by template, shown for awareness)")
print(" .Word:", uniq(rf"{lc}{{3,}}\.{uc}{lc}+")[:30])
print(" ,word:", uniq(rf"{lc},{lc}{{2,}}")[:30])
print(" ;word:", uniq(rf"{lc};{lc}")[:30])

section(")letter and (YYYY)word glues — fix REAL ones, keep (re-)/(zweck-) forms")
print(" )x   :", uniq(r"\)" + L + L + r"+"))
print(" (yr)x:", uniq(r"\([0-9]{4}\)" + L + "+"))

section("possible merged / split bibliography entries")
for i, l in enumerate(lines, 1):
    if l.startswith("- ") and len(re.findall(r"\(\d{4}[a-z]?\)", l)) >= 2:
        print(f"{i:5} MERGED?: {l[:100]}")
    if l.startswith("- ") and l.rstrip().endswith("-"):
        print(f"{i:5} SPLIT? (ends with hyphen): {l[:100]}")
    if l and not l.startswith(("- ", "#", "|", ">")) and i > 1 \
            and lines[i - 2].startswith("- ") and not l[0].isupper() \
            and not l.startswith("!"):
        # a non-bullet, lowercase-initial continuation line near bullets
        pass

section("description.json metadata completeness")
_desc_path = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])),
                          "description.json")
if not os.path.exists(_desc_path):
    print(" no description.json next to the markdown — write one (see SKILL.md)")
else:
    import json
    try:
        _d = json.load(open(_desc_path, encoding="utf-8"))
    except Exception as e:                        # malformed = build will fail
        _d = None
        print(" UNREADABLE:", e)
    if _d is not None:
        _m = _d.get("metadata", {})
        # placeholders pdf2epub/mark2epub seed when nothing better is known
        PLACEHOLDER = {
            "dc:title": ("Untitled Document",),
            "dc:creator": ("Unknown Author",),
            "dc:publisher": ("PDF2EPUB",),
            "dc:rights": ("All rights reserved",),
        }
        for k in ("dc:title", "dc:creator", "dc:identifier", "dc:language",
                  "dc:publisher", "dc:date", "dc:rights", "dc:source",
                  "dc:description", "dc:subject"):
            v = _m.get(k)
            if not v:
                print(f" MISSING : {k}")
            elif not isinstance(v, str):
                print(f" NOT A STRING (build crashes): {k} = {type(v).__name__}")
            elif v in PLACEHOLDER.get(k, ()):
                print(f" PLACEHOLDER: {k} = {v!r}")
            elif k == "dc:language" and not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", v):
                print(f" SUSPECT : dc:language = {v!r} (want a BCP 47 tag like 'de')")
            elif k == "dc:description" and len(v) < 200:
                print(f" SHORT   : dc:description is {len(v)} chars (aim 400–900)")
            elif k == "dc:description" and ("<" in v or "\n" in v):
                print("  dc:description contains markup/newlines — must be one plain paragraph")
        for k in _m:
            if not k.startswith("dc:"):
                print(f" NON-DC KEY (invalid OPF element): {k}")
        _ch = _d.get("chapters", [])
        print(f" chapters: {len(_ch)}")
        if len(_ch) <= 1:
            print("  only one chapter file → the EPUB nav will have one entry;"
                  " split per chapter unless the book really is continuous")
        for c in _ch:
            if not isinstance(c, dict):
                print(f" CHAPTER NOT AN OBJECT (TypeError at build): {c!r}")
            elif not c.get("title"):
                print(f" NO TOC LABEL (falls back to filename): {c.get('markdown')}")
        if not any(isinstance(c, dict) and c.get("bodymatter") for c in _ch):
            print("  no chapter marked \"bodymatter\": true")

print("\nDone. Build clean.py from clean_template.py using the lists above.")
