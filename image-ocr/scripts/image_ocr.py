#!/usr/bin/env python3
"""OCR images, image directories, or (scanned) PDFs with the local toolchain.

Backends
  mlxvlm     (default) a vision-language model via mlx-vlm on the Apple GPU.
             Most accurate on book pages; ~10-40 s/page for a 7B model.
  vision     Apple Vision through the `mac-ocr` CLI. Fast (~0.2 s/page),
             line-level bounding boxes in --format jsonl.
  tesseract  tesseract CLI, optional preprocessing. Cross-platform baseline.

Inputs may be image files (.jpg .jpeg .png .tif .tiff .webp .bmp .heic),
directories of them (sorted by name), or PDFs (rendered with pypdfium2 at
--dpi, default 300 -- Vision measurably gains from 300 dpi over a scan's
native ~150-200 ppi).

mlxvlm and vision need the GPU / Vision XPC services: inside the Claude Code
Bash sandbox they fail ("No Metal device available", sysctlbyname errors),
so run this script with the sandbox disabled.

Adapted from varunr89/claude-marketplace plugins/ocr-toolkit (image-ocr),
Copyright (c) 2026 Varun R, MIT License — see ../NOTICE. Changes: mlx-vlm
backend added, PDF input, mac-ocr instead of PyObjC, no hard-coded output
header/defaults, --resume.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IMG_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic"}
DEFAULT_MODEL = "mlx-community/olmOCR-2-7B-1025-8bit"

# olmOCR-2's training prompt (allenai/olmocr "build_no_anchoring_v4_yaml_prompt").
OLMOCR_PROMPT = (
    "Attached is one page of a document that you must process. "
    "Just return the plain text representation of this document as if you were "
    "reading it naturally. Convert equations to LateX and tables to HTML.\n"
    "If there are any figures or charts, label them with the following markdown "
    "syntax ![Alt text describing the contents of the figure](page_startx_starty_width_height.png)\n"
    "Return your output as markdown, with a front matter section on top specifying "
    "values for the primary_language, is_rotation_valid, rotation_correction, "
    "is_table, and is_diagram parameters."
)
GENERIC_PROMPT = (
    "Transcribe all text on this page exactly as printed, in natural reading "
    "order, as Markdown. Keep headings, paragraphs, lists, italics and footnote "
    "markers. Do not summarise, translate, correct or add anything."
)


# --------------------------------------------------------------------------- inputs
def parse_pages(spec: str | None, n: int) -> list[int]:
    if not spec:
        return list(range(n))
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        lo = int(a) if a else 1
        hi = int(b) if b else (lo if not _ else n)
        out.extend(range(lo - 1, min(hi, n)))
    return out


def collect(inputs: list[str], dpi: int, pages: str | None, tmp: Path):
    """Yield (label, page_no_or_None, image_path)."""
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.suffix.lower() in IMG_EXTS and f.is_file():
                    yield f.name, None, f
        elif p.suffix.lower() == ".pdf":
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(str(p))
            for i in parse_pages(pages, len(doc)):
                out = tmp / f"{p.stem}-p{i + 1:04d}.png"
                doc[i].render(scale=dpi / 72).to_pil().convert("L").save(out)
                yield p.name, i + 1, out
            doc.close()
        elif p.suffix.lower() in IMG_EXTS and p.is_file():
            yield p.name, None, p
        else:
            raise SystemExit(f"not an image, directory or PDF: {p}")


# --------------------------------------------------------------------------- backends
def ocr_vision(img: Path, langs: list[str], fast: bool) -> dict:
    if not shutil.which("mac-ocr"):
        raise SystemExit("mac-ocr not found (brew install mac-ocr)")
    cmd = ["mac-ocr", str(img), "--format", "json"]
    for l in langs:
        cmd += ["-l", l]
    if fast:
        cmd.append("--fast")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "mac-ocr failed (sandboxed? run unsandboxed)")
    page = json.loads(r.stdout)[0]
    obs = page.get("observations", [])
    return {"text": "\n".join(o["text"] for o in obs), "observations": obs}


def ocr_tesseract(img: Path, lang: str, psm: int, preprocess: bool, tmp: Path) -> dict:
    src = img
    if preprocess:
        from PIL import Image, ImageOps
        im = ImageOps.autocontrast(Image.open(img).convert("L"))
        src = tmp / (img.stem + "__pre.png")
        im.save(src)
    r = subprocess.run(["tesseract", str(src), "stdout", "-l", lang, "--psm", str(psm)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return {"text": r.stdout.strip()}


class MlxVlm:
    def __init__(self, model: str, prompt: str | None, max_tokens: int, max_side: int | None):
        try:
            from mlx_vlm import load, generate
            from mlx_vlm.prompt_utils import apply_chat_template
        except Exception as e:  # Metal missing -> ImportError from mlx.core
            raise SystemExit(f"mlx-vlm unavailable ({e}); run unsandboxed") from e
        self._generate, self._tpl = generate, apply_chat_template
        self.model, self.processor = load(model)
        self.config = self.model.config
        self.is_olmocr = "olmocr" in model.lower()
        self.prompt = prompt or (OLMOCR_PROMPT if self.is_olmocr else GENERIC_PROMPT)
        self.max_tokens = max_tokens
        self.max_side = max_side or (1288 if self.is_olmocr else 1600)

    def __call__(self, img: Path, tmp: Path) -> dict:
        from PIL import Image
        im = Image.open(img).convert("RGB")
        s = self.max_side / max(im.size)
        if s < 1:
            im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
        small = tmp / (img.stem + "__vlm.png")
        im.save(small)
        prompt = self._tpl(self.processor, self.config, self.prompt, num_images=1)
        out = self._generate(self.model, self.processor, prompt, image=[str(small)],
                             max_tokens=self.max_tokens, temperature=0.0, verbose=False)
        text = getattr(out, "text", out)
        meta = {}
        m = re.match(r"\s*---\n(.*?)\n---\n?", text, re.S)   # olmOCR YAML front matter
        if m:
            for line in m.group(1).splitlines():
                k, _, v = line.partition(":")
                meta[k.strip()] = v.strip()
            text = text[m.end():]
        return {"text": text.strip(), "meta": meta}


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("inputs", nargs="+", help="images, directories, PDFs")
    ap.add_argument("-o", "--output", help="output file (default: stdout)")
    ap.add_argument("-b", "--backend", default="mlxvlm", choices=["mlxvlm", "vision", "tesseract"])
    ap.add_argument("-f", "--format", default="md", choices=["md", "text", "jsonl"])
    ap.add_argument("--pages", help="PDF page ranges, 1-based, e.g. 1-5,9")
    ap.add_argument("--dpi", type=int, default=300, help="PDF render DPI (default 300)")
    ap.add_argument("--model", default=os.environ.get("IMAGE_OCR_MODEL", DEFAULT_MODEL))
    ap.add_argument("--prompt", help="override the mlx-vlm prompt")
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--max-side", type=int, help="mlx-vlm: resize longest side to N px")
    ap.add_argument("-l", "--languages", default="en-US", help="Vision languages, comma-separated")
    ap.add_argument("--fast", action="store_true", help="Vision fast recognition level")
    ap.add_argument("--tesseract-lang", default="eng")
    ap.add_argument("--psm", type=int, default=1)
    ap.add_argument("--preprocess", action="store_true", help="tesseract: grey+autocontrast")
    ap.add_argument("--resume", action="store_true",
                    help="jsonl only: append to -o, skipping items already in it")
    a = ap.parse_args()

    langs = [s.strip() for s in a.languages.split(",") if s.strip()]
    done: set = set()
    if a.resume:
        if not (a.output and a.format == "jsonl"):
            raise SystemExit("--resume needs -o FILE with -f jsonl")
        if Path(a.output).exists():
            for line in open(a.output, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    if not r.get("error"):
                        done.add((r["source"], r["page"]))
            print(f"resume: {len(done)} items already done", file=sys.stderr)
    mode = "a" if a.resume else "w"
    out = open(a.output, mode, encoding="utf-8") if a.output else sys.stdout
    engine = MlxVlm(a.model, a.prompt, a.max_tokens, a.max_side) if a.backend == "mlxvlm" else None

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        items = list(collect(a.inputs, a.dpi, a.pages, tmp))
        for k, (label, page, img) in enumerate(items, 1):
            name = f"{label} p.{page}" if page else label
            if (label, page) in done:
                continue
            print(f"[{k}/{len(items)}] {name}", file=sys.stderr, flush=True)
            try:
                if a.backend == "mlxvlm":
                    r = engine(img, tmp)
                elif a.backend == "vision":
                    r = ocr_vision(img, langs, a.fast)
                else:
                    r = ocr_tesseract(img, a.tesseract_lang, a.psm, a.preprocess, tmp)
            except Exception as e:
                print(f"ERROR {name}: {e}", file=sys.stderr)
                r = {"text": "", "error": str(e)}
            if a.format == "jsonl":
                out.write(json.dumps({"source": label, "page": page, "backend": a.backend, **r},
                                     ensure_ascii=False) + "\n")
            elif a.format == "text":
                out.write(f"=== {name} ===\n{r['text']}\n\n")
            else:
                out.write(f"## {name}\n\n{r['text']}\n\n")
            out.flush()
    if a.output:
        out.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
