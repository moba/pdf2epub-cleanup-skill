#!/usr/bin/env python3
"""OCR/extraction proofreading pass over a pdf2epub markdown dump, via DeepSeek.

Two subcommands:

    run       chunk the book, ask for a JSON diff list of suspected EXTRACTION
              DEFECTS, write proof_raw.json. NEVER touches the markdown.
    finalize  turn a hand-verified subset into proof_fixes.json: minimal core
              edits, merged into non-overlapping uniquely-locatable windows,
              asserted idempotent. clean.py then applies it with str.replace.

    set -a; . ~/.claude/secrets/deepseek.env; set +a
    python3 <skilldir>/deepseek_proof.py run "Book.md" --lang English \
        --book "a 1999 scanned English-language workbook"
    # ... read proof_raw.json, keep only what you verified in context,
    #     save the kept entries as proof_verified.json ...
    python3 <skilldir>/deepseek_proof.py finalize "Book.md" proof_verified.json

Why a diff list and not corrected text: the model cannot silently paraphrase
the author, and every suggestion is checkable in context before it is applied.

Prompted for precision over recall it returned 18 suggestions on a 452-page
scan and all 18 were correct -- recall is the trade. Pair it with the
deterministic vocabulary glue/split scan, which finds a different set.

VERIFY EVERY SUGGESTION IN CONTEXT. Recurring false-positive classes worth
culling wholesale: hyphen -> en/em dash (typography, not damage), and the
non-/pre-/post- prefix compounds ("nonlinear" is a real word; house style is
not a defect). Do NOT cull self-/well- the same way: "selfregulation" is not a
word in any variety.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deepseek  # noqa: E402

SYSTEM = """\
You are a meticulous proofreader checking a PDF-to-markdown extraction of \
{book} for EXTRACTION DEFECTS ONLY. The text is in {lang}.

Report ONLY these classes of defect:
  1. lost space gluing two words together ("aswell", "theother", "Selfesteem")
  2. spurious space splitting one word ("in fants", "pres sure")
  3. hyphen dropped from a compound at a line break, where the unhyphenated
     form is clearly wrong in context
  4. character corruption / OCR letter confusion (l<->I, rn<->m, 0<->O,
     a bare "|" or "1" standing in for the pronoun "I", dropped accents)
  5. digit-range spacing damage ("69- 71", "1997 ;12")
  6. a word that is simply not a word in this context

NEVER report:
  - anything inside <span id="page-N-M"></span>, markdown links like
    [12](#page-40-1), image references ![](_page_5_Picture_2.jpeg), or table rows
  - foreign-language terms, proper names, book titles, journal names,
    scripture references -- these are NOT errors
  - British vs American spelling, hyphenation style, comma style, capitalisation
  - the author's phrasing, grammar, word choice or style. You are NOT editing prose.
  - hyphen to en/em dash changes -- that is typography, not damage

PRECISION OVER RECALL. Only report what you are CERTAIN is an extraction
defect. When in doubt, omit it. An empty result is a perfectly good answer and
is much better than a speculative one.

Answer with a JSON object and nothing else:
{{"findings": [{{"bad": "...", "good": "...", "why": "..."}}]}}

"bad" MUST be an EXACT substring copied character-for-character from the input,
including 3-6 words of surrounding context so the substring is uniquely
locatable in a long file. "good" is that same substring with only the defect
repaired. "why" is a short reason (max 8 words).
"""

HEADING_RE = re.compile(r"^#{1,6} ")
REF_HEADING_RE = re.compile(
    r"^#{1,6}\s*\**\s*(References|Bibliography|Further reading|Literatur|"
    r"Literaturverzeichnis|Index|Notes)\b", re.I)
PIPE_RE = re.compile(r"^\s*\|")
IMG_RE = re.compile(r"^\s*!\[")
SPAN_ONLY_RE = re.compile(r"^\s*(<span id=\"[^\"]*\"></span>\s*)+$")
REFLIKE_RE = re.compile(r"^\s*[-*]?\s*(<span[^>]*></span>\s*)*\[[0-9ivxla]+[A-Za-z]?\]\(#page-")


# --------------------------------------------------------------------- run

def strip_reference_regions(lines):
    """Drop reference/index sections: dense with names and link artefacts,
    they produce nothing but false positives."""
    out, in_ref, dropped = [], False, 0
    for ln in lines:
        if REF_HEADING_RE.match(ln):
            in_ref, dropped = True, dropped + 1
            continue
        if in_ref:
            if HEADING_RE.match(ln):
                in_ref = False
            else:
                dropped += 1
                continue
        out.append(ln)
    return out, dropped


def low_value(line: str) -> bool:
    return bool(PIPE_RE.match(line) or IMG_RE.match(line)
                or SPAN_ONLY_RE.match(line) or REFLIKE_RE.match(line))


def make_chunks(lines, chunk_bytes):
    chunks, cur, size = [], [], 0
    for ln in lines:
        cur.append(ln)
        size += len(ln) + 1
        if size >= chunk_bytes and not ln.strip():
            chunks.append("\n".join(cur))
            cur, size = [], 0
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def keep_chunk(text, min_words):
    body = [l for l in text.split("\n") if l.strip()]
    if len(body) < 3:
        return False, "too short"
    bad = sum(1 for l in body if low_value(l))
    if bad > 0.5 * len(body):
        return False, "%d/%d low-value lines" % (bad, len(body))
    words = sum(len(l.split()) for l in body if not low_value(l))
    if words < min_words:
        return False, "only %d prose words" % words
    return True, ""


def cmd_run(args) -> None:
    with open(args.book_md, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    if args.stop_line:
        lines = lines[: args.stop_line - 1]
    if not args.keep_references:
        lines, dropped = strip_reference_regions(lines)
    else:
        dropped = 0

    raw_chunks = make_chunks(lines, args.chunk_bytes)
    sent, skipped = [], []
    for i, c in enumerate(raw_chunks):
        ok, why = keep_chunk(c, args.min_words)
        (sent if ok else skipped).append((i, c, why))

    print("body lines: %d (reference/index lines dropped: %d)" % (len(lines), dropped))
    print("chunks: %d total, %d sent, %d skipped" % (len(raw_chunks), len(sent), len(skipped)))
    nbytes = sum(len(c) for _, c, _ in sent)
    # measured on two books: ~11k completion tokens per 8 KB chunk, of which
    # ~99% are reasoning tokens. Output, not input, dominates the bill.
    out_tok = len(sent) * 11000
    print("bytes sent: %d  (~%d prompt tokens, ~%d completion tokens incl. "
          "reasoning, est. $%.2f-%.2f total)"
          % (nbytes, nbytes / 3.5, out_tok,
             nbytes / 3.5 / 1e6 * 0.15 + out_tok / 1e6 * 0.60,
             nbytes / 3.5 / 1e6 * 0.30 + out_tok / 1e6 * 1.20))
    if args.dry_run:
        return

    system = SYSTEM.format(book=args.book, lang=args.lang)
    usage = deepseek.Usage(args.model)
    results = [None] * len(sent)

    def work(k):
        idx, text, _ = sent[k]
        reply = deepseek.call(
            [{"role": "system", "content": system},
             {"role": "user", "content": "Proofread this excerpt:\n\n" + text}],
            model=args.model, max_tokens=args.max_tokens, usage=usage, json_mode=True,
        )
        obj = deepseek.parse_json(reply)
        findings = []
        err = None
        if obj is None:
            err = "no parseable reply"
        else:
            if isinstance(obj, dict):
                obj = obj.get("findings") or obj.get("result") or obj.get("diffs") or []
            findings = [f for f in obj if isinstance(f, dict) and f.get("bad")]
        for f in findings:
            f["chunk"] = idx
        results[k] = {"chunk": idx, "findings": findings, "error": err}
        print("chunk %4d -> %2d findings%s" % (idx, len(findings),
                                               "  ERR: " + err if err else ""), flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(work, range(len(sent))))

    all_findings, errors = [], []
    for r in results:
        if r is None:
            continue
        all_findings.extend(r["findings"])
        if r["error"]:
            errors.append(r)

    # a finding whose "bad" is not literally in the source cannot be applied
    src = open(args.book_md, encoding="utf-8").read()
    for f in all_findings:
        f["occurrences"] = src.count(f["bad"])

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.book_md)),
                                   "proof_raw.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"model": args.model, "chunks_sent": len(sent),
                   "errors": errors, "findings": all_findings},
                  fh, indent=1, ensure_ascii=False)
    n_bad = sum(1 for f in all_findings if f["occurrences"] != 1)
    print("\nraw findings: %d  (%d not uniquely locatable -- fix or drop those)"
          % (len(all_findings), n_bad))
    print(usage.report())
    print("wrote " + out)
    print("NEXT: read every finding in context, keep the verified ones in "
          "proof_verified.json, then run: deepseek_proof.py finalize")


# ---------------------------------------------------------------- finalize

def core(bad, good):
    """Strip the shared prefix/suffix: the minimal edit inside the window."""
    i = 0
    while i < min(len(bad), len(good)) and bad[i] == good[i]:
        i += 1
    j = 0
    while j < min(len(bad), len(good)) - i and bad[-1 - j] == good[-1 - j]:
        j += 1
    return i, bad[i:len(bad) - j], good[i:len(good) - j]


def cmd_finalize(args) -> None:
    src = open(args.book_md, encoding="utf-8").read()
    entries = json.load(open(args.verified, encoding="utf-8"))
    if isinstance(entries, dict):
        entries = entries.get("findings", [])
    entries = [e for e in entries if e.get("bad") and e.get("good")
               and e["bad"] != e["good"]]

    cores, unlocatable = [], []
    for e in entries:
        n = src.count(e["bad"])
        if n != 1:
            unlocatable.append((n, e["bad"]))
            continue
        s = src.index(e["bad"])
        off, cb, cg = core(e["bad"], e["good"])
        cores.append({"a": s + off, "b": s + off + len(cb), "cg": cg,
                      "why": e.get("why", "")})
    if unlocatable:
        print("SKIPPED %d entries that are not uniquely locatable:" % len(unlocatable))
        for n, b in unlocatable:
            print("  (%d occurrences) %s" % (n, b[:90]))
    if not cores:
        sys.exit("nothing to apply")

    cores.sort(key=lambda c: (c["a"], -c["b"]))
    uniq, seen = [], set()
    for c in cores:
        k = (c["a"], c["b"], c["cg"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    final_cores = []
    for c in uniq:  # a core contained in the previous (wider) one is redundant
        if final_cores and c["a"] >= final_cores[-1]["a"] and c["b"] <= final_cores[-1]["b"]:
            continue
        final_cores.append(c)
    for x, y in zip(final_cores, final_cores[1:]):
        if y["a"] < x["b"]:
            sys.exit("overlapping edits, resolve by hand: %r / %r" % (x, y))
    print("core edits: %d (from %d entries)" % (len(final_cores), len(entries)))

    regions, cur = [], [final_cores[0]]
    for c in final_cores[1:]:
        if c["a"] - cur[-1]["b"] < args.gap:
            cur.append(c)
        else:
            regions.append(cur)
            cur = [c]
    regions.append(cur)

    def build(region, pad):
        a = max(0, region[0]["a"] - pad)
        b = min(len(src), region[-1]["b"] + pad)
        nl = src.rfind("\n", a, region[0]["a"])      # never cross a newline
        if nl != -1:
            a = nl + 1
        nl = src.find("\n", region[-1]["b"], b)
        if nl != -1:
            b = nl
        bad = src[a:b]
        good = bad
        for c in sorted(region, key=lambda c: -c["a"]):
            good = good[:c["a"] - a] + c["cg"] + good[c["b"] - a:]
        whys, seen_w = [], set()
        for c in region:
            if c["why"] and c["why"] not in seen_w:
                seen_w.add(c["why"])
                whys.append(c["why"])
        return {"bad": bad, "good": good, "why": "; ".join(whys), "_a": a, "_b": b}

    pads = [24] * len(regions)
    for _ in range(60):
        ents = [build(r, p) for r, p in zip(regions, pads)]
        bump = set()
        for i, e in enumerate(ents):
            if src.count(e["bad"]) != 1:
                bump.add(i)
        for i in range(len(ents) - 1):
            if ents[i + 1]["_a"] < ents[i]["_b"]:
                bump.update({i, i + 1})
        for i, e in enumerate(ents):
            for j, f in enumerate(ents):
                if i != j and (e["bad"] in f["bad"] or e["bad"] in f["good"]):
                    bump.update({i, j})
        if not bump:
            break
        for i in bump:
            pads[i] += 14
    else:
        sys.exit("could not separate windows: %s" % sorted(bump))

    final = [{"bad": e["bad"], "good": e["good"], "why": e["why"]} for e in ents]

    def apply_all(text):
        for e in final:
            text = text.replace(e["bad"], e["good"])
        return text

    once = apply_all(src)
    assert once != src
    assert apply_all(once) == once, "apply is not idempotent"
    for e in final:
        assert src.count(e["bad"]) == 1
    print("assertions OK: %d windows, unique, non-overlapping, idempotent" % len(final))
    print("net char delta: %d" % (len(once) - len(src)))

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.book_md)),
                                   "proof_fixes.json")
    json.dump(final, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("wrote %s -- apply it from clean.py:" % out)
    print('    for e in json.load(open("proof_fixes.json")): '
          'text = text.replace(e["bad"], e["good"])')


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run")
    r.add_argument("book_md")
    r.add_argument("--book", default="a book converted from a scanned PDF")
    r.add_argument("--lang", default="English")
    r.add_argument("--model", default=deepseek.DEFAULT_MODEL)
    r.add_argument("--max-tokens", type=int, default=12000)
    r.add_argument("--chunk-bytes", type=int, default=8000)
    r.add_argument("--min-words", type=int, default=80)
    r.add_argument("--workers", type=int, default=5)
    r.add_argument("--stop-line", type=int, help="1-based line where the index starts")
    r.add_argument("--keep-references", action="store_true")
    r.add_argument("--out")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(func=cmd_run)

    f = sub.add_parser("finalize")
    f.add_argument("book_md")
    f.add_argument("verified", help="JSON list of the entries you verified")
    f.add_argument("--gap", type=int, default=70)
    f.add_argument("--out")
    f.set_defaults(func=cmd_finalize)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
