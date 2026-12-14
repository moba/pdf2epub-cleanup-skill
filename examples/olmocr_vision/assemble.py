#!/usr/bin/env python3
"""Scanned book: olmOCR page markdown + Apple Vision geometry -> chapter files.

Worked example from one book; all book-specific data lives in bookcfg.py.

Stage 1 (per page)
  * olmOCR text (<OCR_DIR>/olmocr.jsonl) is the wording; every newline is a
    block break (olmOCR uses single newlines for heading/subtitle lines).
  * Vision line boxes (<OCR_DIR>/vision300.jsonl): footnote zone (see
    note_zone) and the first-line indent that decides whether a paragraph runs
    on across the page break.
  * notes: trailing olmOCR blocks from the first zone note on; unnumbered
    blocks append to the current note; a zone that starts unnumbered continues
    the previous page's last note. Notes olmOCR dropped are rebuilt from Vision.
  * footnote refs restored per page, only for that page's note numbers.
  * italics (<OCR_DIR>/italic_agent/italics.jsonl) applied per page.
  * boxed sidebars (bookcfg.SIDEBARS, from sidebar_boxes.py): blocks whose words
    sit inside the box are taken out of the text flow; stage 2 emits them as a
    blockquote after the main-text paragraph they interrupt.
Stage 2: page stream -> chapter files with page-list spans, H1 from the
printed Contents, heading classification, notes as [^label] at file end.

Layout: <work>/<OCR_DIR>/{olmocr.jsonl,vision300.jsonl,pages/} and this script
with bookcfg.py in <work>/<book>/ ; output in <work>/<book>/out/.
"""
import json, re, sys, unicodedata
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from bookcfg import (CHAPTERS, HEADINGS, NOT_HEADINGS, SPECIAL_PAGE, SPECIAL_TEXT,  # noqa
                     REGION_FIXES, OCR_DIR, DUP, BODY, ITALICS_FROM, folio)
try:
    from bookcfg import SIDEBARS   # pdf page -> (y0, y1) of a boxed text sidebar
except ImportError:
    SIDEBARS = {}

OCR = HERE.parent / OCR_DIR
OUT = HERE / "out"


def pagenum(src):
    return int(re.search(r"(\d+)", src).group(1))


LOG = []
def log(*a):
    LOG.append(" ".join(str(x) for x in a))


# ------------------------------------------------------------------ loading
def load():
    olm = {}
    for line in open(OCR / "olmocr.jsonl", encoding="utf-8"):
        if line.strip():
            r = json.loads(line); olm[pagenum(r["source"])] = r
    vis = {i: json.loads(l)["observations"]
           for i, l in enumerate(open(OCR / "vision300.jsonl", encoding="utf-8"), 1)}
    ital = defaultdict(list)
    p = OCR / "italic_agent" / "italics.jsonl"
    if p.exists():
        for l in open(p, encoding="utf-8"):
            r = json.loads(l); ital[pagenum(r["page"])].append(r)
    return olm, vis, ital


# ------------------------------------------------------------------ geometry
NOTE_RE = re.compile(r"^(\d{1,2})\.\s")


def vlines(obs, fol):
    out = []
    for o in obs:
        b = o["boundingBox"]; t = o["text"].strip()
        if b["y"] < 0.075 or not t or (fol and t == fol):
            continue
        out.append((b["y"], b["x"], b["width"], t))
    return sorted(out)


NUM_RE = re.compile(r"^(\d{1,2}|[S5])\.\s")


def note_zone(lines):
    """index of the first footnote line, or None.

    Candidate = a line after a vertical gap >= .05 in the lower 70 % of the page.
    Valid only if everything from there to the page foot is footnote material:
    split into blocks at gaps > .03 (a new note) - every block after the first
    must start "N. "; the first block may be a continuation (unnumbered) only
    if it is full-width; multi-line blocks must have tight (note) line pitch.
    """
    for i in range(1, len(lines)):
        gap = lines[i][0] - lines[i - 1][0]
        if gap < 0.05 or lines[i][0] < 0.3:
            continue
        rest = lines[i:]
        blocks_, cur = [], [rest[0]]
        for a, b in zip(rest, rest[1:]):
            if b[0] - a[0] > 0.03 or NUM_RE.match(b[3]) and b[0] - a[0] > 0.027:
                blocks_.append(cur); cur = [b]
            else:
                cur.append(b)
        blocks_.append(cur)
        ok = True
        for k, bl in enumerate(blocks_):
            numbered = bool(NUM_RE.match(bl[0][3]))
            if not numbered and (k > 0 or bl[0][2] < 0.5):
                ok = False; break
            ps = sorted(b[0] - a[0] for a, b in zip(bl, bl[1:]))
            limit = 0.0245 if numbered else 0.0222     # Vision skips note lines -> noisy pitch
            if ps and ps[(len(ps) - 1) // 2] >= limit:
                ok = False; break
        if ok:
            return i
    return None


def geometry(obs, fol):
    lines = vlines(obs, fol)
    if not lines:
        return None
    longs = sorted(x for y, x, w, t in lines if w > 0.55)
    margin = longs[len(longs) // 2] if longs else min(l[1] for l in lines)
    z = note_zone(lines)
    zone = lines[z:] if z is not None else []
    notes, cont, vtext = [], False, []
    for k, (y, x, w, t) in enumerate(zone):
        m = NOTE_RE.match(t)
        last = max([x for x in notes if x is not None], default=0)
        if m and int(m.group(1)) > last:
            notes.append(int(m.group(1))); vtext.append([t]); continue
        if not vtext:
            cont = True; vtext.append([t]); notes.append(None)
        else:
            vtext[-1].append(t)
    body = lines[:z] if z is not None else lines
    return {"margin": margin, "first_x": body[0][1] if body else None,
            "first_text": body[0][3] if body else "", "notes": notes,
            "vnotes": [" ".join(v) for v in vtext], "body_lines": [b[3] for b in body]}


def split_sidebar(bl, obs, box):
    """(main, aside): a block goes to the sidebar when more of its words were
    read by Vision inside the box than outside it."""
    inside, outside, in_lines = Counter(), Counter(), set()
    for o in obs:
        b = o["boundingBox"]
        cy = b["y"] + b["height"] / 2
        if box[0] <= cy <= box[1]:
            in_lines.add(norm(o["text"]))
        (inside if box[0] <= cy <= box[1] else outside).update(
            norm(w) for w in o["text"].split() if norm(w))
    main, aside = [], []
    for b in bl:
        t = [norm(w) for w in re.sub(r"<[^>]+>", " ", b).split() if norm(w)]
        i = sum(1 for w in t if inside[w]); o_ = sum(1 for w in t if outside[w])
        whole = norm(re.sub(r"<[^>]+>", " ", b)) in in_lines     # e.g. the box title
        (aside if t and (i > o_ or whole) else main).append(b)
    return main, aside


# ------------------------------------------------------------------ text utils
def blocks(text):
    return [b.strip() for b in re.split(r"\n+", text) if b.strip()]


def is_furniture(b, fol):
    s = re.sub(r"[*#_]", "", b).strip()
    if re.fullmatch(r"[\divxlc]{1,4}", s) and (s == fol or s.isdigit()):
        return True
    if fol and len(s) < 90 and (s.endswith(" " + fol) or s.startswith(fol + " ")) \
            and not s.endswith("."):
        return True
    return False


def dehyphen_join(a, b, vocab):
    """join two line/page halves; a ends with '-'."""
    m1 = re.search(r"(\w+)-$", a); m2 = re.match(r"(\w+)", b)
    if not (m1 and m2):
        return a + b
    whole = (m1.group(1) + m2.group(1)).lower()
    hyph = (m1.group(1) + "-" + m2.group(1)).lower()
    if vocab[hyph] > vocab[whole]:
        return a + b
    return a[:-1] + b


# ------------------------------------------------------------------ italics
QCLS = {"'": "['’‘]", "’": "['’‘]", "‘": "['’‘]", '"': '["“”]', "“": '["“”]',
        "”": '["“”]', "-": "[-–—]", "–": "[-–—]", "—": "[-–—]"}


def tok_re(tok):
    return "".join(QCLS.get(c, re.escape(c)) for c in tok)


def apply_italics(paras, runs, n):
    """paras: list of str (body blocks of one page). returns new list."""
    if not runs:
        return paras
    words_ital = [0] * len(paras)
    spans = [[] for _ in paras]
    for r in runs:
        toks = r["run"].split()
        # a fully italic printed line that is a whole block (repeated datelines etc.)
        if r.get("whole_line"):
            eq = [i for i, p in enumerate(paras) if norm(p) == norm(r["run"])]
            if eq:
                for i in eq:
                    words_ital[i] = len(paras[i].split())
                continue
        # strip trailing footnote digits glued by Vision ("yearii 2")
        pat = r"\s+".join(tok_re(t) for t in toks)
        found = False
        for ctx in (lambda: (r["before"], r["after"]), lambda: ("", "")):
            bef, aft = ctx()
            full = ""
            if bef: full += r"\s+".join(tok_re(t) for t in bef.split()) + r"\s+"
            full += "(" + pat + ")"
            if aft: full += r"\s+" + r"\s+".join(tok_re(t) for t in aft.split())
            hits = [(i, m) for i, p in enumerate(paras) for m in re.finditer(full, p)]
            if len(hits) == 1:
                i, m = hits[0]
                spans[i].append(m.span(1)); words_ital[i] += len(toks); found = True
                break
        if not found:
            log(f"p{n}: italic run not anchored: {r['run'][:60]}")
    out = []
    for i, p in enumerate(paras):
        nw = len(p.split())
        if nw and words_ital[i] >= 0.6 * nw and not p.startswith("#"):
            out.append(wrap_italic(p)); continue
        # apply spans right-to-left, merge overlaps
        sp = sorted(set(spans[i]))
        merged = []
        for s, e in sp:
            if merged and s <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
            else:
                merged.append((s, e))
        for s, e in reversed(merged):
            while s > 0 and p[s - 1].isalpha():          # never start/end inside a word
                s -= 1
            while e < len(p) and p[e].isalpha():
                e += 1
            seg = p[s:e]
            # keep trailing punctuation outside
            mm = re.match(r"^(.*?)([.,;:]?)$", seg, re.S)
            core, tail = mm.group(1), mm.group(2)
            if not core.strip() or "*" in core:
                continue
            p = p[:s] + "*" + core + "*" + tail + p[e:]
        out.append(p)
    return out


def wrap_italic(p):
    p = p.replace("*", "")
    m = re.match(r"^(.*?)(\[\^[^\]]+\])?([.,;:]?)$", p, re.S)
    return f"*{p.strip()}*" if not m else f"*{m.group(1).rstrip()}*{m.group(3) or ''}{m.group(2) or ''}" \
        if False else f"*{p.strip()}*"


# ------------------------------------------------------------------ stage 1
def stage1(olm, vis, ital):
    pages = []
    for n in sorted(olm):
        if n in DUP:
            continue
        fol = folio(n); r = olm[n]
        if r.get("error"):
            log(f"p{n}: OCR ERROR {r['error']}")
        text = SPECIAL_PAGE.get(n, r.get("text", ""))
        text = text.translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789"))
        text = re.sub(r"<sup>(\d{1,2})</sup>", r"\1", text)
        bl = [b for b in blocks(text) if not is_furniture(b, fol)]
        asides = []
        if n in SIDEBARS:
            bl, asides = split_sidebar(bl, vis.get(n, []), SIDEBARS[n])
            log(f"p{n}: {len(asides)} sidebar block(s)")
        g = geometry(vis.get(n, []), fol) if n in BODY else None
        notes = []          # [num or None, text]
        if g and g["notes"]:
            want = g["notes"]
            first = want[0]
            k = None
            for i in range(len(bl) - 1, -1, -1):
                m = NOTE_RE.match(bl[i])
                if first is not None and m and int(m.group(1)) == first:
                    k = i; break
            if first is None:            # continuation (or a misread number): match by wording
                w = re.sub(r"^\S{1,3}\.\s", "", g["vnotes"][0])
                key = norm(" ".join(w.split()[:5]))[:20]
                for i in range(len(bl) - 1, -1, -1):
                    if norm(NOTE_RE.sub("", bl[i], 1)).startswith(key):
                        k = i
                        m = NOTE_RE.match(bl[i])
                        if m and re.match(r"^[S5]\.\s", g["vnotes"][0]):
                            want = [int(m.group(1))] + want[1:]      # "S." was "5."
                        elif m:
                            bl[i] = NOTE_RE.sub("", bl[i], 1)        # olmOCR numbered a continuation
                        break
            if k is not None:
                for b in bl[k:]:
                    m = NOTE_RE.match(b)
                    if m and (not notes or notes[-1][0] is None or int(m.group(1)) > notes[-1][0]):
                        notes.append([int(m.group(1)), NOTE_RE.sub("", b, 1)])
                    elif notes:
                        notes[-1][1] += "\n\n" + b
                    else:
                        notes.append([None, b])
                bl = bl[:k]
                got = [x[0] for x in notes]
                for j, num in enumerate(want):
                    if num not in got:
                        log(f"p{n} f{fol}: note {num} missing in olmOCR, taken from Vision")
                        notes.append([num, NOTE_RE.sub("", g["vnotes"][j], 1)])
                notes.sort(key=lambda x: (x[0] is not None, x[0] or 0))
            else:
                log(f"p{n} f{fol}: olmOCR has no notes {want}; taken from Vision")
                for j, num in enumerate(want):
                    notes.append([num, NOTE_RE.sub("", g["vnotes"][j], 1) if num else g["vnotes"][j]])
        if n >= ITALICS_FROM:
            nt = [t for _, t in notes]
            res = apply_italics(bl + asides + nt, ital.get(n, []), n)
            bl, asides = res[:len(bl)], res[len(bl):len(bl) + len(asides)]
            for j, t in enumerate(res[len(bl) + len(asides):]):
                notes[j][1] = t
        indent = (g["first_x"] - g["margin"]) if g and g["first_x"] is not None else None
        pages.append({"n": n, "folio": fol, "blocks": bl, "asides": asides, "notes": notes, "indent": indent,
                      "vbody": g["body_lines"] if g else []})
    return pages


def norm(s):
    s = unicodedata.normalize("NFKD", s)
    return re.sub(r"[^a-z0-9]", "", s.lower())


# ------------------------------------------------------------------ stage 2
def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48].strip("-")


def heading_level(b):
    s = re.sub(r"<span[^>]*></span>", "", b).strip()
    if s in NOT_HEADINGS or not s or s.startswith("[^"):
        return None
    if s in HEADINGS:
        return HEADINGS[s]
    core = s.strip("*").strip()
    if len(core) > 95 or "[^" in core:
        return None
    if re.match(r"^Part [IVX]+:\s", core):
        return 2
    if re.match(r"^\d{1,2}\.\s+[A-Z“\"‘']", core) and not re.search(r"[.,;:][\"”’*]*$", core):
        return 2
    words = core.split()
    if (len(words) <= 10 and not re.search(r"[.,;:]$", core) and core[0].isupper()
            and not re.search(r"\d{4}$", core)
            and sum(w[0].isupper() for w in words if len(w) > 3) >= max(1, len([w for w in words if len(w) > 3]) * 0.6)):
        return 3
    return None


def span(fol):
    return f'<span epub:type="pagebreak" role="doc-pagebreak" id="p{fol}" aria-label="{fol}"></span>'


def place_ref(blocks_, num, lab):
    pat = re.compile(r"(?<=[A-Za-z.,;:!?\"'”’)\]*])" + str(num) + r"(?![\d])")
    for i, b in enumerate(blocks_):
        if b.startswith("[^"):
            continue
        m = pat.search(b)
        if m:
            blocks_[i] = b[:m.start()] + f"[^{lab}]" + b[m.end():]
            return True
    return False


def place_ref_vision(blocks_, vbody, num, lab):
    """Vision kept the mark ('…word."2'): insert after the same words in olmOCR's text."""
    for line in vbody:
        m = re.search(r"((?:\S+\s+){2,5}\S*?[A-Za-z.,;:!?\"'”’)])" + str(num) + r"(?!\d)", line)
        if not m:
            continue
        words = m.group(1).split()
        pat = r"\s+".join(tok_re(w) for w in words)
        hits = [(i, mm) for i, b in enumerate(blocks_) for mm in re.finditer(pat, b)]
        if len(hits) == 1:
            i, mm = hits[0]
            blocks_[i] = blocks_[i][:mm.end()] + f"[^{lab}]" + blocks_[i][mm.end():]
            return True
    return False


def aside_md(paras, lead=""):
    """a boxed sidebar as one blockquote; a short first line is its (bold) title."""
    out = []
    for j, x in enumerate(paras):
        x = re.sub(r"^#{1,6}\s+", "", x.strip())
        core = x.replace("*", "").strip()
        if j == 0 and len(core) < 90 and not re.search(r"[.,;:!?]$", core):
            x = "**" + core + "**"
        out.append(re.sub(r"^[•·]\s*", "- ", x))
    out[0] = lead + out[0]
    return "\n>\n".join("> " + x for x in out)


def open_ended(b):
    s = re.sub(r"<span[^>]*></span>|\[\^[^\]]+\]", "", b).rstrip().rstrip("*").rstrip()
    return bool(s) and not s.startswith(("#", ">")) and not re.search(r"[.!?:;”\")\]…]$", s)


def stage2(pages):
    vocab = Counter(w.lower() for p in pages for b in p["blocks"]
                    for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", b))
    for p in pages:
        for b in p["blocks"]:
            for w in re.findall(r"[A-Za-z]+-[A-Za-z]+", b):
                a, c = w.split("-", 1); vocab[(a + c).lower()] += 0
    by_n = {p["n"]: p for p in pages}
    files = []                        # [fname, title, list_of_blocks, notes(list), bodymatter]
    chapter_at = {c["pdf"]: c for c in CHAPTERS}
    cur = None
    heads = Counter()
    for p in pages:
        n = p["n"]
        if n not in BODY:
            continue
        blocks_ = list(p["blocks"])
        if n in chapter_at:
            c = chapter_at[n]
            cur = {"file": c["file"], "title": c["title"], "blocks": [], "notes": [],
                   "labels": Counter(), "pending_note": None}
            files.append(cur)
            # drop the printed title lines: leading blocks whose words are in the title
            tw = set(norm(w) for w in re.findall(r"\w+", c["title"] + " " + c.get("print", "")))
            while blocks_ and set(norm(w) for w in re.findall(r"\w+", blocks_[0])) <= tw | {""}:
                log(f"p{n}: dropped title block: {blocks_[0][:70]}")
                blocks_.pop(0)
            h1 = f"# {c['title']}"
            cur["blocks"].append(h1)
            first_new = True
        else:
            first_new = p["indent"] is None or p["indent"] > 0.02
            # an indented first line can still continue a sentence (block quotations):
            # previous block open-ended + lowercase continuation -> join
            if first_new and cur and cur["blocks"] and blocks_:
                pv = re.sub(r"<span[^>]*></span>", "", cur["blocks"][-1]).rstrip()
                if pv and not re.search(r"[.!?:;”\"*)\]]$", pv) and re.match(r"[*“\"]?[a-z]", blocks_[0]) \
                        and not pv.startswith("#"):
                    first_new = False
                    log(f"p{n}: joined indented continuation: …{pv[-30:]} | {blocks_[0][:30]}")
        # footnote refs on this page
        asides = list(p.get("asides", []))
        nb = len(blocks_)
        blocks_ = blocks_ + asides                         # note refs may sit in a sidebar
        nums = [x[0] for x in p["notes"] if x[0] is not None]
        labmap = {}
        for num in nums:
            cur["labels"][num] += 1
            lab = f"{num}" if cur["labels"][num] == 1 else f"{num}-{cur['labels'][num]}"
            labmap[num] = lab
            done = place_ref(blocks_, num, lab)
            if not done:                                   # mark dropped by olmOCR: anchor via Vision
                done = place_ref_vision(blocks_, p["vbody"], num, lab)
                if done:
                    log(f"p{n} f{p['folio']}: ref {num} placed via Vision anchor")
            if not done:                                   # ref printed on the next page
                nxt = by_n.get(n + 1) or by_n.get(n + 2)
                if nxt and place_ref(nxt["blocks"], num, lab):
                    log(f"p{n} f{p['folio']}: ref {num} found on next page")
                    done = True
            if not done:
                log(f"p{n} f{p['folio']}: no in-text ref for note {num}; appended to last block")
                if blocks_:
                    blocks_[-1] += f"[^{lab}]"
        for num, t in p["notes"]:
            if num is None and cur["notes"]:
                prev_t = cur["notes"][-1][1].rstrip()
                if re.search(r"[A-Za-z]-$", prev_t) and re.match(r"[a-z]", t):
                    cur["notes"][-1][1] = prev_t[:-1] + t            # hyphenated across the page
                elif not re.search(r"[.!?:”\")*]$", prev_t):
                    cur["notes"][-1][1] = prev_t + " " + t           # sentence runs on
                else:
                    cur["notes"][-1][1] += "\n\n" + t
            elif num is None:
                log(f"p{n}: orphan note continuation: {t[:60]}")
            else:
                cur["notes"].append([labmap[num], t])
        blocks_, asides = blocks_[:nb], blocks_[nb:]
        # page-list span + join
        sp = span(p["folio"])
        if not blocks_:
            if asides:                                     # sidebar-only page: span travels with it
                box = aside_md(asides, sp)
                if cur["blocks"] and open_ended(cur["blocks"][-1]):
                    cur.setdefault("pending", []).append(box)
                else:
                    cur["blocks"].extend(cur.pop("pending", []) + [box])
            else:
                cur["blocks"].append(sp)
            continue
        mark = len(cur["blocks"])
        if n in chapter_at:
            cur["blocks"].insert(len(cur["blocks"]) - 1, sp)   # before H1
        prev = cur["blocks"][-1] if cur["blocks"] else ""
        joinable = (not first_new and prev and not prev.startswith(("#", ">"))
                    and heading_level(blocks_[0]) is None and heading_level(prev) in (None, 3)
                    and not re.search(r"^\d{1,2}\.\s|^Part [IVX]", prev))
        if n in chapter_at:
            cur["blocks"].extend(blocks_)
        elif joinable:
            a = prev
            b0 = blocks_[0]
            if re.search(r"[A-Za-z]-$", a):
                joined = dehyphen_join(a, b0, vocab)
                # put span between the halves of the word? put it after the word
                m = re.match(r"\S*", joined[len(a) - 1:])
                cut = len(a) - 1 + m.end()
                joined = joined[:cut] + sp + joined[cut:]
            else:
                joined = a + " " + sp + b0
            cur["blocks"][-1] = joined
            cur["blocks"].extend(blocks_[1:])
        else:
            cur["blocks"].append(sp + blocks_[0])
            cur["blocks"].extend(blocks_[1:])
        if cur.get("pending"):
            # sidebars deferred from earlier pages: after the paragraph they interrupted
            # (joined above), or before this page's text if it did not run on
            cur["blocks"][mark:mark] = cur.pop("pending")
        if asides:
            box = aside_md(asides)
            if open_ended(cur["blocks"][-1]):
                cur.setdefault("pending", []).append(box)
            else:
                cur["blocks"].append(box)
    for f in files:
        f["blocks"].extend(f.pop("pending", []))
    return files


FILE_FIXES = defaultdict(list)
for _fp in (HERE / "adjudicate" / "fixes.json", HERE / "manual_fixes.json", HERE / "proof" / "proof_file_fixes.json"):
    if _fp.exists():
        for _fx in json.load(open(_fp, encoding="utf-8")):
            FILE_FIXES[_fx["file"]].append(_fx)


def curly(b):
    """English typographic quotes by position; markup (tags, link targets) untouched."""
    parts = re.split(r"(<[^>]+>|\]\([^)]*\)|\[\^[^\]]+\])", b)
    for k in range(0, len(parts), 2):
        s = parts[k].replace("“", '"').replace("”", '"')
        s = re.sub(r'(^|[\s(\[—–*_-])"', r"\1“", s)
        s = s.replace('"', "”")
        s = re.sub(r"(^|[\s(\[“—–*_-])'(?=\w)", r"\1‘", s)
        s = s.replace("'", "’")
        parts[k] = s
    return "".join(parts)


def render(files):
    OUT.mkdir(exist_ok=True)
    heads = Counter()
    for f in files:
        lines = []
        lvls = [heading_level(b) for b in f["blocks"][1:]]
        promote = 2 not in lvls
        for k, b in enumerate(f["blocks"]):
            lv = heading_level(b) if k else None
            if lv == 3 and promote:
                lv = 2
            core = re.sub(r"<span[^>]*></span>", "", b)
            if lv:
                f.setdefault("heads", []).append((lv, core))
                spans_ = "".join(re.findall(r"<span[^>]*></span>", b))
                if spans_:
                    lines.append(spans_)
                lines.append("#" * lv + " " + core.strip("* "))
            else:
                lines.append(b)
                if len(core) < 90 and not core.startswith("#") and not re.search(r"[.,;:?!\"”)]\**$", core):
                    heads[core] += 1
        text = "\n\n".join(lines)
        for old, new in SPECIAL_TEXT:
            if old in text:
                text = text.replace(old, new)
        text = "\n\n".join(curly(b) for b in text.split("\n\n"))
        if f["notes"]:
            text += "\n\n" + "\n\n".join(
                f"[^{lab}]: " + curly(t).replace("\n\n", "\n\n    ") for lab, t in f["notes"])
        for fx in FILE_FIXES.get(f["file"], []):              # image-verified word fixes
            c = text.count(fx["old"])
            if c == 1:
                text = text.replace(fx["old"], fx["new"])
            elif fx["new"] in text:
                log(f"{f['file']}: fix already present: {fx['new'][:50]}")
            else:
                log(f"{f['file']}: FIX NOT APPLIED ({c} hits): {fx['old'][:50]}")
        for rf, start, end, new in REGION_FIXES:
            if rf != f["file"]:
                continue
            i = text.find(start); j = text.find(end, i)
            if i < 0 or j < 0:
                log(f"{rf}: REGION NOT FOUND: {start[:40]}"); continue
            text = text[:i] + new + text[j + len(end):]
        (OUT / f["file"]).write_text(text.strip() + "\n", encoding="utf-8")
    with open(HERE / "heading_candidates.txt", "w", encoding="utf-8") as fh:
        for f in files:
            for lv, h in f.get("heads", []):
                fh.write(f"H{lv}\t{f['file']}\t{h}\n")
        fh.write("\n# short non-heading blocks\n")
        for h, c in heads.most_common():
            if h.strip():
                fh.write(f"{c}\t{h}\n")


def main():
    olm, vis, ital = load()
    pages = stage1(olm, vis, ital)
    json.dump(pages, open(HERE / "pages.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    files = stage2(pages)
    render(files)
    (HERE / "assemble_log.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    print(f"{len(pages)} pages, {len(files)} files, {len(LOG)} log lines")


if __name__ == "__main__":
    main()
