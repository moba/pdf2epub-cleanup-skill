"""Find pages a previous reader marked with a highlighter.

Both OCR passes fail on highlighted text in the same way, so the cross-OCR
diff is blind to the losses it causes.  The ink itself, however, is the one
saturated colour on an otherwise cream-and-black scan, so the damaged pages
can be enumerated directly from the rendered image.

    python3 highlight_scan.py <book.pdf>
"""
import sys

import pypdfium2 as pdfium

pdf = sys.argv[1]
d = pdfium.PdfDocument(pdf)
hits = []
for i in range(len(d)):
    im = d[i].render(scale=0.45).to_pil().convert("HSV")
    h, s, v = im.split()
    hp, sp, vp = h.load(), s.load(), v.load()
    w, ht = im.size
    n = 0
    for y in range(0, ht, 2):
        for x in range(0, w, 2):
            if sp[x, y] > 110 and vp[x, y] > 110 and 15 <= hp[x, y] <= 60:
                n += 1
    frac = n / float((w // 2) * (ht // 2))
    if frac > 0.0012:
        hits.append((i, frac))
for i, f in hits:
    print("page %d  highlighted fraction %.3f" % (i, f))
print("total flagged: %d / %d" % (len(hits), len(d)))
