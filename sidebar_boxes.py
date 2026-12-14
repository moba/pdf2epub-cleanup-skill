#!/usr/bin/env python3
"""Find boxed text sidebars on scanned page images.

A sidebar is a ruled frame around text: a long horizontal rule with a long
vertical rule at *both* of its ends, and no long vertical rule inside (that
would be a ruled table or a framed photo). Prints one JSON object
{pdf_page: [y0, y1], ...} (normalised, top-left origin) for the assembler's
SIDEBARS map, plus the rejected frames on stderr for a look.

    sidebar_boxes.py pages/p-*.jpg [--dark 128] [--min-rule 0.45]

Page numbers come from the last digit run of each file name (p-045.jpg -> 45).
Always check the result on the images: a framed figure with a pale interior can
pass as a sidebar, and a frame drawn with broken lines can be missed.
"""
import argparse, json, re, sys
import numpy as np
from PIL import Image


def runs(v):
    d = np.diff(np.concatenate([[0], v.astype(np.int8), [0]]))
    return np.where(d == 1)[0], np.where(d == -1)[0]


def coverage(a, x, ya, yb, tol=10):
    """share of rows ya..yb that have ink in column band x±tol (a ruled edge ~1.0)."""
    if yb <= ya:
        return 0.0
    return float(a[ya:yb, max(0, x - tol):x + tol + 1].any(axis=1).mean())


def boxes(path, dark, min_rule):
    a = np.asarray(Image.open(path).convert("L")) < dark
    H, W = a.shape
    # a slightly skewed rule steps across rows: dilate vertically (+-3 rows) before
    # measuring horizontal runs, so each rule comes out as one full-width run
    ad = a.copy()
    for d in (1, 2, 3):
        ad[d:] |= a[:-d]; ad[:-d] |= a[d:]
    rules, last = [], -9
    for y in range(H):
        s, e = runs(ad[y])
        if len(s):
            k = int(np.argmax(e - s))
            if e[k] - s[k] > min_rule * W:
                r = (y, int(s[k]), int(e[k]) - 1)
                if rules and y - last <= 2:                # same rule: keep the widest row
                    if r[2] - r[1] > rules[-1][2] - rules[-1][1]:
                        rules[-1] = (rules[-1][0], r[1], r[2])
                else:
                    rules.append(r)
                last = y
    found, rejected = [], []
    for y, x0, x1 in rules:
        if any(b[0] - 0.01 <= y / H <= b[1] + 0.01 for b in found + rejected):
            continue
        # the opposite edge: a (dilated) row mostly dark between x0 and x1
        band = ad[:, x0:x1 + 1].mean(axis=1)
        cands = [yy for yy in range(H) if abs(yy - y) > 0.05 * H and band[yy] > 0.6]
        cands.sort(key=lambda yy: -abs(yy - y))           # farthest edge that keeps both sides ruled
        for yy in cands:
            ya, yb = sorted((y, yy))
            edge = lambda x: max(coverage(a, x + dx, ya, yb) for dx in range(-30, 31, 10))   # skewed edges
            if min(edge(x0), edge(x1)) < 0.85:
                continue
            inner = a[ya + 8:yb - 8, x0 + int(0.04 * W):x1 - int(0.04 * W)]
            frac = inner.mean(axis=0) if inner.size else np.zeros(1)
            box = [round(ya / H, 3), round(yb / H, 3)]
            if frac.max() > 0.8 or inner.mean() > 0.25:
                rejected.append(box)               # ruled table / framed photo
            else:
                found.append(box)
            break
    found = [b for b in found if not any(o != b and o[0] <= b[0] and b[1] <= o[1] for o in found)]
    return found, rejected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--dark", type=int, default=128)
    ap.add_argument("--min-rule", type=float, default=0.45)
    a = ap.parse_args()
    out = {}
    for p in a.images:
        n = int(re.findall(r"\d+", p.rsplit("/", 1)[-1])[-1])
        found, rej = boxes(p, a.dark, a.min_rule)
        if found:
            out[n] = found[0] if len(found) == 1 else found
        if rej:
            print(f"p{n}: rejected frame(s) {rej} (table/photo?)", file=sys.stderr)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
