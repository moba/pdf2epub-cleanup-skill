#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vocabulary-driven page-break joiner for OCR-scanned pdf2epub dumps.

When a dump has NO `<span id="page-N-M">` anchors, every PDF page boundary
became a hard paragraph break: mid-word splits ("eines Auf-" / "Stellungsleiters"),
mid-sentence splits ("Der" / "Mensch wäre…"), splits wrapped in bold vignettes
("…abgetrie-**" / "**benen Kind…"), and splits with a figure block in between.
The continuation is sometimes OCR-capitalized and sometimes re-prefixed as a
spurious "- " list item.

The book itself is the dictionary: a hyphen join is resolved by checking the
merged word (and its inflected variants) against the book's own token
frequencies — "Aufstellungsleiters" merges, "Ich-Anteil" keeps its hyphen,
"Beziehungs- und" keeps the compound ellipsis.

Wire into clean.py (see this book's clean.py for a full working example):

    VOCAB = Counter(w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöüß][\\w-]*", text))
    lines = [l.rstrip() for l in text.split("\\n")]
    lit = next(i for i, l in enumerate(lines) if l == "# **Literatur**")
    lines = join_pagebreaks(lines, lit)

Sentence joins are restricted to BEFORE the bibliography (entries legitimately
end without punctuation). Figure blocks skipped during the scan are re-emitted
between the joined paragraph and what follows. Run audit.py afterwards: it
re-counts remaining splits; chase stragglers with SPECIAL entries.
"""
import re
from collections import Counter

VOCAB = Counter()           # fill from the book text (see docstring)

JOIN_OVERRIDE = {}          # (fragment, continuation-word) -> merged text

JOINWORDS = set("""der die das den dem des ein eine einen einem einer und oder
mit von zum zur im in an auf für als wie bei nach aus zu vor über unter durch
gegen ohne um am beim vom ins sich auch noch nur sehr mehr kein keine keinen
sein seine seinen seinem seiner ihre ihrer ihrem ihren mein meine meinem hohem
jedem jeder allem diesem dieser dieses jenes etwas dann wenn dass weil sondern
beziehungsweise bzw aber denn sowie ist sind war waren wird werden kann können
muss müssen soll sollen hat haben hatte hätten dürfen""".split())


def in_vocab(w):
    w = w.lower()
    if VOCAB[w] > 0:
        return True
    return any(VOCAB[w + suf] > 0 for suf in ("s", "es", "n", "en", "e")) or \
        any(w.endswith(suf) and VOCAB[w[: -len(suf)]] > 0
            for suf in ("s", "es", "n", "en", "e"))


def is_image(l):
    return l.startswith("![")


def is_caption(l):
    return bool(re.match(r"\*\*Abbildung \d+", l))


def is_text(l):
    return l and not l.startswith(("#", "|", "![", "---")) and not is_caption(l)


def merge_hyphen(frag, cw):
    """Decide how 'frag-' joins with continuation word cw."""
    if (frag, cw) in JOIN_OVERRIDE:
        return JOIN_OVERRIDE[(frag, cw)]
    if cw.lower() in ("und", "oder", "bzw"):
        return frag + "- " + cw                      # compound ellipsis
    if in_vocab(frag + cw):
        if cw[0].isupper() and not in_vocab(frag + "-" + cw):
            return frag + cw[0].lower() + cw[1:]     # OCR-capitalized continuation
        return frag + cw
    if in_vocab(frag + "-" + cw):
        return frag + "-" + cw                       # real hyphen compound
    if cw[0].islower():
        return frag + cw                             # unseen compound, accept
    print("NOTE: hyphen join kept as compound: %s-%s" % (frag, cw))
    return frag + "-" + cw


def join_pagebreaks(lines, literatur_idx):
    """Repair paragraphs split at PDF page boundaries."""
    for _ in range(6):
        changed = False
        out, i = [], 0
        while i < len(lines):
            L = lines[i]
            if not is_text(L):
                out.append(L)
                i += 1
                continue
            boldL = L.endswith("**") and not L.endswith("***")
            Lc = L[:-2] if boldL else L          # look inside a bold wrapper
            mh = re.search(r"([A-Za-zÄÖÜäöüß]+)-$", Lc)
            ms = re.search(r"([A-Za-zÄÖÜäöüß]+),?$", Lc)
            if not (mh or ms):
                out.append(L)
                i += 1
                continue
            # scan ahead over blanks / figure blocks to the continuation
            j, figs = i + 1, []
            while j < len(lines) and (lines[j] == "" or is_image(lines[j])
                                      or is_caption(lines[j])):
                if lines[j]:
                    figs.append(lines[j])
                j += 1
            C = lines[j] if j < len(lines) else None
            join = None
            if C and is_text(C):
                listy = C.startswith(("- ", "• "))
                Cb = C[2:] if listy else C
                boldC = Cb.startswith("**")
                if boldL != boldC:
                    boldL = boldC = False        # unbalanced — leave alone
                    Lc, Cb = L, C
                elif boldC:
                    Cb = Cb[2:]
                cw_m = re.match(r"^([»›\"]*)([A-Za-zÄÖÜäöüß][\w]*)", Cb)
                cw = cw_m.group(2) if cw_m else None
                if mh and cw and (boldL == boldC):
                    frag = mh.group(1)
                    if listy and not (in_vocab(frag + cw)
                                      or in_vocab(frag + "-" + cw)):
                        print("WARNING: hyphen line before list item, review:",
                              L[-40:], "||", C[:40])
                    else:
                        if cw_m.group(1):
                            print("NOTE: quote mark dropped at hyphen join:",
                                  L[-30:], "||", C[:30])
                        merged = merge_hyphen(frag, cw)
                        rest = Cb[len(cw_m.group(0)):]
                        join = Lc[: -(len(frag) + 1)] + merged + rest
                elif ms and i < literatur_idx and cw and not listy:
                    if cw[0].islower() or cw_m.group(1):
                        join = Lc + " " + Cb
                    elif ms.group(0).endswith(",") or \
                            ms.group(1).lower() in JOINWORDS:
                        join = Lc + " " + Cb
                    else:
                        pass  # legitimate paragraph boundary
            if join is not None:
                lines[j] = join          # may itself need another pass
                out.extend(figs)         # figure block sits between paragraphs
                out.extend(["" for _ in figs])
                i = j
                changed = True
            else:
                out.append(L)
                i += 1
        lines = out
        if not changed:
            break
    return lines
