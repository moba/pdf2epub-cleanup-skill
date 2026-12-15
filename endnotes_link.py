#!/usr/bin/env python3
"""Link a book's printed endnotes ("Notes"/"Anmerkungen" section) to their in-text
markers and move each note into the chapter file that cites it, as [^n] footnotes.

    endnotes_link.py OUT_DIR groups.json [--dry-run]

groups.json:
  {"notes_file": "20-notes.md",
   "groups": [
     {"heading": "Preface", "files": ["01-preface.md"]},
     {"heading": "Part One: Early Years",
      "files": ["02-part-one.md", "03-first-case.md", "04-second-case.md"]}, ...]}

A group is one numbering run in the notes section, introduced by its heading
(a markdown heading or a paragraph equal to it); it may span several chapter
files when the book numbers notes per part. Inside a group a paragraph that
starts with "N " / "N. " / "[N]" opens note N; any other paragraph continues the
previous note.

Markers: OCR leaves a superscript note number as a digit run glued to the
preceding character ("word3", "»…«12", "work.4"), or as <sup>N</sup> /
Unicode superscripts. Candidates are matched to 1..N of the group by
longest-common-subsequence over their values in reading order, so a misread
or a stray digit cannot shift the numbering. A note with no marker found gets
an INFERRED anchor at the end of the block before the next linked marker —
every inferred placement is printed: check it on the page image.

The notes file is emptied of the linked notes (it keeps anything unmatched);
remove it from description.json/bookcfg when it is empty. Run after all other
text fixes, on the files you ship. Idempotent: refuses to run on files that
already contain [^n] markers for a group.
"""
import argparse, json, re, sys
from pathlib import Path

SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
NOTE_START = re.compile(r"^(?:\[(\d{1,3})\]|(\d{1,3})\.?)\s+(?=\S)")
# a digit run glued to a non-space, non-digit char; not part of a number,
# not a page-span/link/footnote label, not "S.12"-style references
ABBRS = ["S", "Abb", "Nr", "Kap", "Bd", "Tab", "Art", "Abs", "Anm", "Fig", "Ch", "Vol", "No",
         "p", "pp", "vol", "no", "ch", "fig", "cf"]
# a digit run glued to a word or punctuation; not a decimal/thousands/time
# ("3,5", "1.200", "15.30"), not a reference after an abbreviation ("S.12", "Abb.2")
CAND = re.compile(r"(?<=[^\s\d(\[#/=:\-–—.,]|[.,:;!?»«“”\"'’)\]*_])(?<!\d[.,])"
                  + "".join(r"(?<!\b%s\.)" % a_ for a_ in ABBRS)
                  + r"(\d{1,3})(?![\d])(?!\s?[.,]\d)")
SKIP_SPANS = re.compile(r"<[^>]+>|\]\([^)]*\)|\[\^[^\]]+\]")


def parse_notes(text, groups):
    """-> {heading: {n: text}}, leftover paragraphs"""
    heads = {g["heading"]: g for g in groups}
    norm = lambda s: re.sub(r"[\W_]+", "", s.replace("*", "")).lower()
    hn = {norm(h): h for h in heads}
    out = {h: {} for h in heads}
    cur, last, left = None, None, []
    for para in re.split(r"\n\s*\n", text):
        p = para.strip()
        if not p:
            continue
        core = re.sub(r"<span[^>]*></span>", "", re.sub(r"^#+\s*", "", p)).strip()
        if norm(core) in hn:
            cur, last = hn[norm(core)], None
            continue
        if cur is None:
            left.append(para); continue
        m = NOTE_START.match(core)
        if m:
            n = int(m.group(1) or m.group(2))
            if n not in out[cur] and (last is None or n > last):
                out[cur][n] = core[m.end():].strip()
                last = n
                continue
        if last is None:
            left.append(para)
        else:
            out[cur][last] += ("\n\n" if p.startswith(("»", "-", "•")) else " ") + core
    return out, left


def candidates(text):
    """[(start, end, value)] in reading order, outside markup."""
    masked = list(text)
    for m in SKIP_SPANS.finditer(text):
        masked[m.start():m.end()] = " " * (m.end() - m.start())
    masked = "".join(masked).translate(SUP)
    masked = re.sub(r"<sup>(\d{1,3})</sup>", lambda m: " " * 5 + m.group(1) + " " * 6, masked)
    res = []
    for line_m in re.finditer(r"[^\n]+", masked):
        line = line_m.group(0)
        if line.lstrip().startswith("#"):
            # headings can carry a marker too, but never their own numbering
            pass
        for m in CAND.finditer(line):
            res.append((line_m.start() + m.start(1), line_m.start() + m.end(1), int(m.group(1))))
    return res


def lcs_align(vals, N):
    """indices into vals matched to 1..N, maximising matches, order-preserving."""
    L = len(vals)
    dp = [[0] * (N + 1) for _ in range(L + 1)]
    for i in range(L - 1, -1, -1):
        for k in range(N - 1, -1, -1):
            best = max(dp[i + 1][k], dp[i][k + 1])
            if vals[i] == k + 1:
                best = max(best, 1 + dp[i + 1][k + 1])
            dp[i][k] = best
    i = k = 0; got = {}
    while i < L and k < N:
        if vals[i] == k + 1 and dp[i][k] == 1 + dp[i + 1][k + 1]:
            got[k + 1] = i; i += 1; k += 1
        elif dp[i + 1][k] >= dp[i][k + 1]:
            i += 1
        else:
            k += 1
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("groups")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    out = Path(a.out); cfg = json.load(open(a.groups, encoding="utf-8"))
    nf = out / cfg["notes_file"]
    notes, left = parse_notes(nf.read_text(encoding="utf-8"), cfg["groups"])
    texts = {}
    report = []
    for g in cfg["groups"]:
        h = g["heading"]; nn = notes[h]
        if not nn:
            report.append(f"{h}: no notes parsed"); continue
        N = max(nn)
        gaps = [k for k in range(1, N + 1) if k not in nn]
        if gaps:
            report.append(f"{h}: note numbers missing in the notes section: {gaps}")
        files = g["files"]
        for f in files:
            texts.setdefault(f, (out / f).read_text(encoding="utf-8"))
            if re.search(r"\[\^\d+\]", texts[f]):
                sys.exit(f"{f} already has [^n] markers - run on unlinked files")
        # candidates over the group's files in reading order
        cands = []
        for fi, f in enumerate(files):
            cands += [(fi, s, e, v) for s, e, v in candidates(texts[f])]
        got = lcs_align([c[3] for c in cands], N)
        place = {}                          # note n -> (file idx, start, end) ; end==start for inferred
        for n, ci in got.items():
            fi, s, e, v = cands[ci]
            place[n] = (fi, s, e)
        for n in range(1, N + 1):
            if n in place or n not in nn:
                continue
            nxt = next((place[k] for k in range(n + 1, N + 1) if k in place), None)
            if nxt:
                fi, s, _ = nxt
                t = texts[files[fi]]
                blk = t.rfind("\n\n", 0, s)            # end of the block before the next marker
                pos = blk if blk > 0 else s
            else:
                fi = len(files) - 1
                pos = len(texts[files[fi]].rstrip())
            place[n] = (fi, pos, pos)
            t = texts[files[fi]]
            report.append(f"{h}: note {n} INFERRED in {files[fi]} after: …{t[max(0, pos - 60):pos]!r}")
        # apply, per file from the back
        per = {}
        for n, (fi, s, e) in place.items():
            per.setdefault(fi, []).append((s, e, n))
        for fi, lst in per.items():
            f = files[fi]; t = texts[f]
            for s, e, n in sorted(lst, reverse=True):
                t = t[:s] + f"[^{n}]" + t[e:]
            defs = "\n\n".join(f"[^{n}]: " + nn[n].replace("\n\n", "\n\n    ")
                               for n in sorted(x[2] for x in lst) if n in nn)
            texts[f] = t.rstrip() + "\n\n" + defs + "\n"
        report.append(f"{h}: {N} notes, {len(got)} markers linked, "
                      f"{N - len(got)} inferred, files {files}")
    print("\n".join(report))
    if a.dry_run:
        return
    for f, t in texts.items():
        (out / f).write_text(t, encoding="utf-8")
    rest = "\n\n".join(left).strip()
    nf.write_text(rest + "\n" if rest else "", encoding="utf-8")
    print(f"notes file {cfg['notes_file']}: {'%d paragraphs left' % len(left) if rest else 'empty - drop it from the chapter list'}")


if __name__ == "__main__":
    main()
