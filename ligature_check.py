#!/usr/bin/env python3
"""Find words whose fi/fl/ff/ft/Th ligature was dropped by the PDF text layer.

Some born-digital PDFs encode ligatures without a usable ToUnicode mapping;
marker 1.x (and pdftotext) then keep only one letter of the ligature:
"finden" -> "fnden", "häufig" -> "häufg", "Stoffe" -> "Stofe",
"Botschaft" -> "Botschaf", "Theater" -> "Teater". The damaged word is one
letter short, and the missing letter sits right after an "f" (i, l, f, t) or
right after a "T"/"t" (h).

For every token, try inserting that one letter at each such position; accept
the repair when the repaired word is attested and the damaged form is not:
  * --speller PATH --lang de : the macOS system spell checker via the bundled
    spellcheck.swift (build: see its header). Needed when the damage is
    systematic — then the correct form never occurs in the book. Run outside
    the Claude Code sandbox (the spell service is blocked inside it).
  * in the book itself (repaired form occurs >= --min-count times) — works
    only when the damage is sporadic;
  * in an optional word list (--words FILE, one word per line; any case).
A repair is proposed only if exactly one candidate is attested (ambiguous
tokens are listed separately).
Output: a JSON list of {"bad", "good", "count_bad", "count_good", "source"}
sorted by count — a proposal to review, never applied automatically.

  ligature_check.py book.md [more.md ...] [--speller ./spellcheck --lang de]
                    [--words wordlist.txt] [--min-count 2] [--apply-to OUT.json]
"""
import argparse, json, re, subprocess, sys
from collections import Counter


def speller_accepts(path, lang, words):
    """Set of words the system speller accepts (one batch call)."""
    r = subprocess.run([path, lang], input="\n".join(words) + "\n",
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"speller failed: {r.stderr.strip()[:200]}")
    ok = set(r.stdout.split("\n")) - {""}
    if words and len(ok) == len(set(words)):
        sys.exit("speller accepted every word — running inside the sandbox? (spell XPC blocked)")
    return ok

TOKEN = re.compile(r"[A-Za-zÄÖÜäöüßÀ-ÿ]+")
AFTER_F = ("i", "l", "f", "t", "h")     # fi, fl, ff, ft (and fh) ligatures


def candidates(w):
    out = set()
    for i, ch in enumerate(w):
        if ch in "fF":
            for c in AFTER_F:
                out.add(w[:i + 1] + c + w[i + 1:])
        if ch in "Tt":
            out.add(w[:i + 1] + "h" + w[i + 1:])
    out.discard(w)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--words", help="optional word list (one word per line)")
    ap.add_argument("--speller", help="path to the compiled spellcheck helper")
    ap.add_argument("--lang", default="en", help="speller language, e.g. de, en (default en)")
    ap.add_argument("--min-count", type=int, default=2,
                    help="book occurrences needed to accept a repair (default 2)")
    ap.add_argument("--max-bad", type=int, default=3,
                    help="ignore damaged forms seen more often than this unless the "
                         "repaired form is at least 3x as frequent (default 3)")
    ap.add_argument("--apply-to", help="write the proposals to this JSON file")
    ap.add_argument("--min-repairs", type=int, default=10,
                    help="distinct repairable words needed to call the book damaged (default 10)")
    ap.add_argument("--force", action="store_true", help="report repairs/review even below --min-repairs")
    a = ap.parse_args()

    text = "\n".join(open(f, encoding="utf-8").read() for f in a.files)
    text = re.sub(r"<[^>]+>|\]\([^)]*\)", " ", text)           # tags, link targets
    counts = Counter(TOKEN.findall(text))
    lower = Counter()
    for w, c in counts.items():
        lower[w.lower()] += c
    wordset = set()
    if a.words:
        wordset = {l.strip().lower() for l in open(a.words, encoding="utf-8", errors="ignore") if l.strip()}

    spelled = set()
    if a.speller:
        allw = set(counts)
        for w in list(counts):
            allw |= candidates(w)
        spelled = speller_accepts(a.speller, a.lang, sorted(allw))

    def real(w):
        return w in spelled or w.lower() in wordset

    found, ambiguous, review = [], [], []
    for w, cb in counts.items():
        if len(w) < 2 or (w.isupper() and len(w) > 1):
            continue                       # acronyms / code keywords
        if real(w):
            # spellers accept many damaged compounds ("ofenbar" = Ofen+bar). If a
            # one-letter ligature repair is also a real word, list it for review.
            alts = [g for g in candidates(w) if real(g)] if spelled or wordset else []
            if alts and len(w) >= 4:
                review.append({"bad": w, "candidates": alts, "count_bad": cb})
            continue
        hits = []
        for g in candidates(w):
            cg = lower[g.lower()]
            if a.speller and g in spelled:
                hits.append((g, cg, "speller"))
            elif cg >= a.min_count and (cb <= a.max_bad or cg >= 3 * cb):
                hits.append((g, cg, "book"))
            elif wordset and g.lower() in wordset:
                hits.append((g, cg, "wordlist"))
        if len(hits) == 1:
            g, cg, src = hits[0]
            found.append({"bad": w, "good": g, "count_bad": cb, "count_good": cg, "source": src})
        elif len(hits) > 1:
            ambiguous.append({"bad": w, "candidates": [h[0] for h in hits], "count_bad": cb})
    found.sort(key=lambda r: (-r["count_bad"], r["bad"]))
    # The damage is systematic per book (one font without a ToUnicode map), so a
    # damaged book yields dozens of repairable words; an undamaged one a handful
    # of coincidences (and the book's own printed typos). Below the threshold,
    # report "no systematic damage" instead of noise.
    damaged = len(found) >= a.min_repairs
    if not damaged and not a.force:
        print(f"# no systematic ligature damage: {len(found)} repairable word(s) "
              f"< --min-repairs {a.min_repairs} (listed below; likely coincidences or printed typos)")
        for r in found:
            print(f'      {r["bad"]} -> {r["good"]}')
        if a.apply_to:
            json.dump({"damaged": False, "repairs": found, "ambiguous": [], "review": []},
                      open(a.apply_to, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return
    for r in found:
        print(f'{r["count_bad"]:4}x  {r["bad"]:<24} -> {r["good"]:<24} '
              f'(seen {r["count_good"]}x, {r["source"]})')
    for r in sorted(ambiguous, key=lambda r: -r["count_bad"]):
        print(f'{r["count_bad"]:4}x  {r["bad"]:<24} -> AMBIGUOUS {r["candidates"]}')
    for r in sorted(review, key=lambda r: -r["count_bad"]):
        print(f'{r["count_bad"]:4}x  {r["bad"]:<24} -> REVIEW (both real words?) {r["candidates"]}')
    print(f"# {len(found)} candidate repairs ({sum(r['count_bad'] for r in found)} occurrences), "
          f"{len(ambiguous)} ambiguous, {len(review)} for review", file=sys.stderr)
    if a.apply_to:
        json.dump({"damaged": True, "repairs": found, "ambiguous": ambiguous, "review": review},
                  open(a.apply_to, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
