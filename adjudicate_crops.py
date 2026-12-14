#!/usr/bin/env python3
"""Contact sheets for image adjudication of cross-engine disagreements.

    adjudicate_crops.py disagreements.json PAGES_DIR OUT_DIR [--per-sheet 8]
                        [--split K] [--pattern p-{:03d}.jpg]

For each entry of xocr_words.py's output, crop its Vision line box (plus a
little context above and below) from the 300 dpi page render and stack it with
a caption line: entry number, page, what Vision read and what olmOCR read.
Agents then Read one sheet per 8 entries instead of cropping by hand.

--split K also writes partNN.json files (entry numbers kept) so K agents can
take one part each; split boundaries fall between pages.
"""
import argparse, json, os, textwrap
from PIL import Image, ImageDraw, ImageFont


def font(sz):
    for f in ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, sz)
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dis"); ap.add_argument("pages"); ap.add_argument("out")
    ap.add_argument("--per-sheet", type=int, default=8)
    ap.add_argument("--split", type=int, default=0)
    ap.add_argument("--pattern", default="p-{:03d}.jpg")
    ap.add_argument("--width", type=int, default=1600)
    a = ap.parse_args()
    dis = json.load(open(a.dis, encoding="utf-8"))
    for k, d in enumerate(dis):
        d["id"] = k
    os.makedirs(a.out, exist_ok=True)
    F = font(22)
    cache = {}
    tiles = []
    for d in dis:
        p = d["page"]
        if p not in cache:
            cache.clear()
            cache[p] = Image.open(os.path.join(a.pages, a.pattern.format(p))).convert("L")
        im = cache[p]; W, H = im.size
        x0, y0, x1, y1 = d["bbox"] or [0.05, 0.05, 0.95, 0.95]
        lh = (y1 - y0) if d["bbox"] else 0.03
        box = (max(0, int((x0 - 0.02) * W)), max(0, int((y0 - 0.6 * min(lh, 0.03)) * H)),
               min(W, int((x1 + 0.02) * W)), min(H, int((y1 + 0.6 * min(lh, 0.03)) * H)))
        crop = im.crop(box)
        if crop.width > a.width:
            crop = crop.resize((a.width, int(crop.height * a.width / crop.width)))
        cap = f"#{d['id']}  p{p}   VISION: {d['vision'] or '∅'}   |   OLM: {d['olm'] or '∅'}"
        lines = textwrap.wrap(cap, 120)[:3]
        t = Image.new("L", (a.width, crop.height + 30 * len(lines) + 12), 255)
        dr = ImageDraw.Draw(t)
        for j, l in enumerate(lines):
            dr.text((6, 4 + 30 * j), l, fill=0, font=F)
        t.paste(crop, (0, 30 * len(lines) + 8))
        dr.rectangle([0, 0, a.width - 1, t.height - 1], outline=128)
        tiles.append(t)
    nsheets = 0
    for s in range(0, len(tiles), a.per_sheet):
        grp = tiles[s:s + a.per_sheet]
        sh = Image.new("L", (a.width, sum(t.height for t in grp)), 255)
        y = 0
        for t in grp:
            sh.paste(t, (0, y)); y += t.height
        sh.save(os.path.join(a.out, f"sheet_{s // a.per_sheet:03d}.png"))
        nsheets += 1
    if a.split:
        size = -(-len(dis) // a.split)
        parts, cur = [], []
        for d in dis:
            if len(cur) >= size and d["page"] != cur[-1]["page"]:
                parts.append(cur); cur = []
            cur.append(d)
        if cur:
            parts.append(cur)
        for k, part in enumerate(parts, 1):
            json.dump(part, open(os.path.join(a.out, f"part{k:02d}.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            sh = sorted({d["id"] // a.per_sheet for d in part})
            print(f"part{k:02d}: entries {part[0]['id']}-{part[-1]['id']}, pages {part[0]['page']}-{part[-1]['page']}, sheets {sh[0]:03d}-{sh[-1]:03d}")
    print(f"{len(dis)} entries, {nsheets} sheets -> {a.out}")


if __name__ == "__main__":
    main()
