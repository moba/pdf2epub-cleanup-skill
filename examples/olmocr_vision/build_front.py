#!/usr/bin/env python3
"""Front/back matter + description.json for a book assembled by assemble.py.

- titlepage.md: from bookcfg.TITLEPAGE_MD (title, imprint, dedication,
  epigraph, frontispiece — hand-written from the scan, with roman page spans)
- contents.md: the printed Contents (with its italic summaries) parsed from
  olmOCR; every printed page number links to its page-list anchor
- index.md: an index rebuilt from Vision geometry (index_agent/index.md, with
  [N](#pN) links) rewritten to (sNNNNN-stem.xhtml#pN), plus page spans placed
  before the entry Vision reads first on each printed index page
- description.json: chapter order, titles, metadata, accessibility
Run after assemble.py (needs out/*.md for the page->file map).
"""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "out"
sys.path.insert(0, str(HERE))
from bookcfg import (CHAPTERS, OCR_DIR, TITLEPAGE_MD, CONTENTS_PDF_PAGES,  # noqa
                     CONTENTS_FRONT_RE, CONTENTS_PAGE_STARTS, INDEX_PAGES,
                     METADATA, BODYMATTER_FILE, A11Y_SUMMARY)
from assemble import curly  # noqa

OCR = HERE.parent / OCR_DIR
FRONT = [("titlepage.md", "Title Page"), ("contents.md", "Contents")]
BACK = [("index.md", "Index")]
order = FRONT + [(c["file"], c["title"]) for c in CHAPTERS] + BACK
# mark2epub names chapter i (0-based, in description.json order) sNNNNN-<stem>.xhtml
xhtml = {fn: "s{:05d}-{}.xhtml".format(i, fn.split(".")[0]) for i, (fn, _) in enumerate(order)}


def SP(f):
    return f'<span epub:type="pagebreak" role="doc-pagebreak" id="p{f}" aria-label="{f}"></span>'


# page anchor -> file
where = {}
for fn, _ in order:
    p = OUT / fn
    if p.exists():
        for m in re.finditer(r'id="p([0-9ivxl]+)"', p.read_text(encoding="utf-8")):
            where[m.group(1)] = fn


def plink(num, label=None):
    fn = where.get(str(num))
    if not fn:
        return label or str(num)
    return f"[{label or num}]({xhtml[fn]}#p{num})"


# ---------------------------------------------------------------- title page
(OUT / "titlepage.md").write_text(TITLEPAGE_MD, encoding="utf-8")

# ---------------------------------------------------------------- contents
olm = {}
for line in open(OCR / "olmocr.jsonl", encoding="utf-8"):
    r = json.loads(line)
    n = int(re.search(r"(\d+)", r["source"]).group(1))
    if n in CONTENTS_PDF_PAGES:
        olm[n] = r["text"]
raw = "\n".join(olm[n] for n in sorted(olm)).replace("“", '"').replace("”", '"')
title_by_num = {int(re.match(r"(\d+)\.", c["title"]).group(1)): c for c in CHAPTERS
                if re.match(r"\d+\.", c["title"])}
md = ["# Contents", ""]
pending = []


def flush():
    if pending:
        md.extend(["*" + " ".join(pending).strip() + "*", ""])
        pending.clear()


for line in raw.splitlines():
    s = line.strip()
    if not s:
        continue
    m_front = re.match(CONTENTS_FRONT_RE + r"\s+([0-9ivxl]+)$", s)
    # chapter line: number + ALL-CAPS title (+ page); sub-entry: number + title + page
    m_ch = re.match(r"^(\d{1,2})\.\s+([A-Z0-9\"“”'’ :,.()–\-]+?)\s*(\d+)?$", s)
    m_sub = re.match(r"^(\d{1,2})\.\s+(.+?)\s+(\d{1,3})$", s)
    if m_front:
        flush()
        md.extend([f"{m_front.group(1)} {plink(m_front.group(2))}", ""])
    elif m_ch and m_ch.group(2).upper() == m_ch.group(2) and len(m_ch.group(2)) > 3:
        flush()
        c = title_by_num.get(int(m_ch.group(1)))
        label = c["title"] if c else s
        page = m_ch.group(3) or (str(c["folio"]) if c else None)
        link = f"[{label}]({xhtml[c['file']]})" if c else label
        # bold paragraph, NOT a heading: '##' here would be nested into the EPUB
        # nav by mark2epub (and produce RSC-012 fragment errors)
        md.extend([f"**{link}**" + (f" — {plink(page)}" if page else ""), ""])
    elif m_sub:
        flush()
        # escaped "1\." so markdown doesn't turn the entries into a nested list
        md.extend([f"{m_sub.group(1)}\\. {m_sub.group(2)} — {plink(m_sub.group(3))}", ""])
    else:
        pending.append(s)          # the italic summary lines under an entry
flush()
first_folio, *rest = CONTENTS_PAGE_STARTS
md.insert(0, SP(first_folio[0]))
for f, key in rest:                 # (folio, start of the first entry on that printed page)
    k = next((i for i, l in enumerate(md) if l.startswith(key)), None)
    if k is None:
        print("WARN contents page start not found:", f, key)
    else:
        md[k:k] = [SP(f), ""]
text = "\n".join(md)
text = "\n\n".join(curly(b) for b in text.split("\n\n"))
(OUT / "contents.md").write_text(text.strip() + "\n", encoding="utf-8")

# ---------------------------------------------------------------- index
idx_src = OCR / "index_agent" / "index.md"
miss = set()
if idx_src.exists():
    idx = idx_src.read_text(encoding="utf-8")

    def relink(m):
        num = m.group(2)
        fn = where.get(num)
        if not fn:
            miss.add(num); return m.group(1)
        return f"{m.group(1)}({xhtml[fn]}#p{num})"

    idx = re.sub(r"(\[[^\]]+\])\(#p(\d+)\)", relink, idx)
    V = [json.loads(l)["observations"] for l in open(OCR / "vision300.jsonl", encoding="utf-8")]
    lines = idx.split("\n")

    def nrm(x):
        return re.sub(r"[^a-z]", "", re.sub(r"\(.*?\)|\[|\]", "", x.lower()))

    for k_page, (pdfp, fol) in enumerate(INDEX_PAGES):
        sp = SP(fol)
        if k_page == 0:
            lines[0:0] = [sp, ""]
            continue
        obs = [o for o in V[pdfp - 1] if o["boundingBox"]["y"] > 0.075 and o["boundingBox"]["x"] < 0.4
               and not re.fullmatch(r"\d+|Index", o["text"].strip())]
        obs.sort(key=lambda o: o["boundingBox"]["y"])
        key = nrm(re.sub(r"[\d,\- ]+$", "", obs[0]["text"]).strip())[:12] if obs else ""
        k = next((i for i, l in enumerate(lines) if key and nrm(l.split("](")[0]).startswith(key)), None)
        if k is None:
            print("WARN index page start not found:", fol); continue
        m = re.match(r"^(\s*- )(.*)$", lines[k])
        lines[k] = m.group(1) + sp + m.group(2) if m else sp + lines[k]
    (OUT / "index.md").write_text("\n".join(lines), encoding="utf-8")

# ---------------------------------------------------------------- description.json
meta = dict(METADATA)
meta["dc:description"] = (HERE / "description.txt").read_text(encoding="utf-8").strip()
desc = {
    "metadata": meta,
    "default_css": ["style.css"],
    "cover_image": "cover.jpeg",
    "accessibility": {
        "accessibilitySummary": A11Y_SUMMARY,
        "accessibilityFeature": ["tableOfContents", "readingOrder", "structuralNavigation",
                                 "alternativeText", "pageBreakMarkers", "index"],
    },
    "chapters": [],
}
for fn, title in order:
    ch = {"markdown": fn, "css": "style.css", "title": title}
    if fn == BODYMATTER_FILE:
        ch["bodymatter"] = True
    desc["chapters"].append(ch)
(OUT / "description.json").write_text(json.dumps(desc, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"{len(order)} files; page anchors {len(where)}; index unresolved pages "
      f"{sorted(miss, key=lambda x: int(x)) or 'none'}")
