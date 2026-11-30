"""Cross-OCR completeness check.

The pdf2epub markdown came from marker's own OCR; the PDF carries an
*independent* embedded text layer from a different engine.  Diffing the two at
token level finds content that marker's OCR dropped outright (e.g. passages a
previous reader's highlighter made unreadable), which no single-source check
can see.  Character-level disagreement between the two engines is constant
noise, so only long PDF-side gaps are reported.

    python3 xocr_diff.py <book.pdf> <workdir> <skip-leading-pdf-pages>
"""
import difflib
import glob
import os
import re
import sys

import pypdfium2 as pdfium

pdf, workdir, skip = sys.argv[1], sys.argv[2], int(sys.argv[3])
MIN = int(sys.argv[4]) if len(sys.argv) > 4 else 8

d = pdfium.PdfDocument(pdf)
pages = [d[i].get_textpage().get_text_bounded() for i in range(len(d))]
pdftxt = "\n".join(pages[skip:])
out = "\n".join(open(f, encoding="utf-8").read()
                for f in sorted(glob.glob(os.path.join(workdir, "[0-9]*.md"))))


def norm(s):
    s = re.sub(r"!\[[^\]\n]*\]\([^)\n]*\)", " ", s)       # alt text is ours
    s = re.sub(r"\[\^\d+\]:?", " ", s)                # footnote markers
    s = re.sub(r"<[^>\n]{1,60}>", " ", s)
    s = s.replace("", "")                       # line-break hyphen mark
    s = s.replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    return re.sub(r"[^A-Za-z0-9]+", " ", s).lower().split()


A, B = norm(pdftxt), norm(out)
print("pdf tokens %d   output tokens %d" % (len(A), len(B)))
# running headers + folios are printed furniture the EPUB drops on purpose;
# a gap made only of those words is not a content loss.
HEADERWORDS = set()
for f in sorted(glob.glob(os.path.join(workdir, "[0-9]*.md"))):
    first = open(f, encoding="utf-8").readline()
    HEADERWORDS |= set(norm(first))
HEADERWORDS |= set(norm(os.path.basename(pdf)))
# generic furniture words; add the book's own running-head words here
HEADERWORDS |= {"chapter", "part", "courtesy", "of", "the", "and", "inc",
                "publications"}


def furniture(toks):
    rest = [t for t in toks if not t.isdigit() and t not in HEADERWORDS]
    return len(rest) <= 2


sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
big = []
for tag, i1, i2, j1, j2 in sm.get_opcodes():
    if tag == "equal":
        continue
    if tag == "delete" and i2 - i1 >= MIN and not furniture(A[i1:i2]):
        big.append(("DEL %d" % (i2 - i1),
                    " ".join(A[max(0, i1 - 6):i2 + 6])))
    elif (tag == "replace" and (i2 - i1) - (j2 - j1) >= MIN
          and not furniture(A[i1:i2])):
        big.append(("REPL %d->%d" % (i2 - i1, j2 - j1),
                    "PDF: " + " ".join(A[i1:i2])[:400] +
                    "  ||  OUT: " + " ".join(B[j1:j2])[:200]))
print("large PDF-side gaps:", len(big))
for tag, txt in big:
    print("---", tag, "|", txt[:520])
