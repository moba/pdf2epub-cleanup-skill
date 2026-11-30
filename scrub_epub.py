#!/usr/bin/env python3
"""Remove build-machine and toolchain traces from a finished EPUB.

    python3 scrub_epub.py book.epub [--year 1992]   # rewrite in place
    python3 scrub_epub.py book.epub --check         # report only, exit 1 on hit

What it does:
  * rewrites every zip entry with a fixed timestamp (1980-01-01), keeping
    `mimetype` first and uncompressed as EPUB requires;
  * pins `dcterms:modified` to <year>-01-01T00:00:00Z instead of the build
    minute (the property is mandatory, so it cannot simply be dropped);
  * strips EXIF from the images it rewrites;
  * greps the whole container for identifying strings and reports hits.
"""
import argparse
import io
import os
import pwd
import re
import socket
import sys
import zipfile

FIXED_DATE = (1980, 1, 1, 0, 0, 0)
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def identifying_patterns():
    pats = ["/Users/", "/home/", "claude", "anthropic", "pdf2epub", "mark2epub",
            "PDF2EPUB"]
    try:
        pats.append(pwd.getpwuid(os.getuid()).pw_name)
    except Exception:
        pass
    host = socket.gethostname()
    if host:
        pats += [host, host.split(".")[0]]
    return [p for p in pats if p and len(p) > 2]


def scan(names_and_data, extra=()):
    pats = identifying_patterns() + list(extra)
    hits = []
    for name, data in names_and_data:
        targets = [("name", name)]
        if os.path.splitext(name)[1] not in IMAGE_EXT:
            try:
                targets.append(("body", data.decode("utf-8")))
            except UnicodeDecodeError:
                pass
        for where, text in targets:
            low = text.lower()
            for p in pats:
                i = low.find(p.lower())
                if i >= 0:
                    hits.append((name, where, p, text[max(0, i - 40):i + 60]))
    return hits


def strip_exif(data, ext):
    try:
        from PIL import Image
    except ImportError:
        return data
    try:
        im = Image.open(io.BytesIO(data))
        out = io.BytesIO()
        fmt = "JPEG" if ext in (".jpg", ".jpeg") else im.format
        params = {"quality": 90, "optimize": True} if fmt == "JPEG" else {}
        clean = Image.new(im.mode, im.size)
        clean.putdata(list(im.getdata()))
        clean.save(out, fmt, **params)
        return out.getvalue()
    except Exception:
        return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("epub")
    ap.add_argument("--year", default="", help="year for dcterms:modified")
    ap.add_argument("--check", action="store_true", help="report only")
    ap.add_argument("--also", nargs="*", default=[],
                    help="extra strings to search for (e.g. the source PDF name)")
    args = ap.parse_args()

    with zipfile.ZipFile(args.epub) as z:
        entries = [(i.filename, z.read(i.filename)) for i in z.infolist()]

    if args.check:
        hits = scan(entries, args.also)
        for name, where, pat, ctx in hits:
            print(f"{name} [{where}] {pat!r}: ...{ctx.strip()}...")
        print(f"{len(hits)} hit(s)")
        return 1 if hits else 0

    year = args.year
    if not year:
        for name, data in entries:
            if name.endswith(".opf"):
                m = re.search(rb"<dc:date[^>]*>(\d{4})", data)
                if m:
                    year = m.group(1).decode()
    out = []
    for name, data in entries:
        ext = os.path.splitext(name)[1].lower()
        if name.endswith(".opf") and year:
            data = re.sub(
                rb'(property="dcterms:modified">)[^<]*',
                rb"\g<1>" + f"{year}-01-01T00:00:00Z".encode(), data)
        elif ext in IMAGE_EXT:
            data = strip_exif(data, ext)
        out.append((name, data))

    tmp = args.epub + ".scrubbed"
    with zipfile.ZipFile(tmp, "w") as z:
        mime = [d for n, d in out if n == "mimetype"]
        zi = zipfile.ZipInfo("mimetype", FIXED_DATE)
        zi.compress_type = zipfile.ZIP_STORED
        z.writestr(zi, mime[0] if mime else b"application/epub+zip")
        for name, data in out:
            if name == "mimetype":
                continue
            zi = zipfile.ZipInfo(name, FIXED_DATE)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
    os.replace(tmp, args.epub)
    os.utime(args.epub, (315532800, 315532800))

    with zipfile.ZipFile(args.epub) as z:
        entries = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    hits = scan(entries, args.also)
    print(f"scrubbed {args.epub}: dcterms:modified -> {year}-01-01, "
          f"{len(entries)} entries, {len(hits)} remaining hit(s)")
    for name, where, pat, ctx in hits:
        print(f"  {name} [{where}] {pat!r}: ...{ctx.strip()}...")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
