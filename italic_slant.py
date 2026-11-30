#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recover the printed italics that pdf2epub dropped, by measuring stroke slant.

The dump kept only 31 italic runs out of the book's several hundred, and the
PDF's embedded text layer is an OCR layer in GlyphLessFont — it carries no style
information at all, so there is nothing to read the italics *from* except the
scanned page itself.

Palatino italic slants about 11°. So: render each page, take every word's
bounding box from the text layer, and compare the ink's column-projection
variance at 0° against the same projection sheared by -11°. An upright word
peaks at 0°, an italic word at -11°; the difference separates the two cleanly
(measured on p. 148: roman 0.00–0.06, italic 0.08–0.46).

Each contiguous italic run is then anchored in the cleaned text by its
surrounding roman words and emitted as an old/new pair for clean.py, so every
change stays reviewable and none is applied on a guess: a run whose anchor is
not unique is reported and skipped rather than placed approximately.

Run order:  clean.py  ->  italics.py  ->  clean.py
"""
import json
import re
import sys

import numpy as np
import pypdfium2 as pdfium

PDF = next(a for a in sys.argv[1:] if not a.startswith("-"))
SCALE = 6.0
ANGLE = -11.0
THRESHOLD = 0.09
CTX = 4                      # roman words of context on each side of a run
USED = []                    # anchor spans already claimed, to avoid overlaps
SKIP_FRONT = 16              # PDF pages of front matter to ignore (per book)


def page_words(page):
    """[(text, l, b, r, t)] per printed word, from the OCR text layer."""
    tp = page.get_textpage()
    out, cur = [], None
    for i in range(tp.count_chars()):
        ch = tp.get_text_range(i, 1)
        if ch in "\r\n" or ch == " ":
            cur = None
            continue
        l, b, r, t = tp.get_charbox(i)
        if cur is None or abs(cur[4] - t) > 3:
            cur = [ch, l, b, r, t]
            out.append(cur)
        else:
            cur[0] += ch
            cur[1] = min(cur[1], l)
            cur[2] = min(cur[2], b)
            cur[3] = max(cur[3], r)
            cur[4] = max(cur[4], t)
    return out


def slant(ink, y0, y1, x0, x1):
    band = ink[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)]
    if band.size == 0 or band.sum() < 40:
        return None
    h, w = band.shape
    res = {}
    for ang in (0.0, ANGLE):
        sh = np.tan(np.radians(ang))
        pad = int(abs(sh) * h) + 2
        cols = np.zeros(w + pad)
        idx = np.arange(w)
        for r in range(h):
            cols[idx + int(round(sh * (h / 2 - r))) + pad // 2] += band[r]
        res[ang] = cols.var() / (band.sum() / w) ** 2
    return res[ANGLE] - res[0.0]


def norm(tok):
    tok = tok.replace("’", "'").replace("‘", "'")
    tok = tok.replace("“", '"').replace("”", '"')
    return re.sub(r"[^a-z0-9]", "", tok.lower())


def scan():
    """Phase 1 — the expensive part: render every page and score every word.
    Cached in italic_scores.json so the run-building below can be re-tuned
    without re-rendering 180 pages."""
    doc = pdfium.PdfDocument(PDF)
    pages = []
    for p in range(len(doc)):
        page = doc[p]
        H = page.get_height()
        ink = (np.asarray(page.render(scale=SCALE).to_pil().convert("L"),
                          dtype=np.float32) < 140).astype(np.float32)
        ws = []
        for s_, l, b, r, top in page_words(page):
            v = slant(ink, (H - top) * SCALE - 2, (H - b) * SCALE + 2,
                      l * SCALE - 1, r * SCALE + 1)
            ws.append([s_, None if v is None else round(v, 4)])
        pages.append(ws)
        print("scanned page %3d/%d" % (p, len(doc)), end="\r")
    json.dump(pages, open("italic_scores.json", "w", encoding="utf-8"))
    print("\nscanned %d pages" % len(pages))


def build_runs(ws):
    """Phase 2 — contiguous italic runs, with single-word gaps bridged.

    A word scores below THRESHOLD for reasons that have nothing to do with its
    style: it is two characters long, it is mostly punctuation, or the scan
    smeared it. Bridging a one-word dip inside an otherwise italic run is what
    stops a printed italic attribution line coming out as
    "*Anna* Berg, 44, *teacher, photo stylist*"."""
    flags = [v is not None and v > THRESHOLD for _, v in ws]
    soft = [v is not None and v > THRESHOLD * 0.45 for _, v in ws]
    for i in range(1, len(flags) - 1):
        if not flags[i] and soft[i] and flags[i - 1] and flags[i + 1]:
            flags[i] = True
    runs, i = [], 0
    while i < len(flags):
        if not flags[i]:
            i += 1
            continue
        j = i
        while j < len(flags) and flags[j]:
            j += 1
        # widen by one soft word on each side: a printed "Quiet Water" where
        # only the second word cleared the threshold otherwise comes out as
        # "Quiet *Water*", which is a visible error rather than a missed one
        a, b = i, j
        if a > 0 and soft[a - 1] and not flags[a - 1]:
            a -= 1
        if b < len(flags) and soft[b] and not flags[b]:
            b += 1
        runs.append((a, b))
        i = j
    return runs


def main():
    text = open(".cleaned.txt", encoding="utf-8").read()
    # token index over the cleaned text, skipping heading lines and markdown
    toks = []
    for m in re.finditer(r"\S+", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if text[line_start:line_start + 2] in ("# ", "##") or \
                text.startswith("![", line_start):
            continue
        n = norm(m.group(0))
        if n:
            toks.append((n, m.start(), m.end()))
    index = {}
    for i, (n, _, _) in enumerate(toks):
        index.setdefault(n, []).append(i)

    pages = json.load(open("italic_scores.json", encoding="utf-8"))
    fixes, skipped, total = [], [], 0
    for p, ws in enumerate(pages):
        if p < SKIP_FRONT:
            continue      # front matter is normally rebuilt by hand
        words = [w[0] for w in ws]
        for i, j in build_runs(ws):
            total += 1
            place(text, toks, index, words[i:j], words[max(0, i - CTX):i],
                  words[j:j + CTX], fixes, skipped, p)

    json.dump(fixes, open("italic_fixes.json", "w", encoding="utf-8"),
              indent=1, ensure_ascii=False)
    print("\nitalic runs found: %d   anchored: %d   skipped: %d"
          % (total, len(fixes), len(skipped)))
    json.dump(skipped, open("italic_skipped.json", "w", encoding="utf-8"),
              indent=1, ensure_ascii=False)


def place(text, toks, index, run, left, right, fixes, skipped, page):
    rn = [norm(w) for w in run]
    ln = [norm(w) for w in left]
    rr = [norm(w) for w in right]
    rn = [x for x in rn if x]
    if not rn:
        return
    # Measured on a 24-run sample read off the page: every false positive was a
    # single word of one or two letters — a paragraph-opening "A", "At", "as",
    # "go". The slant metric has too little ink to work with there. Requiring a
    # lone word to have >=3 letters removed all 9 false positives and cost 2 of
    # the 14 true ones ("if", "we").
    if len(rn) == 1 and len(rn[0]) < 3:
        return
    # A second 22-run sample left exactly one false positive, a lone "the".
    # The author emphasises content words; a lone determiner or copula scoring
    # just over the line is the metric, not the type.
    if len(rn) == 1 and rn[0] in ("the", "and", "was", "for", "its", "his", "her"):
        return
    cands = []
    for start in index.get(rn[0], []):
        if [t[0] for t in toks[start:start + len(rn)]] != rn:
            continue
        # context must agree on whichever side is available
        pre = [t[0] for t in toks[max(0, start - len(ln)):start]]
        post = [t[0] for t in toks[start + len(rn):start + len(rn) + len(rr)]]
        if pre == [x for x in ln if x] and post == [x for x in rr if x]:
            cands.append(start)
    if len(cands) != 1:
        skipped.append({"page": page, "run": " ".join(run),
                        "matches": len(cands),
                        "context": " ".join(left + ["<<"] + run + [">>"] + right)})
        return
    s = cands[0]
    a, b = toks[s][1], toks[s + len(rn) - 1][2]
    span = text[a:b]
    if "*" in span:                          # marker already emphasised it
        return
    if "\n" in span:                         # never emphasise across a block break
        skipped.append({"page": page, "run": " ".join(run), "matches": -1,
                        "context": span[:120]})
        return
    # widen the anchor a word at a time until it is unique, but never across a
    # block break — the anchor has to survive as a plain str.replace
    ctx_a, ctx_b, k = a, b, 0
    while k < 6:
        old = text[ctx_a:ctx_b]
        if text.count(old) == 1 and "*" not in old:
            break
        k += 1
        na = toks[max(0, s - k)][1]
        nb = toks[min(len(toks) - 1, s + len(rn) - 1 + k)][2]
        if "\n" not in text[na:ctx_a]:
            ctx_a = na
        if "\n" not in text[ctx_b:nb]:
            ctx_b = nb
    old = text[ctx_a:ctx_b]
    if text.count(old) != 1 or "*" in old or "\n" in old:
        skipped.append({"page": page, "run": " ".join(run),
                        "matches": text.count(old), "context": old})
        return
    if any(not (ctx_b <= u or ctx_a >= v) for u, v in USED):
        return                                # two runs claim overlapping text
    USED.append((ctx_a, ctx_b))
    new = text[ctx_a:a] + "*" + span + "*" + text[b:ctx_b]
    fixes.append({"old": old, "new": new, "pdf_page": page,
                  "why": "printed in italic (slant-measured)"})


if __name__ == "__main__":
    if "--scan" in sys.argv:
        scan()
    else:
        main()
