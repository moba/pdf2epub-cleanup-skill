# pdf2epub-cleanup — a Claude Code skill

Turning a PDF into an EPUB is the easy part. Making the result *readable* —
correct chapter files, a real table of contents, footnotes that pop up,
alt text on every figure, and prose that hasn't been mangled by OCR — is where
the work is. This skill is the accumulated procedure for that work: what to
look for in `pdf2epub` output, which artifacts are mechanical (and so scriptable)
and which need a human or a vision model, and how to verify the result against
the source PDF instead of trusting it.

It is written for [Claude Code](https://claude.com/claude-code) and drives
[`pdf2epub`](https://github.com/moba/pdf2epub) (fork of
[overcuriousity/pdf2epub](https://github.com/overcuriousity/pdf2epub)), whose
bundled `mark2epub` does the markdown → EPUB 3 build.

Everything in `SKILL.md` was derived from converting real books (German and
English, born-digital PDFs and library scans) and is stated as fact only where
it was measured. Claims about `mark2epub`'s behaviour are claims about the
fork linked above.

## What it covers

- **Structure** — heading classification, splitting one giant markdown dump
  into per-chapter files (single works *and* multi-author edited volumes),
  `description.json` for `mark2epub`, a nav TOC whose labels come from the
  book's printed Contents page.
- **Metadata** — `dc:language` from the body text (not the PDF's lying
  metadata), a researched `dc:description`, `dc:subject`, `dc:source`.
- **Accessibility** — alt text for every kept image, one `h1` per file with no
  level skips, `[^n]` footnotes for popup semantics, schema.org a11y metadata,
  epubcheck at 0 errors / 0 warnings.
- **Text damage, by failure mode** — lost-space word glues, paragraph splits at
  page breaks, two-column interleave scrambling, dropped hyphens and em dashes
  at line breaks, superscript endnote markers OCR'd into punctuation, symbol-font
  mojibake, drop caps, display-type chapter numbers, highlighter ink, faded
  pages, straight quotes in German text, archive scan boilerplate.
- **Verification** — diffing the PDF's own text layer (or a second OCR engine)
  against the cleaned output, which is what actually finds the text the
  converter dropped.
- **Scans with no usable text layer** — a local two-engine OCR route on macOS
  that replaces marker: Apple Vision (via `mac-ocr`) for line geometry and a
  properly spaced searchable PDF layer, olmOCR-2 (via `mlx-vlm`) for the text,
  every engine disagreement adjudicated on the page image, a folio audit that
  finds missing and duplicate pages before anything else runs, footnotes,
  italics/bold, page-list, printed Contents and a linked index rebuilt from the
  scan.

## Install

```bash
git clone https://github.com/moba/pdf2epub-cleanup-skill.git \
    ~/.claude/skills/pdf2epub-cleanup
```

Claude Code picks the skill up from `~/.claude/skills/<name>/SKILL.md` (or
`.claude/skills/` inside a project). Then point Claude at a work directory
containing `<Book>.md`, `images/` and `description.json`.

## Helper scripts

All are standalone and read-only unless stated otherwise.

| Script | Purpose |
| --- | --- |
| `audit.py <book.md>` | Read-only inventory: headings, glued words, footnotes, images, tables, scramble and metadata checks. Start here. |
| `clean_template.py` | Template for the per-book `clean.py`: generic transforms plus FILL-IN maps. |
| `examples/anthology_clean.py` | Edited-volume variant (anchor split, bare-digit footnotes). |
| `examples/ocr_pagebreak_join.py` | Rejoining paragraphs split at a printed page break. |
| `build.sh [dir] [out.epub]` | Non-interactive `mark2epub` build + `epubcheck` + DAISY Ace. Set `$PDF2EPUB` or `$MARK2EPUB`. |
| `scrub_epub.py` | Removes build-machine and toolchain traces from a finished EPUB. |
| `xocr_diff.py` | Diffs the PDF text layer (or a second OCR pass) against the output. |
| `para_indent.py`, `para_check.py` | Paragraph structure from the printed first-line indent. |
| `italic_slant.py` | Recovers italics on a scan by measuring stroke slant. |
| `highlight_scan.py` | Finds highlighter ink, the one loss both OCR passes share. |
| `deepseek.py`, `deepseek_alt.py`, `deepseek_proof.py` | Bulk alt-text drafting and OCR proofreading via the DeepSeek API (cents per book). |
| `vision_layer.py` | Spaced, invisible line-level OCR layer from Apple Vision JSONL over the original scan pages; drops duplicate pages, prepends a cover. Needs `pikepdf`. |
| `recompress_pdf.py` | Halves a scanned PDF: greyscale JPEG for pages without colour at the same pixel size, colour pages kept, OCR text layer untouched. Needs `pikepdf`. |
| `ligature_check.py`, `spellcheck.swift` | Finds words whose fi/fl/ff/ft/Th ligature a PDF's text layer dropped (`fnden`, `Teater`) and proposes repairs checked against the macOS system speller; reports "no systematic damage" on unaffected books. |
| `examples/olmocr_vision/` | Worked two-engine pipeline from one book: olmOCR text + Vision geometry → chapters, footnotes, italics, page-list, Contents, Index; cross-engine diff; GPU queue. Adapt the paths. |

### Companion skill: `image-ocr/`

`image-ocr/` is a separate small skill that drives the local OCR engines —
olmOCR-2 via `mlx-vlm` (default), Apple Vision via `mac-ocr`, tesseract — on
images, image directories or PDFs, with resumable JSONL output. The scanned-book
route in `SKILL.md` uses it. Install it alongside:

```bash
ln -s ~/.claude/skills/pdf2epub-cleanup/image-ocr ~/.claude/skills/image-ocr
```

It is adapted from the `image-ocr` skill in
[varunr89/claude-marketplace](https://github.com/varunr89/claude-marketplace)
(MIT; see `image-ocr/NOTICE`).

### API keys

The DeepSeek helpers read `DEEPSEEK_API_KEY` from the environment, falling back
to a dotenv file at `$DEEPSEEK_ENV_FILE` (default
`~/.claude/secrets/deepseek.env`). No key is stored in this repository and none
is written to disk by these scripts. Their output is always a reviewable
artifact (`alt_text.json`, `proof_fixes.json`) — never a direct edit of your
book.

## Dependencies

Python 3.10+, plus — only for the scripts that need them — `pypdfium2`
(rendering and text-layer extraction), `Pillow` and `numpy` (image analysis),
`pytesseract`/`tesseract` (re-OCR). `epubcheck` and `@daisy/ace` for
validation. The core (`audit.py`, `clean_template.py`) is standard library only.

The scanned-book route additionally uses macOS-only tools: `mac-ocr` (Apple
Vision), `mlx-vlm` with an olmOCR-2 MLX build (~9 GB; one instance fits in
24 GB RAM), `pikepdf` (for `vision_layer.py`), `qpdf`, poppler's `pdftoppm`.
Both `mac-ocr` and `mlx-vlm` fail inside the Claude Code Bash sandbox (no Vision
services, no Metal device) and must run unsandboxed.

## Caveat

The skill says this in several places and it belongs here too: a green
epubcheck is not evidence of a readable book. The worst artifact documented
here — two-column interleave scrambling — validates cleanly, passes every
heuristic, and is unreadable. Budget a human reading pass.

## License

[0BSD](https://opensource.org/license/0bsd) — see `LICENSE`. Use it, copy it,
change it, ship it; no attribution and no notice retention required.

(The `pdf2epub` fork it drives is MIT, inherited from upstream.)

Exception: the adapted portions of `image-ocr/` remain under the MIT license of
their upstream (Copyright (c) 2026 Varun R) — see `image-ocr/NOTICE`.
