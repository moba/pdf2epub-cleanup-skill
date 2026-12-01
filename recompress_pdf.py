#!/usr/bin/env python3
"""Recompress a scanned (searchable) PDF: greyscale JPEG for pages without
colour, colour pages (cover, photos) left as they are. Same pixel size, so an
OCR text layer stays aligned; the text layer itself is not touched.

Run with a Python that has pikepdf + Pillow (ocrmypdf's libexec venv):
  recompress_pdf.py IN.pdf OUT.pdf [--quality 75] [--colour-threshold 0.004]

Colour test: share of sampled pixels with HSV saturation > 60 and value > 50.
Scanner tint on paper stays far below 0.4 %; a colour photo or cover is above.
No JBIG2 (lossy JBIG2 can substitute similar glyphs).
"""
import argparse, io
import pikepdf
from PIL import Image


def colour_share(im):
    hsv = im.convert("RGB").resize((200, int(200 * im.height / im.width))).convert("HSV")
    px = list(hsv.getdata())
    return sum(1 for h, s, v in px if s > 60 and v > 50) / len(px)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--quality", type=int, default=75)
    ap.add_argument("--colour-threshold", type=float, default=0.004)
    a = ap.parse_args()
    pdf = pikepdf.open(a.src)
    kept, grey, before, after = [], 0, 0, 0
    done = set()
    for pno, page in enumerate(pdf.pages, 1):
        for name, raw in page.images.items():
            if raw.objgen in done:
                continue
            done.add(raw.objgen)
            before += len(raw.read_raw_bytes())
            pim = pikepdf.PdfImage(raw)
            im = pim.as_pil_image()
            if im.mode in ("RGB", "CMYK", "P") and colour_share(im) > a.colour_threshold:
                kept.append(pno); after += len(raw.read_raw_bytes()); continue
            if im.mode == "L" and raw.get("/Filter") == pikepdf.Name.DCTDecode:
                after += len(raw.read_raw_bytes()); continue
            buf = io.BytesIO()
            im.convert("L").save(buf, "JPEG", quality=a.quality, optimize=True)
            data = buf.getvalue()
            if len(data) >= len(raw.read_raw_bytes()):
                after += len(raw.read_raw_bytes()); continue
            raw.write(data, filter=pikepdf.Name.DCTDecode)
            raw.ColorSpace = pikepdf.Name.DeviceGray
            raw.BitsPerComponent = 8
            for k in ("/DecodeParms", "/Decode", "/SMask"):
                if k in raw:
                    del raw[k]
            grey += 1; after += len(data)
    pdf.save(a.out, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
    print(f"{grey} images -> grey q{a.quality}; colour kept on pages {kept}; "
          f"images {before/1e6:.1f} -> {after/1e6:.1f} MB")


if __name__ == "__main__":
    main()
