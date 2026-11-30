#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check the output's paragraphing against the printed page.

Every paragraph in this book starts with a first-line indent of about 27pt, so
the scan itself says where each paragraph begins. This walks all 180 pages,
collects the indented lines, and reports any that the output does NOT have at
the start of a block — i.e. a paragraph marker joined into its predecessor.

Known false positives, filtered here: centred chapter titles, the lines that
wrap around a three-line drop cap at a chapter opening, and block quotations
(every line of a quotation sits at the indent).
"""
import glob
import os
import re
import statistics
import sys

import pypdfium2 as pdfium

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from para_indent import page_lines                        # noqa: E402

PDF = next(a for a in sys.argv[1:] if not a.startswith("-"))
BLOCKQUOTE_PAGES = set()     # per book: pages whose quotations sit at the indent


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def main():
    doc = pdfium.PdfDocument(PDF)
    out = "\n".join(open(f, encoding="utf-8").read()
                    for f in ["titelei.md"] + sorted(glob.glob("[0-9]*.md")))
    blocks = [b.strip() for b in out.split("\n\n")]
    flat = norm(out)
    starts = [norm(b.lstrip("#>*- ")) for b in blocks if b]

    merged, unknown = [], []
    for p in range(16, 172):
        if p in BLOCKQUOTE_PAGES:
            continue
        lines = [L for L in page_lines(doc[p]) if len(L[2]) > 12]
        longs = [L for L in lines if len(L[2]) > 30]
        if len(longs) < 5:
            continue
        left = statistics.median(x0 for x0, _, _ in longs)
        for k, (x0, x1, s) in enumerate(lines):
            if k < 2:                 # page head
                continue
            if not (left + 14 < x0 < left + 45):
                continue
            key = norm(s)[:30]
            if len(key) < 18:
                continue
            if any(t.startswith(key) for t in starts):
                continue
            if key in flat:
                merged.append((p, s[:80]))
            else:
                unknown.append((p, s[:80]))

    print("MERGED into the previous paragraph: %d" % len(merged))
    for p, s in merged:
        print("  p%-4d %s" % (p, s))
    print("\nnot found at all (OCR differs from the repaired text): %d"
          % len(unknown))
    for p, s in unknown:
        print("  p%-4d %s" % (p, s))


if __name__ == "__main__":
    main()
