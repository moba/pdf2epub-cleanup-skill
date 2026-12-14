#!/usr/bin/env python3
"""Find superscript note markers on scanned page images by their geometry.

OCR engines read a printed superscript as nothing, as punctuation (an
apostrophe after the word) or as a digit glued to the word; the page image is
the only reliable source. A marker is a small connected component that is
raised: its bottom sits well above the line's baseline, its top near the
ascender line, and it follows a word with (almost) no gap.

    superscript_marks.py pages/p-*.jpg [--vision vision300.jsonl] [--sheet DIR]
                         [--digits-only] [--workers 3] > marks.json

Per text line (Vision's line boxes; ink-profile bands without --vision):
Otsu binarisation, baseline = mode of the component bottoms in the lower half
of the box (Vision's boxes overlap the neighbouring lines), x-height = 30th
percentile of the heights on the baseline. A candidate is 0.75-1.15 x-height
tall (apostrophes and raised quotes are shorter), at most 1.3 wide, its bottom
>= 0.3 x-height above the baseline, with a grounded glyph to its left within
1.2 x-height (a letter, or "?"/"!" whose dot reaches the baseline), no
letter-sized glyph under it (an accent), and not the start of a run of 4+
glyphs on the same raised level (a word whose baseline was misjudged).
Adjacent candidates merge into one multi-digit mark.
Each mark is read with tesseract (digits only, --psm 8) and, with --vision,
gets the words of the Vision line before it ("before") for anchoring in text.

Output: JSON list of {"page", "x", "y", "w", "h" (pixels), "text" (digits read,
may be ""), "before"}. --sheet writes contact sheets (each mark with context)
- look at them. Measured on one 1997 German paperback (58 markers verified on
the images): all detections 50/58 found + 53 false (mostly the curve of "?"
and "!", which geometry cannot tell from a mark with a full stop kerned under
it); --digits-only 36/58 + 6 false. Tesseract reads old-style superscript
figures badly (~60 % exact), so the digit is a hint; the note sequence
and the image decide.
"""
import argparse, json, os, re, subprocess, sys, tempfile
from multiprocessing import Pool
import numpy as np
import cv2

VIS = None


def page_no(path):
    return int(re.findall(r"\d+", os.path.basename(path))[-1])


def line_boxes(p, H, W):
    """text-line boxes in pixels: Vision's when given (lines never merge), else ink-profile bands."""
    if VIS and p in VIS:
        out = []
        for o in VIS[p]:
            b = o["boundingBox"]
            if b["height"] < 0.04:                        # skip display type / headings
                out.append((int(b["x"] * W), int(b["y"] * H), int((b["x"] + b["width"]) * W),
                            int((b["y"] + b["height"]) * H)))
        return out
    return None


def detect(path):
    im = cv2.imread(path, 0)
    H, W = im.shape
    p = page_no(path)
    _, bw = cv2.threshold(im, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, _, st, _ = cv2.connectedComponentsWithStats(bw, 8)
    comps = [tuple(int(v) for v in st[i, :4]) for i in range(1, n) if st[i, 4] >= 10]
    boxes = line_boxes(p, H, W)
    if boxes is None:
        x0, x1 = int(0.08 * W), int(0.95 * W)
        prof = np.convolve((bw[:, x0:x1] > 0).sum(1).astype(float), np.ones(5) / 5, "same")
        on = prof > 6
        boxes, s = [], None
        for y in range(int(0.05 * H), int(0.95 * H)):
            if on[y] and s is None:
                s = y
            if not on[y] and s is not None:
                if y - s > 18:
                    boxes.append((x0, s, x1, y))
                s = None
    marks = []
    for bx0, by0, bx1, by1 in boxes:
        lh = by1 - by0
        # Vision's boxes are taller than the line pitch and overlap the neighbours:
        # take glyphs centred in the box, and the baseline from the lower part only
        cs = [c for c in comps if bx0 - 10 <= c[0] + c[2] / 2 <= bx1 + 0.03 * W
              and by0 <= c[1] + c[3] / 2 <= by1]
        big = [c for c in cs if c[3] >= 12 and c[1] + c[3] >= by0 + 0.5 * lh]
        if len(big) < 5:
            continue
        bots = np.array([c[1] + c[3] for c in big])
        base = int(bots.min() + np.argmax(np.convolve(np.bincount(bots - bots.min()), np.ones(5), "same")))
        on_base = [c[3] for c in big if abs(c[1] + c[3] - base) <= 5]
        if len(on_base) < 4:
            continue
        xh = float(np.percentile(on_base, 30))
        if xh < 14:
            continue
        cand = []
        for c in cs:
            cx, cy, cw, ch = c
            bot = cy + ch
            # digits are ~x-height tall; apostrophes and raised quotes are shorter
            if not (0.75 * xh <= ch <= 1.15 * xh and 0.2 * xh <= cw <= 1.3 * xh):
                continue
            if bot > base - 0.3 * xh or cy > base - 1.12 * xh:
                continue
            # a glyph right before it that reaches lower than the mark and whose top the
            # mark reaches (a letter on the baseline, or the curve of "?" / a closing quote)
            def grounded(k):                               # "?" / "!": the dot reaches the baseline
                return k[1] + k[3] >= bot + 0.1 * xh or any(
                    o[1] >= k[1] + k[3] - 2 and o[1] - (k[1] + k[3]) < 0.5 * xh
                    and abs(o[1] + o[3] - base) <= 0.25 * xh and o[0] < k[0] + k[2] and o[0] + o[2] > k[0]
                    for o in cs)
            left = [k for k in cs if k is not c and k[3] >= 0.3 * xh
                    and 0 <= cx - (k[0] + k[2]) <= 1.2 * xh
                    and cy <= k[1] + 0.35 * xh and grounded(k)]
            if not left:
                continue
            # a letter right after it on the same level: it is inside a word whose
            # baseline was misjudged, not a raised mark
            # (a mark has at most 3 digits; 4+ glyphs on one raised level are a word)
            run, cur = 1, c
            while run < 4:
                nx = [o for o in cs if o is not cur and 0 <= o[0] - (cur[0] + cur[2]) <= 0.5 * xh
                      and o[3] >= 0.6 * ch and abs(o[1] + o[3] - bot) <= 0.15 * xh]
                if not nx:
                    break
                cur = min(nx, key=lambda o: o[0]); run += 1
            if run >= 4:
                continue
            # nothing directly below it on this line (that would be an accent or i-dot)
            # (a full stop kerned partly under the mark is fine; a dot centred under it
            # means this is the curve of "?" or the stem of "!")
            below = [o for o in cs if o is not c and o[1] >= bot - 4 and o[1] - bot < 0.8 * xh
                     and o[0] < cx + cw + 3 and o[0] + o[2] > cx - 3]
            if any(o[3] >= 0.5 * xh or cx <= o[0] + o[2] / 2 <= cx + cw and o[0] >= cx - 2 and
                   o[0] + o[2] <= cx + cw + 2 for o in below):
                continue
            cand.append(c)
        cand.sort()
        for c in cand:                                     # merge multi-digit marks
            if marks and marks[-1][5] == (bx0, by0) and 0 <= c[0] - (marks[-1][0] + marks[-1][2]) <= 0.45 * xh:
                m = marks[-1]
                nx0, ny0 = min(m[0], c[0]), min(m[1], c[1])
                nx1, ny1 = max(m[0] + m[2], c[0] + c[2]), max(m[1] + m[3], c[1] + c[3])
                marks[-1] = (nx0, ny0, nx1 - nx0, ny1 - ny0, xh, (bx0, by0))
            else:
                marks.append((c[0], c[1], c[2], c[3], xh, (bx0, by0)))
    out = []
    for cx, cy, cw, ch, xh, _ in marks:
        crop = im[max(0, cy - 4):cy + ch + 4, max(0, cx - 4):cx + cw + 4]
        crop = cv2.copyMakeBorder(cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC),
                                  30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "m.png"); cv2.imwrite(f, crop)
            # Leptonica cannot open absolute temp paths here: run in the dir, bare names
            subprocess.run(["tesseract", "m.png", "o", "--psm", "8", "-c",
                            "tessedit_char_whitelist=0123456789"], capture_output=True, cwd=td,
                           env=dict(os.environ, OMP_THREAD_LIMIT="1"))
            try:
                txt = re.sub(r"\D", "", open(os.path.join(td, "o.txt"), encoding="utf-8", errors="replace").read())
            except OSError:
                txt = ""
        out.append({"page": p, "x": cx, "y": cy, "w": cw, "h": ch, "text": txt,
                    "before": before_words(p, cx / W, (cy + ch) / H)})
    return out


def before_words(p, fx, fy):
    """Vision words left of the mark on its line (proportional split of the line box)."""
    if not VIS or p not in VIS:
        return ""
    # Vision's line boxes overlap their neighbours: take the line whose lower part
    # (baseline zone, ~70 % down the box) is closest below the mark's bottom
    best, bd = None, 9.0
    for o in VIS[p]:
        b = o["boundingBox"]
        if not (b["x"] <= fx <= b["x"] + b["width"] + 0.02):
            continue
        d = abs(b["y"] + 0.7 * b["height"] - fy - 0.006)
        if d < bd and b["y"] <= fy <= b["y"] + b["height"]:
            best, bd = o, d
    if not best:
        return ""
    b = best["boundingBox"]; t = best["text"]
    k = int(round(len(t) * min(1.0, (fx - b["x"]) / max(b["width"], 1e-6))))
    return " ".join(t[:k].split()[-4:])


def init(vis):
    global VIS
    VIS = vis


def sheet(marks, dirn):
    os.makedirs(dirn, exist_ok=True)
    tiles, cache = [], {}
    for i, m in enumerate(marks):
        im = cache.setdefault(m["src"], cv2.imread(m["src"], 0))
        t = im[max(0, m["y"] - 30):m["y"] + m["h"] + 55, max(0, m["x"] - 210):m["x"] + m["w"] + 90]
        t = cv2.copyMakeBorder(cv2.resize(t, (300, 130)), 20, 0, 0, 0, cv2.BORDER_CONSTANT, value=255)
        cv2.putText(t, f"#{i} p{m['page']} '{m['text']}'", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, .5, 0, 1)
        cv2.rectangle(t, (0, 0), (299, 149), 128, 1)
        tiles.append(t)
    for k in range(0, len(tiles), 21):
        ch = tiles[k:k + 21]
        while len(ch) % 3:
            ch.append(np.full_like(tiles[0], 255))
        cv2.imwrite(os.path.join(dirn, f"marks_{k // 21:02d}.png"),
                    np.vstack([np.hstack(ch[i:i + 3]) for i in range(0, len(ch), 3)]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--vision"); ap.add_argument("--sheet"); ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--digits-only", action="store_true",
                    help="drop marks tesseract read no digit in: higher precision, lower recall")
    a = ap.parse_args()
    vis = None
    if a.vision:
        vis = {i: json.loads(l)["observations"] for i, l in enumerate(open(a.vision, encoding="utf-8"), 1)}
    with Pool(a.workers, initializer=init, initargs=(vis,)) as P:
        res = P.map(detect, a.images)
    marks = []
    for path, r in zip(a.images, res):
        for m in r:
            if m["text"] or not a.digits_only:
                m["src"] = path
                marks.append(m)
    if a.sheet:
        sheet(marks, a.sheet)
    for m in marks:
        del m["src"]
    json.dump(marks, sys.stdout, ensure_ascii=False, indent=0)
    print(f"{len(marks)} marks on {len({m['page'] for m in marks})} pages", file=sys.stderr)


if __name__ == "__main__":
    main()
