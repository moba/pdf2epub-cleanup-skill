#!/usr/bin/env python3
"""Word-level cross-engine diff: olmOCR page text vs Apple Vision lines, per page.

    xocr_words.py olmocr.jsonl vision300.jsonl [--pages 9-132] [--head-y 0.075]
                  [--foot-y 0.9] [--out disagreements.json]

Every token hunk where the two engines disagree after normalisation becomes one
entry for image adjudication:

  {"page": 51, "vision": "...", "olm": "...", "ctx": "<olm tokens before> ⟨⟩ <after>",
   "lines": [obs indices], "bbox": [x0, y0, x1, y1]}

"lines"/"bbox" (normalised, top-left origin) locate the hunk on the page image:
the Vision lines holding the hunk's Vision tokens, or for an olmOCR-only hunk the
Vision line where it would sit. Feed the list to adjudicate_crops.py.

Normalisation drops what is not a reading difference: markdown and HTML, case,
quote styles, line-break hyphenation in Vision ("Begeg- nung"), running heads
and folios (Vision lines above --head-y / bare numbers below --foot-y). Hunks of
digits/single letters only, Vision-only single tokens, olmOCR-only runs under
3 tokens (folios, note numbers, stray marks), olmOCR-only running heads, and
hunks that differ only by a note marker (digits: olmOCR "word5", Vision
"wordi23") or by Vision reading a curly quote as an "i" glued at a word boundary
("iFinally", "youiRecognition") are skipped - note refs are checked separately
(superscript_marks.py). Every skipped hunk is written with its reason to
<out>.skipped.json: read it once per book, the filters are tuned on English and
German print and a new face can produce a real error of the same shape. Tokens are Unicode
words, so umlauts, French accents and diacritics compare as printed.

Input pages are matched by the number in olmOCR's "source" (p-051.jpg -> 51) and
by line number in vision300.jsonl (line i = page i).
"""
import argparse, difflib, json, re


def page_of(src):
    return int(re.findall(r"\d+", src.rsplit("/", 1)[-1])[-1])


def clean(s):
    s = re.sub(r"<[^>\n]{1,200}>", " ", s)                 # html, page spans
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)              # images
    s = re.sub(r"\[\^[^\]]+\]", " ", s)                      # footnote refs
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.M)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("„", '"').replace("»", '"').replace("«", '"').replace("›", "'").replace("‹", "'")
    return s.replace("*", "").replace("_", " ")


TOK = re.compile(r"[^\W_]+(?:'[^\W_]+)?")


def vision_tokens(obs, head_y, foot_y):
    """tokens with their obs index; line-end hyphenation joined across lines."""
    out = []                                                   # [token, obs index]
    lines = [(i, o) for i, o in enumerate(obs)
             if o["text"].strip() and o["boundingBox"]["y"] >= head_y
             and not (o["boundingBox"]["y"] > foot_y and re.fullmatch(r"[\dıб]{1,3}", o["text"].strip()))]
    carry = None
    for i, o in lines:
        t = clean(o["text"]).strip()
        toks = TOK.findall(t)
        if not toks:
            continue
        if carry is not None:                                  # "Begeg-" + "nung"
            out[carry][0] += toks[0]
            toks = toks[1:]
            carry = None
        out += [[w, i] for w in toks]
        if re.search(r"[^\W\d_]-$", t) and out:
            carry = len(out) - 1
    return out


from collections import Counter
VOCAB = Counter()


def quote_i(vt, ot):
    """Vision read a curly opening quote as a glued "i": the Vision string equals
    olmOCR's after deleting "i"s that sit exactly at olmOCR word boundaries
    ("iFinally", "youiRecognition", "babyiknew", "“I" -> "iI"). An "i" dropped
    *inside* a word ("sein" -> "sen") is not at a boundary and stays a
    disagreement; so does any Vision token that is itself a word of the book
    (olmOCR "fre" against Vision "frei" is a real difference)."""
    wordlike = lambda t: t.islower() or t.istitle() or t.isupper() and len(t) > 2   # not "iI", "youiRecognition"
    if any(wordlike(t) and VOCAB.get(t.lower(), 0) >= 2 and t.lower() not in {o.lower() for o in ot} for t in vt):
        return False
    jv, jo = "".join(vt), "".join(ot)
    if len(jv) <= len(jo):
        return False
    bounds, pos = {0}, 0
    for t in ot:
        pos += len(t); bounds.add(pos)
    from functools import lru_cache

    @lru_cache(None)
    def ok(k, j):
        if k == len(jv):
            return j == len(jo)
        if jv[k] == "i" and j in bounds and ok(k + 1, j):
            return True
        return j < len(jo) and jv[k].lower() == jo[j].lower() and ok(k + 1, j + 1)
    return ok(0, 0)


def noise(vt, ot, head):
    """reason string if a hunk is not a reading difference, else None.
    vt: [[token, obs]] (Vision), ot: [token] (olmOCR), original case."""
    va = [v[0] for v in vt]
    if not va and {t.lower() for t in ot} <= head:
        return "running head"
    # note marker: olmOCR keeps the superscript as glued digits ("Clinic5"), Vision
    # drops it or reads it as "i"+digits ("consciousnessi23") - only digits differ,
    # or Vision's extra is "i" FOLLOWED BY digits; a bare trailing i/l is a real
    # difference ("Modell"/"Model") and is not skipped
    strip_o = [re.sub(r"\d+$", "", t).lower() for t in ot]
    strip_v = [re.sub(r"(?:i?\d+)$", "", t).lower() for t in va]
    if len(va) == len(ot) and strip_o == strip_v and any(re.search(r"\d$", t) for t in va + ot):
        return "note marker"
    if va and quote_i(va, ot):
        return "quote read as i"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("olm"); ap.add_argument("vision")
    ap.add_argument("--pages", default="")
    ap.add_argument("--head-y", type=float, default=0.075)
    ap.add_argument("--foot-y", type=float, default=0.9)
    ap.add_argument("--out", default="disagreements.json")
    a = ap.parse_args()
    want = None
    if a.pages:
        lo, hi = (int(x) for x in a.pages.split("-"))
        want = range(lo, hi + 1)
    vis = {i: json.loads(l)["observations"] for i, l in enumerate(open(a.vision, encoding="utf-8"), 1)}
    from collections import Counter
    for line in open(a.olm, encoding="utf-8"):                 # the book's own words, from olmOCR
        if line.strip():
            VOCAB.update(t.lower() for t in TOK.findall(clean(json.loads(line).get("text", ""))))
    out, skipped = [], []
    for line in open(a.olm, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        n = page_of(r["source"])
        if want and n not in want or n not in vis:
            continue
        obs = vis[n]
        V = vision_tokens(obs, a.head_y, a.foot_y)
        head = {w.lower() for o in obs if o["boundingBox"]["y"] < a.head_y for w in TOK.findall(clean(o["text"]))}
        text = clean(r.get("text", ""))
        text = re.sub(r"([^\W\d_])-\s*\n\s*([^\W\d_])", r"\1\2", text)
        Braw = TOK.findall(text)
        A = [v[0].lower() for v in V]; B = [t.lower() for t in Braw]
        sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            va, ob = A[i1:i2], B[j1:j2]
            if "".join(va) == "".join(ob):                    # spacing / hyphenation only
                continue
            if all(re.fullmatch(r"\d+|[^\W\d_]", t) for t in va + ob):
                continue
            if tag == "insert" and len(ob) < 3:
                continue
            entry = {"page": n, "vision": " ".join(V[k][0] for k in range(i1, i2))[:300],
                     "olm": " ".join(Braw[j1:j2])[:300]}
            why = noise(V[i1:i2], Braw[j1:j2], head)
            if why:
                skipped.append(dict(entry, reason=why))
                continue
            if tag == "delete" and len(va) < 2:
                continue
            if i2 > i1:
                li = sorted({V[k][1] for k in range(i1, i2)})
            else:                                              # olmOCR-only: where it would sit
                k = min(i1, len(V) - 1)
                li = [V[k][1]] if V else []
            bb = [obs[i]["boundingBox"] for i in li]
            box = [min(b["x"] for b in bb), min(b["y"] for b in bb),
                   max(b["x"] + b["width"] for b in bb), max(b["y"] + b["height"] for b in bb)] if bb else None
            out.append({**entry,
                        "ctx": " ".join(Braw[max(0, j1 - 6):j1]) + " ⟨⟩ " + " ".join(Braw[j2:j2 + 6]),
                        "lines": li, "bbox": [round(v, 4) for v in box] if box else None})
    for k, d in enumerate(out):
        d["id"] = k
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    sk = a.out.rsplit(".", 1)[0] + ".skipped.json"
    json.dump(skipped, open(sk, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    from collections import Counter
    print(f"{len(out)} hunks on {len({d['page'] for d in out})} pages -> {a.out}")
    print(f"skipped as noise: {len(skipped)} -> {sk} "
          + str(dict(Counter(d['reason'] for d in skipped))) + " - read it once per book")


if __name__ == "__main__":
    main()
