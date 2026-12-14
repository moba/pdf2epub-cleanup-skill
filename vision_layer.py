#!/usr/bin/env python3
"""Lay an invisible, properly spaced OCR text layer from Apple Vision line
observations (mac-ocr --format jsonl) over the original scan pages.

mac-ocr's own `searchable-pdf` writes every word as a separate text object with
no space characters, so pdfium/pdftext (and therefore marker) glue words
together. Here each Vision *line* becomes one text run (spaces kept), in
Helvetica with render mode 3, horizontally scaled to the line's box.

Run with a Python that has pikepdf + Pillow (ocrmypdf's libexec python):
  vision_layer.py SRC.pdf vision.jsonl OUT.pdf [--drop 305,306] [--cover img]
          [--title T] [--author A]
Pages with /Rotate (e.g. covers scanned landscape) are handled: Vision's boxes
are in the displayed orientation and are mapped back to user space.
"""
import argparse, io, json
import pikepdf
from PIL import Image, ImageFont

ARIAL = "/System/Library/Fonts/Supplemental/Arial.ttf"  # Helvetica-metric
_font = ImageFont.truetype(ARIAL, 1000)


def width1000(s: str) -> float:
    return _font.getlength(s)          # in 1/1000 em at size 1000


def pdfstr(s: str) -> bytes:
    b = s.encode("cp1252", errors="replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def load_pages(path):
    pages = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                pages.append(json.loads(line))
    return pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("jsonl"); ap.add_argument("out")
    ap.add_argument("--drop", default="")
    ap.add_argument("--cover")
    ap.add_argument("--title"); ap.add_argument("--author")
    a = ap.parse_args()

    vis = load_pages(a.jsonl)
    pdf = pikepdf.open(a.src)
    assert len(vis) == len(pdf.pages), (len(vis), len(pdf.pages))
    font = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
        BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))

    nlines = 0
    for i, page in enumerate(pdf.pages):
        obs = vis[i].get("observations", [])
        mb = [float(v) for v in page.mediabox]
        W, H = mb[2] - mb[0], mb[3] - mb[1]
        # Vision boxes are in the *displayed* frame. On a page with /Rotate, lay the
        # text out in that frame (origin 0,0) and map it back to user space with a cm.
        rot = int(page.obj.get("/Rotate", 0)) % 360
        pre = {90: b"0 1 -1 0 %.3f %.3f cm " % (mb[0] + W, mb[1]),
               180: b"-1 0 0 -1 %.3f %.3f cm " % (mb[0] + W, mb[1] + H),
               270: b"0 -1 1 0 %.3f %.3f cm " % (mb[0], mb[1] + H)}.get(rot, b"")
        if rot in (90, 270):
            W, H = H, W
        if rot:
            mb = [0.0, 0.0]
        ops = [b"q " + pre + b"BT 3 Tr"]
        for o in obs:
            t = o["text"].strip()
            if not t:
                continue
            bb = o["boundingBox"]
            x0 = mb[0] + bb["x"] * W
            bh = bb["height"] * H
            bw = bb["width"] * W
            size = max(bh * 0.80, 1.0)
            base = mb[1] + H - (bb["y"] + bb["height"]) * H + bh * 0.22
            natural = width1000(t) * size / 1000.0
            tz = 100.0 * bw / natural if natural > 0 else 100.0
            ops.append(b"/FOcr %.2f Tf %.2f Tz 1 0 0 1 %.2f %.2f Tm (%s) Tj"
                       % (size, tz, x0, base, pdfstr(t)))
            nlines += 1
        ops.append(b"ET Q")
        res = page.obj.get("/Resources")
        if res is None:
            page.obj.Resources = res = pikepdf.Dictionary()
        if "/Font" not in res:
            res.Font = pikepdf.Dictionary()
        res.Font.FOcr = font
        page.contents_add(pdf.make_stream(b"q\n"), prepend=True)
        page.contents_add(pdf.make_stream(b"\nQ\n" + b"\n".join(ops) + b"\n"))

    for n in sorted((int(x) for x in a.drop.split(",") if x), reverse=True):
        del pdf.pages[n - 1]

    if a.cover:
        im = Image.open(a.cover).convert("RGB")
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=90)
        H0 = 841.89; W0 = H0 * im.width / im.height
        img = pikepdf.Stream(pdf, buf.getvalue())
        img.Type = pikepdf.Name.XObject; img.Subtype = pikepdf.Name.Image
        img.Width, img.Height = im.width, im.height
        img.ColorSpace = pikepdf.Name.DeviceRGB; img.BitsPerComponent = 8
        img.Filter = pikepdf.Name.DCTDecode
        cs = pdf.make_stream(b"q %.3f 0 0 %.3f 0 0 cm /ImCover Do Q" % (W0, H0))
        cover = pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, W0, H0], Contents=cs,
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(ImCover=img)))
        pdf.pages.insert(0, pikepdf.Page(cover))

    with pdf.open_metadata() as m:
        if a.title: m["dc:title"] = a.title
        if a.author: m["dc:creator"] = [a.author]
    if a.title: pdf.docinfo["/Title"] = a.title
    if a.author: pdf.docinfo["/Author"] = a.author
    pdf.save(a.out, object_stream_mode=pikepdf.ObjectStreamMode.generate,
             compress_streams=True)
    print(f"{len(pdf.pages)} pages, {nlines} text lines -> {a.out}")


if __name__ == "__main__":
    main()
