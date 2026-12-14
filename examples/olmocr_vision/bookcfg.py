# -*- coding: utf-8 -*-
"""Per-book data for assemble.py / build_front.py — TEMPLATE.

Fill every REPLACE value from the folio audit and the book's printed Contents.
Everything book-specific lives here; the scripts themselves stay generic.
"""

# ---------------------------------------------------------------- source layout
OCR_DIR = "ocr_BOOK"                 # REPLACE: dir with olmocr.jsonl, vision300.jsonl, pages/
DUP = set()                          # REPLACE: PDF pages that are duplicate scans, e.g. {305, 306}
BODY = range(18, 385)                # REPLACE: PDF pages assembled into chapter files
ITALICS_FROM = 10                    # first PDF page where detected italics are applied


def roman(n):
    s = ""
    for v, r in [(10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]:
        while n >= v:
            s += r; n -= v
    return s


def folio(n):
    """PDF page -> printed folio (str) or None. REPLACE the offsets with the
    ones the folio audit measured; add one branch per offset jump (e.g. after
    removed duplicate pages)."""
    if n <= 1 or n in DUP:
        return None
    if n <= 27:                      # front matter: roman
        return roman(n - 1)
    return str(n - 27)               # body


def pdf(folio_num):
    """Printed body folio -> PDF page (inverse of folio() for the body)."""
    return folio_num + 27


# ---------------------------------------------------------------- chapters
# (printed folio, file, TOC label). Labels follow the printed Contents
# (title case, printed numbering kept). One entry per chapter file.
_CH = [
    (1, "01-chapter-one.md", "1. REPLACE First Chapter Title (Year)"),
    (16, "02-chapter-two.md", "2. REPLACE Second Chapter Title"),
    (353, "bibliography.md", "Bibliography"),
]

CHAPTERS = [
    # front-matter files start on roman folios; give the PDF page directly
    {"pdf": 18, "folio": "xvii", "file": "foreword.md", "title": "Foreword"},
] + [{"pdf": pdf(f), "folio": f, "file": fn, "title": t} for f, fn, t in _CH]
BODYMATTER_FILE = "01-chapter-one.md"   # first real content chapter (landmark)

# ---------------------------------------------------------------- headings
# exact block text -> level (2 = ##, 3 = ###); rules in assemble.heading_level
# cover the rest. Fill from heading_candidates.txt after a first run.
HEADINGS = {}
NOT_HEADINGS = {
    # "*Italic Subtitle Under A Heading*",    # a subtitle line set in italics
    # "Name Of Signatory",                     # a signature line that looks like a heading
}

# ---------------------------------------------------------------- repairs
SIDEBARS = {}                        # pdf page -> (y0, y1) of a boxed text sidebar (sidebar_boxes.py)
SPECIAL_PAGE = {}                    # pdf page -> replacement olmOCR text

# (old, new) on each rendered chapter file — e.g. a footnote mark both OCR
# engines missed, placed by hand from the page image:
SPECIAL_TEXT = [
    # ('…end of the quoted sentence."', '…end of the quoted sentence."[^7]'),
    # ('…where it had been appended."[^7]', '…where it had been appended."'),
]

# Whole-region replacements (file, start, end-inclusive, new markdown) for
# layouts that carry meaning and need retyping from the scan — e.g. a gloss
# printed *between the lines* of the main text: one block of <br/>-separated
# lines, gloss lines indented with two em spaces and in italics, underlines
# as <u>.
_E = "  "
REGION_FIXES = [
    # ("NN-chapter.md",
    #  "First main-text line of the passage,",
    #  "last main-text line of the passage.",
    #  "First main-text line of the passage,<br/>\n"
    #  + _E + "*first gloss line*<br/>\n"
    #  "second main-text line with an <u>underlined</u> word,<br/>\n"
    #  + _E + "*second gloss line*<br/>\n"
    #  "last main-text line of the passage."),
]

# ---------------------------------------------------------------- front/back matter
# Title page, imprint, dedication, epigraph, frontispiece — retype from the
# scan; put a pagebreak span at the start of each printed page.
TITLEPAGE_MD = """<span epub:type="pagebreak" role="doc-pagebreak" id="pi" aria-label="i"></span>

# REPLACE Title

**REPLACE Subtitle**

REPLACE Author / editors

---

<span epub:type="pagebreak" role="doc-pagebreak" id="pii" aria-label="ii"></span>REPLACE imprint<br/>
REPLACE copyright line<br/>
REPLACE ISBN
"""

CONTENTS_PDF_PAGES = range(10, 17)   # PDF pages of the printed Contents
# unnumbered Contents entries (front/back matter) followed by a page number
CONTENTS_FRONT_RE = r"^(Foreword.*?|Preface.*?|Introduction.*?|Bibliography|Index)"
# (printed folio, start of the first Contents line on that printed page);
# the first tuple's key is ignored (span goes at the top)
CONTENTS_PAGE_STARTS = [("ix", ""), ("x", "2\\. REPLACE first entry on p. x")]
# (PDF page, printed folio) for every page of the printed index
INDEX_PAGES = list(zip(range(386, 394), range(357, 365)))

METADATA = {
    "dc:title": "REPLACE Title: Subtitle",
    "dc:creator": "REPLACE Author",
    "dc:contributor": "REPLACE Editors (editors)",
    "dc:identifier": "isbn-REPLACE13DIGITS",
    "dc:language": "en",
    "dc:rights": "REPLACE © line as printed",
    "dc:publisher": "REPLACE Publisher",
    "dc:date": "REPLACE YYYY",
    "dc:source": "urn:isbn:REPLACE13DIGITS",
    "dc:subject": "REPLACE term; term; term",
    # dc:description is read from description.txt next to this file
}
A11Y_SUMMARY = ("This publication follows the reading order of the printed book, with a table "
                "of contents, structural navigation by chapter and section, page-break markers "
                "for the printed edition, linked footnotes and a linked index. Every content "
                "image has a text alternative.")
