#!/usr/bin/env python3
"""Per-page cross-OCR check: tokens in Vision's body lines that olmOCR lacks.

Reads pages.json next to this script (written by assemble.py). Reports Vision-side gaps of
>= MIN tokens (delete/replace hunks), i.e. text a VLM may have skipped.
Also the reverse (olmOCR-only runs >= MIN) — possible VLM additions.
"""
import difflib, json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
MIN = int(sys.argv[1]) if len(sys.argv) > 1 else 6


def toks(s):
    s = re.sub(r"<[^>\n]{1,200}>", " ", s)
    s = re.sub(r"\[\^[^\]]+\]", " ", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"(\w)-\s+(\w)", r"\1\2", s)          # line-end hyphenation in Vision
    return re.sub(r"[^A-Za-z0-9]+", " ", s).lower().split()


pages = json.load(open(HERE / "pages.json", encoding="utf-8"))
nmiss = nadd = 0
for p in pages:
    if not p["vbody"]:
        continue
    A = toks(" ".join(p["vbody"]))
    B = toks(" ".join(p["blocks"]))
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("delete", "replace") and i2 - i1 >= MIN:
            nmiss += 1
            print(f"MISS p{p['n']} f{p['folio']}: V[{' '.join(A[i1:i2])[:200]}]  O[{' '.join(B[j1:j2])[:80]}]")
        if tag in ("insert", "replace") and j2 - j1 >= MIN and (i2 - i1) < (j2 - j1) / 3:
            nadd += 1
            print(f"ADD  p{p['n']} f{p['folio']}: O[{' '.join(B[j1:j2])[:200]}]")
print(f"# {nmiss} missing-in-olmOCR hunks, {nadd} olmOCR-only hunks (>= {MIN} tokens)")
