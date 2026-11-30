#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Decide, for every PDF page boundary, whether the printed paragraph CONTINUED
onto the next page — by reading the first body line's left indent off the page.

This book is a scan whose pages are individually skewed, so absolute x means
nothing; what is stable is the offset of a line relative to *its own page's*
modal left margin. A first-line paragraph indent is ~+27pt. That single measure
settles every page boundary, including the ones no text heuristic can see (a
paragraph that happens to start a new sentence at the top of a page).

Writes pagebreaks.json: {"pdf_page": N, "continues": bool, "indent": float,
"first_line": "..."} for each page, for clean.py to consume.
"""
import json
import re
import statistics
import sys

import pypdfium2 as pdfium

PDF = next(a for a in sys.argv[1:] if not a.startswith("-"))
INDENT_MIN = 12.0          # pt above the modal margin that marks a new paragraph


def page_lines(page):
    """[(x0, x1, text)] in reading order, chars grouped into printed lines."""
    tp = page.get_textpage()
    out, cur = [], None
    for i in range(tp.count_chars()):
        ch = tp.get_text_range(i, 1)
        if ch in "\r\n":
            continue
        try:
            l, b, r, t = tp.get_charbox(i)
        except Exception:
            continue
        if cur is None or abs(cur[0] - t) > 3:
            cur = [t, l, r, ch]
            out.append(cur)
        else:
            cur[2] = max(cur[2], r)
            cur[3] += ch
    return [(x0, x1, s.strip()) for _, x0, x1, s in out]


def main():
    doc = pdfium.PdfDocument(PDF)
    rows = []
    for p in range(len(doc)):
        lines = page_lines(doc[p])
        long_lines = [L for L in lines if len(L[2]) > 30]
        if not long_lines:
            rows.append({"pdf_page": p, "continues": False, "indent": None,
                         "first_line": "", "note": "no body text"})
            continue
        margin = statistics.median(x0 for x0, _, _ in long_lines)
        # first body line = first line at/near the margin that is not a short
        # running header or a folio; candidates are checked against the markdown
        # by the caller, so emit the first three plausible ones.
        cands = []
        for x0, x1, s in lines:
            if not s or re.fullmatch(r"[\d\W_]{0,6}", s):
                continue
            if x0 > margin + 60:            # right-aligned running head
                continue
            cands.append({"x0": x0, "indent": round(x0 - margin, 1), "text": s})
            if len(cands) >= 4:
                break
        rows.append({"pdf_page": p, "margin": round(margin, 1),
                     "candidates": cands})
    json.dump(rows, open("pagebreaks.json", "w", encoding="utf-8"), indent=1)
    print("pages:", len(rows))


if __name__ == "__main__":
    main()
