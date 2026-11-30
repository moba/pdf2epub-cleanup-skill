---
name: image-ocr
description: Use when text must be read out of images, photos, screenshots or scanned/image-only PDFs on this Mac — OCR a single page, a directory of JPG/PNG/TIFF, or a whole scanned book; choose between the local engines (mlx-vlm VLM, Apple Vision via mac-ocr, tesseract/ocrmypdf); add a searchable text layer to a scanned PDF; or re-check pages another OCR pass garbled.
---

# Image OCR (local toolchain)

All OCR runs locally. Four engines are installed; pick by job, not by habit.

| Engine | How | Strength | Cost |
|---|---|---|---|
| **mlx-vlm** (default) | `scripts/image_ocr.py -b mlxvlm` — model `mlx-community/olmOCR-2-7B-1025-8bit` | **Most accurate on most jobs** (measured on the books this skill was built on): reading order, small type, footnotes, italics/markdown, tables → HTML | ~10–40 s/page, ~9 GB model, Apple GPU |
| **Apple Vision** | `mac-ocr` CLI, or `-b vision` | Fast (≈0.2 s/page), very good plain text, **line bounding boxes** (`--format json/jsonl`) | free, instant |
| **tesseract** | `tesseract`, or `-b tesseract` | Baseline, word boxes/hOCR, many languages | fast, weakest on scans |
| **ocrmypdf** (+ unpaper) | `ocrmypdf in.pdf out.pdf` | Turn-key searchable PDF/A with deskew/clean (tesseract inside) | minutes per book |

## Choosing

- **Accuracy matters, ≤ a few hundred pages** (book pages to be proofread, footnotes,
  quotations, tables): mlx-vlm.
- **Need coordinates** (a searchable PDF layer, page-geometry checks such as
  paragraph indents or italics by slant, cropping): Vision JSON — VLM output has
  no boxes.
- **Whole long book, fast first pass**: Vision on 300 dpi renders; then re-run
  only the doubtful pages (low-confidence, garbled, footnote-heavy) through
  mlx-vlm and diff the two.
- **Searchable PDF/A for archiving, no Mac-specific deps**: ocrmypdf
  (`--clean` uses unpaper; `--deskew`; `-l eng+deu`).

## Usage

```bash
S=~/.claude/skills/image-ocr/scripts/image_ocr.py
# one or more images / a directory / a PDF (pages 1-based)
python3 $S page.jpg                                 # mlx-vlm -> markdown on stdout
python3 $S scans/ -o out.md                         # directory, sorted by name
python3 $S book.pdf --pages 30-34 -f jsonl -o p.jsonl
python3 $S book.pdf -b vision -f jsonl -o v.jsonl   # with line boxes
python3 $S page.png -b tesseract --preprocess
```

Options: `--model` (or `$IMAGE_OCR_MODEL`), `--prompt`, `--max-tokens 4096`,
`--max-side` (olmOCR default 1288 px longest side, as trained), `--dpi 300` for
PDFs, `-l en-US,de-DE` (Vision), `--tesseract-lang eng+deu`, `--psm`.
`-f md|text|jsonl`; jsonl carries Vision `observations` (normalised boxes,
top-left origin) or olmOCR's front-matter `meta` (language, rotation, is_table,
is_diagram).

`mac-ocr` directly: `mac-ocr img.jpg -l en-US`, `--format json|jsonl`,
`mac-ocr book.pdf --format jsonl` (one line per page).

## Sandbox — run unsandboxed

mlx-vlm needs a Metal device and mac-ocr needs the Vision XPC services. Inside
the Claude Code Bash sandbox both fail (`No Metal device available`,
`sysctlbyname for kern.hv_vmm_present failed`, `Foundation._GenericObjCError`).
Run them with the sandbox disabled. tesseract/ocrmypdf work sandboxed.
mlx-vlm lives in the framework Python 3.12 (`python3`); ocrmypdf has its own
venv (`/opt/homebrew/Cellar/ocrmypdf/*/libexec/bin/python`, has pikepdf).

## Pitfalls (measured)

- **Render scans at 300 dpi before Vision.** On a 159-ppi scan, Vision at native
  resolution read `tilize`/`Nat feet`; at 300 dpi `Utilize`/`flat feet`.
- **`mac-ocr searchable-pdf` has no space characters** — each word is its own
  text object, so pdfium/pdftext/marker extract `thetenfingers`. For a layer
  other tools must read, build it from `mac-ocr --format jsonl` line boxes (one
  invisible Helvetica run per line, `Tr 3`, `Tz`-scaled to the box) — see
  `vision_layer.py` in the pdf2epub-cleanup skill (run it with a Python that
  has pikepdf, e.g. ocrmypdf's libexec venv).
- `mac-ocr -o` templates accept only `[name] [ext] [page] [pagecount] [dir]`; a
  literal `[ocr]` in the filename is an error.
- **VLMs can hallucinate or silently skip** on blank, decorative or very dense
  pages, and may "correct" the author. Use temperature 0 (the script does),
  keep the prompt "exactly as printed", and diff against a Vision pass on
  anything you ship.
- Running heads/folios are transcribed by every engine; filter them downstream.

## Provenance

Adapted from the `image-ocr` skill in varunr89/claude-marketplace
(plugins/ocr-toolkit): reviewed 2026-11-30 — benign, but its "MLX" backend is
the small `mlx-ocr` detector (not a VLM), it requires PyObjC, and it carried
author-specific defaults. This version adds mlx-vlm, PDF input, and uses the
installed `mac-ocr` CLI instead of PyObjC.
