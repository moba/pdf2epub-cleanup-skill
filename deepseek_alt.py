#!/usr/bin/env python3
"""Draft EPUB alt text for every image in a pdf2epub workdir, via DeepSeek.

Book-agnostic. Recovers each image's printed caption plus the surrounding body
text and nearest heading from the markdown, sends that together with the image
itself, and asks for one sentence describing what the image SHOWS.

    set -a; . ~/.claude/secrets/deepseek.env; set +a
    python3 <skilldir>/deepseek_alt.py .            --book "a scanned 1999 English-language
                                                     conflict-transformation workbook"
    python3 <skilldir>/deepseek_alt.py . --dry-run  # dump contexts only, no API
    python3 <skilldir>/deepseek_alt.py . --only _page_17_Figure_2.jpeg

Writes  alt_text.json        basename -> alt text  ("DECORATIVE" = drop it)
        alt_text_ctx.json    the extracted context, for debugging a bad alt
        alt_text_raw.jsonl   append-only resume cache (delete to force a redo)

ALWAYS REVIEW THE OUTPUT. Measured on two books: the sentences are right ~95%
of the time, but the model misjudges *kind* -- it happily writes alt text for a
blank scanned page or a publisher logo that should have been dropped instead.
Open every image whose alt you are about to ship.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deepseek  # noqa: E402

IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)]+\.(?:jpe?g|png))\)", re.I)
SPAN_RE = re.compile(r"<span id=\"[^\"]*\"></span>")
MDLINK_RE = re.compile(r"\[([^\]]*)\]\(#[^)]*\)")
URLLINK_RE = re.compile(r"\[([^\]]*)\]\(https?://[^)]*\)")
BLOCK_START = re.compile(r"^(#{1,6}\s|!\[|[-*]\s|\d+[.)]\s|\|)")

# Caption labels in the languages this pipeline sees. Extend per book if needed.
_LABEL = (r"(?:Figure|Fig\.|Table|Box|Plate|Chart|Abbildung|Abb\.|Tabelle|Tab\.)"
          r"\s*\d[\d.]*[A-Za-z,\s&/–-]{0,10}")
CAPTION_STRICT = re.compile(
    r"^(?:#{1,6}\s*)?\*\*" + _LABEL + r"\*\*"
    r"|^#{1,6}\s*" + _LABEL + r"(?:\s|$)"
    r"|^(?:TABLE|FIGURE|BOX|PLATE)\s+\d[\d.]*[A-Z]?\s*[:.]"
)
CAPTION_LABEL_ONLY = re.compile(
    r"^(?:#{1,6}\s*)?(?:\*\*)?" + _LABEL + r"(?:\*\*)?[\s:.–-]*$"
)

PROMPT = """You are writing EPUB accessibility alt text for an image from {book}.

Context from the book (the printed caption, if any, is already displayed next \
to this image, so DO NOT repeat or paraphrase it verbatim):
Section: {heading}
Caption: {caption}
Nearby text: {before} {after}

Write ONE sentence of alt text saying what the image actually SHOWS visually: \
the objects and people, the diagram's layout and labels, the chart type and \
its axes, the punchline of a cartoon. Use the context only to name things \
correctly; describe what a sighted reader sees.

Rules:
- One sentence, at most {words} words, plain {lang}.
- No "image of", "figure showing", "this figure depicts" preamble - start \
directly with the content.
- No trailing commentary, no quotation marks.
- If the image is purely decorative or carries no information (publisher logo, \
ornamental rule or border, blank or near-blank scanned page, scanner noise, \
a page of pure background texture), answer with exactly: DECORATIVE
- If the image is ONLY text (a scanned heading, a chapter-divider word), answer \
with exactly: TEXT: <the text you can read>

Answer with the alt text only."""


def clean(text: str) -> str:
    text = SPAN_RE.sub("", text)
    text = URLLINK_RE.sub(r"\1", text)
    text = MDLINK_RE.sub("", text)
    text = text.replace("\\*", "").replace("$", "")
    return re.sub(r"\s+", " ", text).strip()


def is_caption(line: str) -> bool:
    return bool(CAPTION_STRICT.match(SPAN_RE.sub("", line).strip()))


def build_contexts(md_path: str) -> dict:
    with open(md_path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")

    img_lines: dict = {}
    for i, line in enumerate(lines):
        for m in IMG_RE.finditer(line):
            img_lines.setdefault(os.path.basename(m.group(1)), i)

    caption_set = {i for i, l in enumerate(lines) if is_caption(l)}

    def caption_block(start: int) -> str:
        parts = [clean(lines[start])]
        need_body = bool(CAPTION_LABEL_ONLY.match(SPAN_RE.sub("", lines[start]).strip()))
        j, blanks = start + 1, 0
        while j < len(lines) and len(" ".join(parts)) < 900:
            stripped = SPAN_RE.sub("", lines[j]).strip()
            if not stripped:
                blanks += 1
                if blanks > (2 if need_body else 1):
                    break
                j += 1
                continue
            if j in caption_set or BLOCK_START.match(stripped) or IMG_RE.search(lines[j]):
                break
            if blanks and not need_body and not (
                stripped[0].islower() or stripped[0] in "([‘“"
            ):
                break
            parts.append(clean(lines[j]))
            need_body, blanks = False, 0
            j += 1
        return re.sub(r"^#{1,6}\s*", "", " ".join(p for p in parts if p).strip())

    contexts = {}
    for name, li in img_lines.items():
        cap, cap_line = "", None
        # captions usually follow their figure; fall back to a preceding one
        for j in range(li + 1, min(li + 26, len(lines))):
            if j in caption_set:
                cap_line = j
                break
        if cap_line is None:
            for j in range(li - 1, max(li - 10, -1), -1):
                if j in caption_set:
                    cap_line = j
                    break
        if cap_line is not None:
            cap = caption_block(cap_line)

        before = []
        for j in range(li - 1, max(li - 14, -1), -1):
            s = clean(lines[j])
            if s and not is_caption(lines[j]) and not IMG_RE.search(lines[j]):
                before.insert(0, s)
            if sum(len(x) for x in before) > 320:
                break
        after_start = (cap_line if cap_line is not None else li) + 1
        after = []
        for j in range(after_start, min(after_start + 14, len(lines))):
            s = clean(lines[j])
            if s and not is_caption(lines[j]) and not IMG_RE.search(lines[j]):
                after.append(s)
            if sum(len(x) for x in after) > 320:
                break

        heading = ""
        for j in range(li, max(li - 500, -1), -1):
            if lines[j].lstrip().startswith("#") and not is_caption(lines[j]):
                heading = clean(lines[j].lstrip("# ").strip())
                if heading:
                    break

        contexts[name] = {
            "line": li,
            "caption": cap[:900],
            "heading": heading[:120],
            "before": (" ".join(before))[-320:],
            "after": (" ".join(after))[:320],
        }
    return contexts


def postprocess(text: str) -> str:
    t = text.strip().strip('"').strip()
    t = re.sub(r"^(Alt text:|Alt:)\s*", "", t, flags=re.I)
    if t.upper().rstrip(".") == "DECORATIVE":
        return "DECORATIVE"
    if t.upper().startswith("TEXT:"):
        return "TEXT:" + t[5:].strip().rstrip(".")
    t = re.sub(r"^(An? |The )?(image|figure|photograph|photo|drawing|cartoon|"
               r"diagram|illustration)\s+(of|showing|depicting)\s+", "", t, flags=re.I)
    if t:
        t = t[0].upper() + t[1:]
    if t and not t.endswith((".", "!", "?")):
        t += "."
    return t


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workdir", nargs="?", default=".")
    ap.add_argument("--md", help="book markdown (default: the *.md in workdir)")
    ap.add_argument("--images", default="images")
    ap.add_argument("--book", default="a book converted from a scanned PDF",
                    help="one line describing the book: author, title, year, "
                         "kind of figures. Materially improves the output.")
    ap.add_argument("--lang", default="English", help="language to write alt text in")
    ap.add_argument("--words", type=int, default=25)
    ap.add_argument("--model", default=deepseek.DEFAULT_MODEL)
    ap.add_argument("--max-tokens", type=int, default=1800)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    work = os.path.abspath(args.workdir)
    md = args.md
    if not md:
        cands = [f for f in os.listdir(work)
                 if f.endswith(".md") and not f.startswith(("clean", "0", "1"))]
        if len(cands) != 1:
            sys.exit("pass --md: found %d candidate markdown files %s" % (len(cands), cands))
        md = os.path.join(work, cands[0])
    img_dir = os.path.join(work, args.images)

    contexts = build_contexts(md)
    on_disk = {f for f in os.listdir(img_dir)
               if f.lower().endswith((".jpeg", ".jpg", ".png"))}
    print("markdown refs: %d   files on disk: %d" % (len(contexts), len(on_disk)),
          file=sys.stderr)
    if on_disk - set(contexts):
        print("  files with no md reference: %s" % sorted(on_disk - set(contexts)),
              file=sys.stderr)
    if set(contexts) - on_disk:
        print("  md refs with no file: %s" % sorted(set(contexts) - on_disk),
              file=sys.stderr)
    print("  without a detected caption: %d"
          % sum(1 for c in contexts.values() if not c["caption"]), file=sys.stderr)

    ctx_path = os.path.join(work, "alt_text_ctx.json")
    with open(ctx_path, "w", encoding="utf-8") as fh:
        json.dump(contexts, fh, indent=1, ensure_ascii=False)
    if args.dry_run:
        print("wrote " + ctx_path, file=sys.stderr)
        return

    raw_path = os.path.join(work, "alt_text_raw.jsonl")
    done = {}
    if os.path.exists(raw_path):
        with open(raw_path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("text"):
                    done[rec["name"]] = rec["text"]

    targets = sorted(n for n in contexts if n in on_disk)
    if args.only:
        targets = [n for n in targets if n in set(args.only)]
        for n in targets:
            done.pop(n, None)
    todo = [n for n in targets if n not in done]
    print("to generate: %d (cached %d)" % (len(todo), len(targets) - len(todo)),
          file=sys.stderr)

    usage = deepseek.Usage(args.model)
    raw_fh = open(raw_path, "a", encoding="utf-8")
    lock = __import__("threading").Lock()
    counter = [0]

    def work_one(name: str) -> None:
        ctx = contexts[name]
        with open(os.path.join(img_dir, name), "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode()
        mime = "image/png" if name.lower().endswith(".png") else "image/jpeg"
        prompt = PROMPT.format(
            book=args.book, lang=args.lang, words=args.words,
            heading=ctx["heading"] or "(unknown)",
            caption=ctx["caption"] or "(no caption found)",
            before=ctx["before"], after=ctx["after"],
        )
        text = deepseek.call(
            [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url",
                 "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}},
            ]}],
            model=args.model, max_tokens=args.max_tokens, usage=usage,
        )
        if not text:
            return
        with lock:
            done[name] = text
            raw_fh.write(json.dumps({"name": name, "text": text},
                                    ensure_ascii=False) + "\n")
            raw_fh.flush()
            counter[0] += 1
            if counter[0] % 25 == 0:
                print("  %d/%d" % (counter[0], len(todo)), file=sys.stderr)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(work_one, todo))
    raw_fh.close()

    result = {n: postprocess(done[n]) for n in targets if n in done}
    out_path = os.path.join(work, "alt_text.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1, ensure_ascii=False, sort_keys=True)

    dec = sorted(n for n, v in result.items() if v == "DECORATIVE")
    txt = sorted(n for n, v in result.items() if v.startswith("TEXT:"))
    print("\nwrote %s: %d entries" % (out_path, len(result)), file=sys.stderr)
    print("DECORATIVE (candidates for images/unused/): %d" % len(dec), file=sys.stderr)
    for n in dec:
        print("  " + n, file=sys.stderr)
    print("TEXT-ONLY (recover the words as a heading, then drop the image): %d"
          % len(txt), file=sys.stderr)
    for n in txt:
        print("  %s  %s" % (n, result[n]), file=sys.stderr)
    missing = [n for n in targets if n not in result]
    if missing:
        print("FAILED: %s" % missing, file=sys.stderr)
    print(usage.report(), file=sys.stderr)


if __name__ == "__main__":
    main()
