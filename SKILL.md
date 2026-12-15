---
name: pdf2epub-cleanup
description: Use when cleaning pdf2epub-generated markdown so it converts cleanly to EPUB with mark2epub, or when turning a scanned PDF with no usable text layer into an EPUB with the local OCR toolchain (Apple Vision via mac-ocr for geometry and a searchable PDF layer, olmOCR-2 via mlx-vlm for the text, cross-engine diff + image adjudication, folio audit for missing/duplicate pages, cover sourcing) — removing page-anchor spans, fixing heading levels and footnotes (incl. bare-digit footnote refs), repairing lost-space word glues and OCR-scan damage (page-break paragraph splits, two-column interleave scrambling of tables and prose, i→1/g→9 heading numbers, ›‹ quotes as >…<, Internet Archive scan boilerplate, decorative image-only "Chapter N" divider pages, blank scanner-noise images), splitting single works or multi-author edited volumes into per-chapter files, updating description.json, filling in the EPUB metadata (dc:language, a researched dc:description blurb, a real clickable table of contents), adding accessibility essentials (image alt text, dc:language, a11y metadata), drafting alt text and proofreading OCR in bulk via the DeepSeek API, and validating with epubcheck. Invoke when the user points at pdf2epub output (a book *.md plus an images/ folder and description.json) and wants it cleaned up, prepared for mark2epub, turned into an EPUB, or made accessible.
---

# pdf2epub → mark2epub cleanup

pdf2epub dumps a PDF into one big markdown file plus `images/` and a
`description.json`. The markdown is full of extraction artifacts and the layout
is wrong for `mark2epub`. This skill turns that into clean, per-chapter markdown
that builds into a valid EPUB.

**Inputs in the work dir:** `<Book>.md`, `images/`, `description.json`, often a
stale `.epub` and a `*_metadata.json`.
**mark2epub lives in the pdf2epub checkout** at `modules/mark2epub.py`
(`build.sh` probes the usual locations; set `$PDF2EPUB` or `$MARK2EPUB` to
point it at yours). Read it if unsure — its behavior drives most decisions
below.

Bundled helpers (in this skill dir):
- `audit.py <book.md>` — read-only; inventories every artifact and lists the
  per-book judgment calls. **Always run this first**, and again at the end until
  only legitimate items remain.
- `clean_template.py` — copy to the work dir as `clean.py`, fill in the four
  per-book sections, run it. It does all the safe mechanical transforms and
  writes the per-chapter files.
- `build.sh <dir> [out.epub]` — drives mark2epub non-interactively, then runs
  epubcheck.
- `deepseek.py` — shared DeepSeek client (key loading, retries, token/cost
  accounting). Not run directly; imported by the two below.
- `deepseek_alt.py <workdir> --book "<one-line description>"` — drafts alt text
  for every image from the image *plus* its recovered caption and context.
- `deepseek_proof.py run|finalize` — OCR/extraction proofreading as a verifiable
  JSON diff list, then a safe applyable `proof_fixes.json`.
- `xocr_diff.py <book.pdf> <workdir> <skip-pages> [min-gap]` — token-diffs the
  PDF's own embedded text layer against the finished chapter files and reports
  only long PDF-side gaps, with running headers/folios filtered out. Finds
  content one OCR engine dropped; see "Cross-OCR diff on a *scanned* book".
- `highlight_scan.py <book.pdf>` — lists the pages a previous reader marked with
  a highlighter, by colour. Those are the pages *both* OCR passes garble and no
  text-based check can see; see "Highlighter ink".
- `para_indent.py <book.pdf>` — measures every page's line indents (writes
  `pagebreaks.json`); `para_check.py <book.pdf>` compares every printed
  first-line indent against the output's paragraph breaks. See "Paragraph
  structure from the printed first-line indent".
- `italic_slant.py <book.pdf> [--scan]` — recovers italics a scan lost, by
  measuring stroke slant. See "Italics on a scan".
- `vision_layer.py SRC.pdf vision.jsonl OUT.pdf [--drop N,M] [--cover img]
  [--title T] [--author A]` — lays a properly *spaced*, invisible, line-level
  text layer from Apple Vision (`mac-ocr --format jsonl`) over the original
  scan pages; optionally drops duplicate pages and prepends a cover. Run with a
  Python that has pikepdf (ocrmypdf's libexec venv). See "Scans without a
  usable text layer".
- `sidebar_boxes.py pages/p-*.jpg` — finds boxed text sidebars (a ruled
  frame around text) on page renders and prints `{pdf_page: [y0, y1]}` for the
  assembler's `SIDEBARS` map. See "Boxed sidebars float across the text".
- `endnotes_link.py OUT_DIR groups.json [--dry-run]` — links a printed
  endnotes section to its in-text markers by sequence alignment and moves each
  note into the chapter file that cites it as a `[^n]` footnote. See "Linking
  endnotes to their markers".
- `superscript_marks.py pages/p-*.jpg --vision vision300.jsonl [--sheet DIR]`
  — finds superscript note markers on the page images by geometry (raised,
  digit-sized glyphs after a word), reads each with tesseract, and records the
  Vision words before it. The image-side check for endnote/footnote markers
  that every OCR engine drops or misreads. See "Finding superscript markers
  on the page image".
- `xocr_words.py olmocr.jsonl vision300.jsonl [--pages A-B]` — word-level
  diff of olmOCR page text against Apple Vision, every disagreement with its
  Vision line box; `adjudicate_crops.py disagreements.json pages/ OUT --split N`
  turns it into captioned contact sheets and N agent parts;
  `adjudicate_brief.md` is the agent brief template. See "Cross-engine
  adjudication".
- `recompress_pdf.py IN.pdf OUT.pdf [--quality 75]` — halves a scanned PDF:
  greyscale JPEG for pages without colour at the same pixel size, colour pages
  kept, OCR text layer untouched. Needs pikepdf. See "Scan input".
- `ligature_check.py book.md [...] --speller ./spellcheck --lang de` — finds
  words whose fi/fl/ff/ft/Th ligature the PDF text layer dropped (`fnden`,
  `häufg`, `Teater`) and proposes one-letter repairs checked against the macOS
  system speller (`spellcheck.swift`, build command in its header). See
  "Dropped ligatures in born-digital PDFs".
- `examples/olmocr_vision/` — the worked two-engine pipeline from one book
  (olmOCR page text + Vision geometry → chapter files with footnotes, italics,
  page-list, printed Contents and linked Index): `assemble.py`, `bookcfg.py`
  (per-book data), `xcheck.py` (cross-engine diff), `build_front.py`,
  `olm_queue.sh` (one-model-at-a-time GPU queue). Paths are that book's; copy
  and adapt.
  See "Bulk AI passes (DeepSeek)" below — and "Parallel subagents" for which
  parts of a book to farm out.

## How mark2epub behaves (the facts that drive every choice)

- **The EPUB table of contents is built from the chapter *file list* in
  `description.json`**, one entry per file, **plus a nested level from each
  file's `##` headings** (ids via the markdown `toc` extension;
  `"toc_depth": 1` in description.json disables the nesting). `#` headings are
  NOT read — to get a real, clickable TOC you **must split the book into one
  markdown file per chapter**. The TOC label and the chapter `<title>` come
  from the chapter's optional `"title"` field; without it they fall back to
  the *filename stem* (`filename.split(".")[0]` — before the **first** `.`).
  **Preferred layout: slug filenames + explicit titles** — name files
  `01-einfuehrung.md` (ASCII, no spaces/dots → zero PKG-010 warnings) and put
  the readable label in `"title": "1 Einführung in das Thema"`.
  A 2-digit ordering prefix keeps disk order == reading order.
- **All `lang`/`xml:lang` attributes (package, chapters, TOC, NCX, title page)
  come from `dc:language`** — get it right or screen readers use the wrong
  voice for the whole book.
- **It emits schema.org accessibility metadata** (EPUB Accessibility 1.1):
  sensible defaults (accessMode textual/visual, tableOfContents,
  readingOrder, structuralNavigation, hazard none), overridable via a
  top-level `"accessibility"` object in description.json. Add
  `"accessibilityFeature": [..., "alternativeText"]` **only after** every
  content image really has alt text, and write an `"accessibilitySummary"` in
  the book's language.
- **The nav doc has a landmarks nav** (cover / toc / start-of-content) and sits
  in the spine after the title page, so readers get an in-book contents page —
  one more reason to drop the printed TOC table. Mark the first real content
  chapter with `"bodymatter": true` (else landmark "Start of Content" points
  at the first file, usually the Titelei).
- **`[^n]` footnotes get popup semantics automatically** (`epub:type="noteref"`
  / `role="doc-noteref"` on refs, `epub:type="footnote"` on defs) — one more
  reason to restore bare-digit refs to `[^n]` form.
- **Chapters containing MathML get `properties="mathml"` in the manifest
  automatically** — no more OPF-014. Stray `$…$` still *renders* as bogus math,
  so still neutralise stray `$` in the text.
- **The build prints a note for every image without alt text** — treat those
  notes as action items, not noise.
- Markdown extensions enabled: `footnotes`, `tables`, `fenced_code`,
  `codehilite`. So: footnotes use `[^n]` / `[^n]:`; pipe tables render; there is
  **no** `attr_list` / `md_in_html`. Raw inline HTML passes through **verbatim**,
  so it must be valid XHTML: a bare `<br>` from a table cell is an epubcheck
  **RSC-016 FATAL** (`<br>` must be closed) — normalise to `<br/>` (the template
  now does this). A FATAL parse error also **cascades**: ids after the break
  point don't register, so footnote refs in that file then throw RSC-012.
- `$…$` / `$$…$$` are converted to MathML — watch for **stray `$`**. Even a
  `$…$` pair inside a URL (`…/$cms$/…`, where markdown unescaped `\$`) becomes
  MathML — no longer an epubcheck error (mathml property is auto-declared) but
  still garbled text. Neutralise it (URL-encode `$`→`%24`, or remove).
- It **auto-generates the title page** (`titlepage.xhtml`), first in the spine:
  the cover image full-page (with an auto `alt="Cover: <title>"`) when
  `cover_image` is set, else title + author as text. So the markdown title
  page is redundant; keep the imprint/colophon as its own first chapter
  ("Titelei").
- `cover_image` in `description.json` (a filename in `images/`) becomes the
  cover. It is bundled even if **no** chapter references it — so the cover can
  live only in `cover_image`.
- The manifest lists **every** top-level image in `images/`, and the zip writes
  referenced images (optimised) plus all remaining top-level images as-is. So
  junk (logos, barcodes) is still bundled unless you **move it into
  `images/unused/`** (subfolders are ignored) **and delete its `![](…)` refs
  from the markdown** — a dangling ref to a moved image is a missing-resource
  error. Image refs resolve by **basename**, so `![](_page_5.jpeg)` (no
  `images/` prefix) is fine.
- Current mark2epub sets image media-types by extension (`.jpeg`→`image/jpeg`)
  and emits a chapter `<title>`, so the old `.jpeg`/RSC-017 bugs below no longer
  fire on this copy. Confirm by reading the tool if epubcheck says otherwise.
- **Non-interactive mode:** `--yes`/`-y` takes description.json as-is (no
  prompts) — `build.sh` uses it. Without the flag it prompts for 7 metadata
  fields plus a y/n review per chapter.
- **Page-list navigation:** a chapter containing
  `<span epub:type="pagebreak" role="doc-pagebreak" id="pageN" aria-label="N"></span>`
  spans gets a `page-list` nav, the `pageBreakMarkers` feature, and
  `pageBreakSource` from `dc:source` automatically. So for born-digital dumps
  you may **convert** the `page-N-0` anchors to pagebreak spans instead of
  deleting them (aria-label = *printed* page number — usually PDF page + a
  constant offset; verify against the printed TOC). Ask the user; deleting
  remains the default.
- **Alt-text drafting:** `python3 -m modules.alt_text <workdir> [--dry-run]`
  (in the pdf2epub repo) drafts alt text for empty-alt images via Claude,
  written into the markdown for review. Needs `ANTHROPIC_API_KEY`.
- **pdf2epub now seeds description.json** at conversion time (title/author
  from PDF metadata, `dc:language` from `--langs`) — for freshly converted
  books, edit the seeded file rather than writing one from scratch.
- **Every `dc:*` key in `"metadata"` is written to the OPF verbatim**, as an
  element with the value as a text node. So `dc:description`, `dc:subject`,
  `dc:contributor`, `dc:source` all work without a code change — but: the value
  **must be a plain string** (a list crashes `createTextNode`), **empty strings
  are skipped** (`if len(v)`), and markup is XML-escaped, so a blurb is one
  paragraph of plain text, no `<p>`. Only one `dc:subject` element is possible
  per key (dicts have unique keys) — put several terms in one
  semicolon-separated string. Non-`dc:` keys are emitted as elements too, which
  would be invalid OPF — keep `metadata` to `dc:*` only.
- **`--yes` preserves extra metadata keys** (`setdefault` loop) but the
  **interactive** run re-prompts only the 7 known fields; anything else is
  carried over. Still: write description.json in full *before* the first build.

## Procedure

0. **Starting from a scanned PDF, not a dump?** If `pdffonts` shows no text
   layer (or a damaged one), don't run pdf2epub/marker first: follow "Scans
   without a usable text layer — the local OCR toolchain" (300 dpi renders →
   Vision → folio audit → searchable PDF → olmOCR → assembly), then continue
   here from step 2 on the assembled chapter files.

1. **Inventory.** `python3 <skilldir>/audit.py "<Book>.md"`. Read the report:
   heading list, glued-word candidates, footnotes, images, tables, merged
   bibliography entries, math/blockquote risks. Run it again on the **output**
   files at the end (step 8) — a few checks, notably two-column interleave
   scrambling, only mean something once the text has been through `clean.py`.

1b. **Fan out the independent passes.** Alt text, proofreading, and
   table/scramble repair all read the *untouched source* and write separate
   artifact files, so they are independent of the `clean.py` work and of each
   other. Dispatch them as parallel subagents now (see "Parallel subagents")
   and build `clean.py` while they run. On a small book (< 30 images, no
   tables) just run the two DeepSeek scripts inline. **Metadata research**
   (publisher blurb for `dc:description`, subject headings, ISBN/year) is
   independent too — a web-search pass that needs nothing from the cleanup.

2. **Confirm scope with the user** (these genuinely change the deliverable):
   - **Split into per-chapter files vs. one file?** (Per-chapter is the only way
     to get a real TOC — strongly recommended.)
   - **Text-repair depth:** structural only, or also fix the lost-space word
     glues throughout? (The latter edits the prose.)
   - **Trim non-content:** drop the page-numbered printed TOC table and any
     publisher ads, or keep them? **Default** (still ask each time): **drop the
     printed TOC table** (the EPUB nav replaces it), **keep** the publisher ad at
     the end. **Always drop** library/archive scan boilerplate regardless of this
     choice — it was never part of the book (see below).
   - **Page-list:** convert the `page-N-0` anchors to pagebreak spans (readers
     can then jump to printed page numbers — nice for citable literature), or
     delete all anchors? **Default: delete** (converting needs the print-page
     offset verified against the book).
   - **Metadata:** confirm `dc:language`, and whether to research a
     `dc:description` online (default: yes — publisher/library sources, else
     the book's own blurb/preface). Show the draft before the build.
   Also check the audit's anthology signals (anchor count vs. `Literatur`/
   `References` count): if it's an **edited volume**, use the anchor-split mode
   (see section below) — the deliverable is one file *per contributed
   chapter*, not per `#` heading.
   **False positive warning:** the audit flags "edited volume" whenever anchor count
   is high, but single-author books can have many mid-chapter `page-N-0` anchors
   (one per PDF page). Always verify against the book's own printed TOC — if the
   anchor count far exceeds the chapter count, it's a single work with dense page
   markers, not an anthology. **Same false-positive risk for the English
   `References`/`Bibliography` count on a scanned book with no anchors at all**
   (scans never have anchors) — a single author's collected papers, each with
   its own reference list and a different contributor writing each chapter's
   short introduction, still classifies as a single work (see "Decorative
   chapter-divider pages" below), not an edited volume.

3. **Prepare `clean.py`** (copy `clean_template.py` into the work dir) and fill
   its four FILL-IN sections from the audit report:
   - `GLUED` — the curated lost-space corrections (see categories below).
   - `H1` / `H2` / `H3` / `FALSE` — classify every heading the audit listed.
   - `SPECIAL` — page-break / merged bibliography reassembly.
   - `TITELEI` and the back-matter (bio/blurb) assembly.
   The template already handles, generically and safely: page-anchor span removal
   (rejoining split words), `<sup>` → `[^n]` footnote conversion, `<br>`→`<br/>`
   normalisation, the URL-masked punctuation-glue regexes, whitespace collapse,
   the body→file split (slug filenames, chapter titles into
   `description.json["chapters"]`), and tight bibliography lists. **If the in-text footnote
   refs are bare digits** (common — see "Footnote references are bare digits"), or
   it's an **edited volume**, start from `examples/anthology_clean.py` instead.

4. **Run it:** `python3 clean.py`. It must print **no** "unclassified heading"
   or "special-case not found" warnings — fix the maps until clean.
   Then check the audit's heading list per output file: **no heading-level
   skips** (`#` followed by `####`) — compress so each file's levels descend
   without gaps (h1 → h2 → h3); screen-reader users navigate by the outline.

5. **Update `description.json`:** mark2epub requires a specific structure —
   chapters must be **objects**, not strings. Use this format and write it
   before the first `build.sh` run (mark2epub overwrites description.json
   on each run with the prompted values, so pre-populate it correctly):
   ```json
   {
     "metadata": {
       "dc:title": "…", "dc:creator": "…", "dc:identifier": "isbn-…",
       "dc:language": "de", "dc:rights": "…", "dc:publisher": "…",
       "dc:date": "YYYY", "dc:source": "urn:isbn:<print-ISBN>",
       "dc:description": "<4–6 sentences, book's language, plain text>",
       "dc:subject": "Entwicklungspsychologie; Psychotherapie"
     },
     "default_css": ["style.css"],
     "cover_image": "cover.jpeg",
     "accessibility": {
       "accessibilitySummary": "<one sentence, in the book's language>"
     },
     "chapters": [
       {"markdown": "titelei.md", "css": "style.css", "title": "Titelei"},
       {"markdown": "01-kapitel.md", "css": "style.css",
        "title": "1 Kapitelname", "bodymatter": true}
     ]
   }
   ```
   A chapter list of plain strings causes `TypeError: string indices must be
   integers` at runtime. `cover_image` must be a basename in `images/`.
   Use ASCII slug filenames; put the readable label in `"title"`; set
   `"bodymatter": true` on the first real content chapter (Einleitung /
   chapter 1). `dc:source` records the print edition this EPUB was made from.
   `dc:description` / `dc:subject` / `dc:language` are not optional
   nice-to-haves — see "Metadata: language, description, table of contents"
   below for how to derive each one.
   Once every kept content image has alt text, extend `"accessibility"` with
   `"accessibilityFeature": ["tableOfContents", "readingOrder",
   "structuralNavigation", "alternativeText"]`.

6. **Images:** keep only the cover + genuine in-text images at the top of
   `images/`; move the rest to `images/unused/` **and delete their `![](…)` refs**
   from the markdown. On a scanned book, start from audit.py's "image content
   triage" section (see below) to bulk-identify blank/noise pages before
   eyeballing anything. **Write alt text for every kept content image**, in the
   book's language, from the figure caption or by looking at the image:
   `![Schema der drei Bindungsebenen nach Becker](abb1.jpeg)`. Keep it one
   short sentence describing what the figure *shows*; don't repeat an adjacent
   caption verbatim — if a caption already says it all, a brief
   `![Abbildung: <topic>](…)` is enough. The audit and the build both flag
   missing alt text. To draft alt texts automatically (then review):
   ```bash
   set -a; . ~/.claude/secrets/deepseek.env; set +a
   python3 <skilldir>/deepseek_alt.py "$PWD" --lang German \
       --book "Autor, Titel (Verlag Jahr), a scanned … with … figures"
   ```
   (cents per book; see "Bulk AI passes"). `python3 -m modules.alt_text "$PWD"`
   in the pdf2epub repo does the same via Claude — same subscription, so only
   use it when DeepSeek is unavailable.

   **Cover image — always render from the PDF, don't trust the extracted image.**
   pdf2epub only extracts embedded image objects from the cover page; the full
   cover (background gradient, title text, publisher logo) is composited in the
   PDF and never extracted as a single image. The extracted `_page_0_Picture_N`
   file is typically just the artwork cutout, not the complete cover. Always
   render page 0 of the (decrypted) PDF directly:
   ```python
   import pypdfium2 as pdfium
   doc = pdfium.PdfDocument("path/to/decrypted.pdf")
   bitmap = doc[0].render(scale=2.5)   # ~150 DPI
   bitmap.to_pil().save("images/cover.jpeg", "JPEG", quality=90)
   ```
   Then set `"cover_image": "cover.jpeg"` in `description.json`.
   **Look at the rendered page before trusting it** — scanned books often have
   no cover page at all (page 0 may be the back-cover blurb). If there is no
   real cover, render the typographic title page (usually PDF page 1) instead.

7. **Back up & tidy:** move the original `<Book>.md`, stale `.epub`, and
   `*_metadata.json` into a `pdf2epub-source/` folder (don't delete — reversible).

8. **Build & validate:** `bash <skilldir>/build.sh "$PWD"`, then read the
   epubcheck output. Re-run `audit.py` on the generated files until only
   legitimate tokens remain. Then **diff the PDF text layer against the output**
   (see "Verify against the PDF text layer" below) — that is what catches the
   text pdf2epub dropped, which no audit heuristic can see.

## Accessibility checklist (verify before calling the EPUB done)

Print-derived EPUBs must not lose the accessibility the reflow makes possible:

- [ ] `dc:language` matches the book — it drives every `lang` attribute.
- [ ] Every kept content image has alt text in the book's language.
- [ ] Each chapter file: exactly one `h1` at the top, no heading-level skips.
- [ ] Footnote refs are `[^n]` (gives popup + screen-reader semantics), every
      `[^n]:` def has a matching ref and vice versa.
- [ ] Chapter files are ASCII slugs; readable labels live in `"title"`.
- [ ] `"bodymatter": true` on the first content chapter.
- [ ] `accessibilitySummary` written; `alternativeText` feature claimed only
      if actually true.
- [ ] `dc:source` = print ISBN.
- [ ] `dc:description` present, in the book's language, factual, sourced (not
      invented); `dc:subject` set.
- [ ] The nav TOC lists every chapter with a readable label, in reading order,
      and nothing else (no `page-N-0` junk, no "Untitled").
- [ ] epubcheck: **0 errors, 0 warnings**.

## Metadata: language, description, table of contents

The three fields that decide how the book looks in a library (Calibre, Apple
Books, KOReader all show title/author/description and navigate by the TOC).
pdf2epub's seeds are placeholders: `dc:language` defaults to `"en"` whenever
`--langs` wasn't passed, `dc:publisher` to `"PDF2EPUB"`, and there is no
description at all. Fill all three in **every** book.

### `dc:language`

- One BCP 47 tag, and it must match the *body text*, not the PDF's metadata
  (PDF producers write `en-US` into German books routinely). Decide from the
  text: `de`, `en`, `fr`, …
- Prefer the bare subtag (`de`, `en`) over `de-DE`/`en-US` unless the book is
  specifically regional (orthography/spelling matters, e.g. `de-CH` for a Swiss
  edition without `ß`). Never `de_DE` (underscore) or `deu`.
- **Translations:** `dc:language` = the language of *this* text. Record the
  original with `dc:source` (ISBN of the print edition used) and name the
  translator in `dc:contributor`.
- **Mixed-language books** (German text, English contributions; Sanskrit or
  Chinese terms throughout): mark2epub applies one language to the whole
  package. Set the majority language. If whole chapters are in another
  language, say so in the handover note — per-chapter `xml:lang` would need a
  mark2epub change, and inline foreign terms are below the threshold worth
  fixing.

### `dc:description`

Target: **4–6 sentences / 400–900 characters**, plain text, one paragraph, in
the **book's own language**, third person, present tense. What the book is
about, for whom, and what makes this edition what it is — no marketing
superlatives, no "In diesem faszinierenden Buch …".

Sources, in order of preference:

1. **The book itself** — the back-cover blurb, flap text, or publisher's
   series page is usually *already in the dump* (often the last pages, or the
   Titelei). Grep the markdown for the blurb before searching the web. The
   author's own preface/introduction ("Dieses Buch will …", "This book
   argues …") is the next-best source and is always factually safe.
2. **The publisher's catalogue page** — web search `"<title>" <author>
   <publisher>`; also the national library records (DNB for German titles,
   LoC/WorldCat for English), Google Books, and the ISBN-based retailer pages.
   These agree with each other; where they don't, the publisher wins.
3. **A combination** — publisher blurb for the subject matter, the book's
   own TOC/preface for scope and structure. For out-of-print or obscure
   titles that is often all there is.

Rules:

- **Condense and paraphrase; do not paste the blurb verbatim.** It's
  copyrighted marketing copy, and it's written to sell, not to describe. Reuse
  the facts (topic, approach, audience, author's role), rewrite the sentences.
- **Never invent.** No claims about content you haven't seen in the book or in
  a source. If search turns up nothing, write the description from the book's
  own preface and TOC alone — that is always possible and always accurate.
- Name the author's standing only if a source states it ("Professor für
  Psychosomatik in …"), and keep it to one clause.
- Say what the book *is* structurally when it's unusual: an edited volume
  (name the number of contributions), a workbook, a lecture series, an
  interview book, a collected-papers volume, a translation.
- **Do not** mention the EPUB conversion, OCR, scan quality, or this pipeline
  in `dc:description` — that belongs in the handover note to the user. Nothing
  about the toolchain goes into book metadata (see "Scrub the EPUB of
  build-machine and toolchain traces").
- Add `dc:subject` while you're there: 2–5 topical terms, one
  semicolon-separated string, in the book's language. Take them from the
  publisher's/library record's subject headings if you have them.
- If the user is present, show the drafted description and let them correct it
  before the build — it is the one metadata field with no objective source.

### Table of contents

The TOC is already determined by the split (see "How mark2epub behaves"): one
chapter file per entry, `##` headings nested beneath. What this section adds is
**what the labels must say**:

- **Take the labels from the book's printed Contents page**, not from the
  heading text as OCR'd and not from the filename. The printed Contents is the
  author's own naming and catches headings the dump lost or garbled; compare
  the two lists and reconcile every difference before building. (On scans the
  printed Contents is also the cheapest check on whether a chapter is missing
  entirely.)
- Keep the printed numbering in the label (`"title": "3 Die Entwicklung der
  Sprache"`) when the book numbers its chapters; readers navigate by number.
  Drop the printed page numbers — they're meaningless in reflowed text (keep
  them only if you converted the page anchors to pagebreak spans, and then
  only via the page-list nav, never in the label).
- Front and back matter get entries too, labelled as the book labels them
  (Titelei, Vorwort, Einleitung, Anhang, Anmerkungen, Literatur, Register,
  Über den Autor). An unlabelled file falls back to its filename stem, which
  is how "01-kapitel" ends up in a reader's TOC.
- **Nesting (`##` → second level) only where the book itself has subsections.**
  A flat chapter with rhetorical sub-headings reads better as `toc_depth: 1`
  than as a TOC with 40 near-duplicate entries. Edited volumes are the
  opposite case: chapter = contribution, and the `##` level should carry the
  *contributor name* if the title alone doesn't identify it.
- **Where a TOC is *not* appropriate:** a book with no chapter structure at all
  (a single continuous essay, a poem cycle, a photo book). Then one file is
  fine and the nav lists one entry — don't invent divisions the book doesn't
  have. Cutting a continuous text into arbitrary "chapters" to populate the
  TOC is worse than a short TOC.
- The printed Contents *table* in the body is still dropped by default (the nav
  replaces it) — but only after you've mined it for the labels above.
- Verify the result in the built EPUB, not in description.json: unzip and read
  `nav.xhtml` / the NCX, checking order, labels and that every entry resolves.

## Lost-space word glues — categories the audit surfaces

pdf2epub drops spaces. Build the `GLUED` map (full token → corrected) from:
- **lower→Upper** inside a token: `JanBecker`→`Jan Becker`,
  `KleinenGruppe`→`Kleinen Gruppe`. Multi-glue tokens get the full fix:
  `meinerAbwesenheitfür`→`meiner Abwesenheit für`.
- **all-lowercase** glues (no case signal): `denfolgenden`→`den folgenden`,
  `einetörichte`→`eine törichte`, `Fötusentstehen`→`Fötus entstehen`.
- **after punctuation** — `.`/`,`/`;` between words: handled automatically by the
  template's safe regexes (`[a-z]{3,}\.[A-Z]` etc.).
- **after `)` or a year:** `(2015)in`→`(2015) in`. **But** leave deliberate
  hyphenated insertions: `(re-)konstituieren`, `(zweck-)rationalen`,
  `Kinder-(wunsch-)Ratgeber`. (Often *all* the audit's `)x` hits are these — check
  before "fixing".)
- **compound ellipsis** — the `- ` of a German coordinated compound is dropped:
  `Beziehungsund`→`Beziehungs- und`, `Geburtsoder`→`Geburts- oder`,
  `Kinderund`→`Kinder- und`. Safe regex for the Fugen-s case:
  `([A-Za-zäöüÄÖÜ]{4,}s)(und|oder) `→`\1- \2 ` ({4,}s skips `gesund`, the
  trailing space pins the conjunction so `Gesundheit`/`Muttermund`/`aufgrund`
  are safe). First elements **not** ending in `s` (`Kinder-`, `Affekt-`,
  `Tiefen-`) need explicit `GLUED` entries. **The audit's all-lowercase list
  will NOT surface these** (e.g. `Bindungsund`) — scan the source text for
  `\w+sund\b` and `\w+soder\b` to find them all. Common in German psychology
  texts: `Bindungsund`, `Beziehungsund`, `Erlebnisund`, `Gefühlsund`,
  `Minderwertigkeitsund`, `Empfindungsund`; add each to GLUED explicitly.
- **URLs are fragile.** The `.`/`,` space-insertion regexes split links
  (`www.Example-Name.de`→`www. Example…`, `…,did=`→`…, did=`). The template now
  masks `http(s)`/`www` tokens around those passes; for links with internal
  spaces from extraction, add a `POST` restore.
- **English hyphenated compounds losing the hyphen at a line/page break** —
  unlike the German Fugen-s case above, an English compound split across a
  break sometimes loses the hyphen entirely instead of just the space:
  `Self-` + `esteem` → `Selfesteem`/`selfesteem` (9 instances scattered through
  one book, against ~35 correctly-hyphenated `self-esteem` elsewhere — a quick
  first grep sampled only one hit; **grep -c the unhyphenated form and trust
  the count, not a spot-check**, before deciding it's a one-off). Because the
  compound is spelled correctly everywhere else, **grep the compound family**
  (`self-\w+`, `well-\w+`, `co-\w+`, …) to find every all-lowercase,
  unhyphenated outlier rather than trying to catch it structurally — the
  audit's long-all-lowercase list won't flag it if it falls outside the 12–20
  length window. Decade/era references glue the same way: `mid-1960s`→`mid1960s`;
  grep `\bmid[0-9]{4}s\b` / `\b(early|late)[0-9]{4}s\b`.
- **A book's own recurring proper noun (author/subject name) is usually OCR'd
  correctly hundreds of times and wrong in a handful of spots.** Grep the full
  name for a dropped-letter variant — `grep -n "Mari Lindqvis\b"` (missing final "t")
  found one bad instance of "Mari Lindqvist" that grepping the correct
  spelling itself would never surface, since it's already right everywhere
  else. Cheap, high-value check on any biography or single-subject book.

**Do NOT split** (legitimate): gender Binnen-I (`BegleiterInnen`), company
suffixes (`GmbH`), real names (`MacAllen`), product names (`ProdukTEC`), genuine
long German compounds (`Reproduktionsmedizin`, `Schwangerschaftswoche`), and
DOI/URL fragments (`deu032`, `humrep`, `co.uk`).

**Heading mis-detection:** pdf2epub assigns heading levels by font size, so
sentence lead-ins to quotes (usually ending `:` — "Er schrieb weiter:", "Sie
antwortet:") are tagged as headings. Demote these to plain paragraphs (the
`FALSE` set). Real section titles often arrive as `####` or the wrong level —
re-level them against the book's own printed table of contents.

## Edited volumes (Sammelbände) — anchor-split mode

A multi-author anthology breaks the template's "classify every heading" model:
there are ~150 headings by ~16 authors, each chapter has its **own** `Literatur`,
and font-size heading levels are inconsistent between authors. Signs (the audit
reports them): many `# <span id="page-N-0">…` chapter anchors, and **multiple**
`Literatur` headings. Switch strategy:

- **Split at the page anchors, not by heading strings.** pdf2epub puts a
  `<span id="page-N-0">` on each contributed chapter's opening `#`. When the
  anchor count == the printed-TOC chapter count, those anchors are your chapter
  boundaries (capture the title from the same line). Front matter before the
  first anchor → build `Titelei.md` by hand and drop the printed TOC.
- **Keep each chapter's `Literatur` inside its file** (as `##`) — do *not* make
  it a separate file. Footnotes also restart at 1 per chapter, so handle and
  (do **not**) renumber per file.
- **Drop running-header artifacts.** Author names and the repeated chapter title
  get OCR'd into the **middle of bibliographies** (`#### Peter Lang` between two
  reference entries). These are noise — drop them. The real bios live in a
  dedicated back section ("Die Autorinnen und Autoren"); the chapter-start
  byline is the italic `*Name*`.
- **Bylines & subtitles arrive as headings.** `#### *Anna Weber*` → plain
  italic paragraph; the chapter subtitle (`#### Theoretische Grundlagen…`) →
  bold paragraph. Maintain small per-book `BYLINE` / `SUBTITLE` sets.
- **Re-level by numbering, not by hand.** `x.y.z`→`####`, `x.y`→`###`,
  `x`→`##`; `Literatur`/`Glossar`→`##`; parallel unnumbered groups
  (`Beispiel N`, `Fallvignette`, `N. Stunde`, `Exkurs`)→`###`; demote any stray
  mid-chapter `#`→`##`; strip `**`/`*` emphasis from all headings. This fixes the
  cross-author inconsistency in one pass.
- A worked reference implementation is in `examples/anthology_clean.py`.

## Footnote references are bare digits

pdf2epub keeps the bold **definition** marker (`**<sup>N</sup>**`, which the audit
lists) but usually **strips the `<sup>` from the in-text reference**, leaving a
bare digit glued to the preceding token: `Arbeit.1`, `Prozess«.2`, `Sicherheit3`,
`33,3%.1`, `ABC2`, `XYZ1`, even a chapter title (`…Themen1`). The template's plain
`<sup>`→`[^n]` pass therefore leaves the def **orphaned**, and python-markdown
silently **drops an unreferenced def** (lost content). Restore the refs:

- **Per chapter, restricted to the def numbers that exist there.** A chapter with
  no defs must get **no** conversion, or incidental digits become bogus refs
  (publisher "Verlag4 GmbH", "»7-Schritte«"). Feed the chapter title through too
  (some carry the ref).
- **Two tiers.** Tier 1, conservative: a single digit glued after a *lowercase*
  letter / `)` / closing quote `«`, with `(?![\d.\w])` so years/multi-digit are
  safe and `Abb.`/`Tab.` are guarded. Tier 2, only for a def still missing a ref:
  the first digit after **any** non-space/non-digit char (`%.1`, `;5`, uppercase
  acronym `ABC2`/`XYZ1`) — but exclude a preceding `.` that follows a digit so
  section numbers (`2.1`, `4.4.1`) aren't eaten, and exclude `[^n]`/`n]` so an
  already-converted def isn't matched.
- **Do not renumber** — per-chapter notes are already `1..k`; renumbering
  corrupts the mapping the moment one ref is missing.
- Single-digit-only is safe when max notes ≤ 9; raise the cap if a chapter has
  ≥10. **Verify**: every `[^n]:` has a matching `[^n]`, and vice-versa, per file.

(See `convert_footnotes` in `examples/anthology_clean.py`.)

## Scans without a usable text layer — the local OCR toolchain (preferred)

When the PDF is page images with **no** text layer (`pdffonts` lists nothing), or
the layer is unusable, recognise the book yourself *before* any pdf2epub/marker
run. Measured on three books (393, 691, 158 pages) in one session, this route
beat "tesseract layer + marker layout" on every axis that matters, and it
replaces marker entirely: marker over a Vision layer was 4.5–6 s/page and still
left page-break splits, mangled footnotes and no italics.

**Engines on this Mac** (see also the `image-ocr` skill, which drives all of them):

| Engine | Use it for | Cost | Weakness |
|---|---|---|---|
| **olmOCR-2** via mlx-vlm (`mlx-community/olmOCR-2-7B-1025-8bit`) | the **text**: paragraphs joined, line-break hyphens resolved, drop caps restored, running heads dropped, footnotes separated, curly quotes | 40–75 s/page, ~9 GB | no coordinates, no italics; substitutes plausible words (below) |
| **Apple Vision** via `mac-ocr` | **geometry** (line boxes): searchable layer, indents, footnote zones, figure masking, style detection, folio audit; second opinion on every word | ~0.2 s/page | German low quotes „, umlauts, drop caps, decorative/script display faces |
| tesseract / ocrmypdf (+unpaper) | fallback layer, PDF/A, deskew | fast | weakest on scans |

**Sandbox.** mlx-vlm needs a Metal device and mac-ocr needs the Vision XPC
services; inside the Claude Code Bash sandbox both fail (`No Metal device
available`; `sysctlbyname for kern.hv_vmm_present failed` /
`Foundation._GenericObjCError`). Run them with the sandbox disabled. **One
olmOCR instance at a time on 24 GB RAM** — queue books sequentially
(`examples/olmocr_vision/olm_queue.sh`), resumable per page
(`image_ocr.py … -f jsonl -o olmocr.jsonl --resume`). Wrap long runs in
`caffeinate -i`.

### Pipeline

1. **Render** every page at **300 dpi** greyscale (`pdftoppm -r 300 -gray -jpeg`).
   Vision at the scan's native ~160 ppi misread `Utilize`→`tilize`,
   `flat feet`→`Nat feet` on one page; at 300 dpi both were right.
2. **Vision** over the renders: `mac-ocr pages/p-*.jpg -l en-US --format jsonl
   > vision300.jsonl` (≈80 s for 395 pages). Line boxes are normalised,
   top-left origin, text with real spaces.
3. **Folio audit** from Vision (next section) — before anything else, so a
   missing leaf can be rescanned while the slow passes run.
4. **Searchable PDF**: `vision_layer.py` over the *original* page images. Do
   **not** use `mac-ocr searchable-pdf`: it writes every word as its own text
   object with no space characters, so pdfium/pdftext/marker extract
   `thetenfingers`; viewers hide it, extraction does not.
5. **olmOCR** over the renders (`image_ocr.py`, default model): the base text,
   one markdown blob per page.
6. **Assemble** (`examples/olmocr_vision/assemble.py`): per page, olmOCR blocks
   + Vision geometry → chapter files (details below).
7. **Cross-engine diff** (`xocr_words.py`) → every disagreement adjudicated on
   the page image by subagents (`adjudicate_crops.py`, `adjudicate_brief.md`)
   → per-file `{file, old, new}` fixes the assembler applies. `xcheck.py` in
   the example finds only long gaps (dropped lines/paragraphs).
8. DeepSeek proofread (cheap, finds a different set), italics/bold from the
   scan, Index/Contents rebuilt with page links, build, scrub, epubcheck.

### Folio audit: missing leaves, duplicate pages, blank pages

Read the printed page number of every page from Vision (a 1–3-digit or roman
line in the top or bottom 7–10 % of the page) and fit `folio = pdf_page −
offset`. A **jump in the offset is a gap**; a folio seen twice is a duplicate
scan. Found in one session: a 2-page duplicate (pp. 276–277 scanned twice,
byte-identical), and two missing leaves (pp. 52–53, 98–99) in another book.

- **Confirm every gap on the image** — Vision misses folios on ~5 % of pages,
  so a missing *number* is not a missing *page*. Read the footer crops.
- **Text continuity can lie.** Across the 52–53 gap, p. 51 ended "…the second
  half of the" and p. 54 began "treatment plan." — grammatical, and
  wrong. Trust the folios.
- **Blank pages**: check ink (fraction of dark pixels in the inner page), not
  OCR line count — a 0-line page with ink is a figure or display page.
- **Rescans**: merge with `qpdf --empty --pages src 1-67 rescan 1-2 src 68-…
  -- complete.pdf`, re-render, re-run Vision (cheap), and **remap anything keyed
  by page number** (italic runs, figure boxes) rather than recomputing it.
- Ask the user for the rescan as soon as the audit shows the gap; the slow
  olmOCR pass can wait for it.

### Assembling olmOCR text with Vision geometry

olmOCR gives good wording per page but no structure across pages. The
geometry from Vision supplies it:

- **Every newline in olmOCR output is a block break** — it puts a heading and
  its source line on consecutive lines of one "paragraph".
- **Paragraph runs on across the page break** iff the page's first body line
  is flush with the page's modal left margin (indent < 0.02 page widths vs
  ~0.04 for a new paragraph). Override: an indented first line *still* joins
  when the previous block ends without closing punctuation and the new one
  starts lowercase — block quotations are indented on both pages (9 joins on
  one book). For block-paragraph layouts (no indent), join when the previous
  page's last line runs full measure (≥ 0.93 × column) without final
  punctuation.
- **Footnote zone** (the measured rules after five rounds of false
  positives/negatives on 393 pages): a candidate starts at a vertical gap
  ≥ 0.05 in the lower 70 % of the page; it is valid only if *everything to the
  page foot* is footnote material — split into blocks at gaps > 0.03, every
  block after the first must start `N. ` (also accept `S. ` — Vision reads "5."
  as "S."), the first may be an unnumbered continuation only if full-width;
  multi-line blocks need tight pitch (lower-median < 0.0245 for numbered,
  < 0.0222 for unnumbered; body pitch ≈ 0.025). What each rule fixed:
  "Case History" heading + body taken for a continuation; a sub-article
  heading with its small source line ("9. A Short Case Study") taken
  for note 9; single-line notes followed by more notes missed; 2-line notes
  missed because Vision skipped a line and the pitch came out 0.024.
- **Notes from olmOCR, presence from Vision.** Take the trailing olmOCR blocks
  from the first zone note on; unnumbered blocks append to the current note;
  a zone that starts unnumbered continues the previous page's last note (join
  with a space, or de-hyphenate, when the first part ends mid-sentence).
  olmOCR **dropped notes entirely** on several pages and once **numbered a
  continuation** ("4. the same patient in 1904…") — fall back to Vision's text for
  missing notes and match continuations by wording, ignoring a leading number.
- **Refs per page, restricted to that page's note numbers** (as in "Footnote
  references are bare digits"), after mapping Unicode superscripts `¹²³` and
  `<sup>N</sup>` to digits. Fallbacks, in order: the words before the mark in
  *Vision's* line (olmOCR dropped `ventricle.”²`), then the **next page** (a
  note printed on p. 266 whose mark is on p. 267's first lines), then the image.
  One mark was missed by both engines and placed by hand. Verify per file:
  every def has exactly one ref, and the numbers run 1…N without gaps.
- **Page-list spans** inline at each page start (inside the joined paragraph);
  front matter (roman) and the Index pages need them too — place the Index
  ones before the entry Vision reads first in each page's left column.
- **Figures**: dark connected regions outside every Vision text box (downsample
  ×8, mask text boxes, dilate, keep regions > 1.5 % of the page) found all 7
  photos/diagrams in a 691-page book plus one false hit (TOC dot leaders).
  Drop the Vision lines inside a figure box (a diagram's labels) and put the
  image block where its top edge falls among the page's blocks.
- **Quotes**: olmOCR mixes straight and curly. Normalise per block by
  position (`"` after space/`(`/`[`/dash/`*`/`_` → “, else ”), leaving tags and
  link targets untouched — the `*` case matters: `*"Case notes…"` came out with a
  closing quote first.

### VLM failure modes (olmOCR) — and how they were caught

Across one 393-page book, olmOCR disagreed with Vision in 191 places; a
subagent cropping each from the scan found **17 olmOCR errors** (174 were
Vision's: drop caps, the decorative `Th`, script faces, `fuid`, `lowa`). The
olmOCR errors are the dangerous kind — fluent, plausible, invisible to any
spell check:

- **word substitution**: `suppurative`→`supplicative`,
  `autoprotective`→`autoproductive`, `invitatory`→`invitational`,
  `sphenosquamous`→`sphenosquamosal`, `iliopectineal`→`ilipectineal`;
- **silently correcting the author**: printed `brough`, `posses`,
  `temperozygomatic`, `Jonathon` came out "fixed" — restore the print;
- dropped superscript note marks, whole dropped notes, a numbered
  continuation (above); quotation marks added around a headline the print set
  without them.

**So never ship VLM text without a second engine and image adjudication.**
Diff tokens per page (body *and* footnotes separately), ignore digit-only and
whitespace-only differences, and hand the list to a subagent that crops the
Vision line from the page image and returns `{old,new,file}` fixes with `old`
unique in its file. Two engines agreeing on an odd word means it is printed:
DeepSeek later flagged 13 such words ("flax cerebri", "rather that",
"sheet lightening", "that is can"), all genuinely printed.

**German**: Vision is not a base text. It lost or garbled the opening „ in 123
places of one 690-page book (missing, glued to the word, or read as `ạ`) and
misreads umlauts into other valid words (`wachst` for *wächst*, `Antangs`).
Use it for geometry and as the second opinion only.

### Cross-engine adjudication

The procedure that turns "two engines disagree" into fixes, as three steps any
book can reuse:

1. `xocr_words.py olmocr.jsonl vision300.jsonl --pages A-B` diffs the *raw*
   olmOCR page text against Vision's lines, token by token per page, so it
   runs before (and independently of) assembly. Each hunk carries the Vision
   line indices and a bbox. What it drops as noise, each class measured on
   116 pages of an English handbook (96 → 54 hunks): running heads olmOCR kept,
   note-marker digits (olmOCR `Clinic5`, Vision `consciousnessi23`; refs are
   checked separately), and Vision reading a curly opening quote as a glued
   `i` (`iFinally`, `youiRecognition`, `Needsi`). **Keep those filters narrow
   and logged** — the first version ignored any extra `i` and any trailing
   `i`/`l`, which also swallows real olmOCR errors of the same shape (`Modell`
   → `Model`, `sein` → `sen`, `frei` → `fre`). Now an extra `i` is only noise
   at an olmOCR word boundary, never when the Vision token is itself a word the
   book uses, a bare trailing `l` never is, and every skipped hunk goes with
   its reason to `<out>.skipped.json`: read it once per book. Line-end
   hyphenation is joined on the Vision side; tokens are Unicode words, so
   umlauts and diacritics compare as printed.
2. `adjudicate_crops.py disagreements.json pages/ adj/ --split N` writes one
   captioned crop per hunk (both readings in the caption), eight to a sheet,
   and splits the list into N parts on page boundaries. An agent reads a sheet
   per eight entries instead of cropping each one — and the sheets are what
   you spot-check afterwards.
3. One agent per part with `adjudicate_brief.md` filled in. It returns
   `{file, old, new, id, why}` fixes with `old` unique in its file, and a
   report with counts. The assembler applies them after rendering (both
   assemblers here read a fixes JSON and log "superseded"/"not applied").

First full run (a 124-page English handbook, 54 hunks, two Sonnet agents,
~45 s each): 42 were Vision's misreadings or intended absences (figure
labels, tables rebuilt by hand), 12 needed fixes, 0 unclear. The 12: four
times olmOCR "corrected" the print (a rare spelling, an odd surname, the
author's own misspelling), five plain misreadings in notes and bibliography
(two cited surnames, an invented letter in a URL), three photo captions
olmOCR had dropped entirely. Exactly the fluent kind spell checks and
proofreading models wave through: DeepSeek's proofread of the same text
returned 7 findings, all 7 printed exactly so. One run-time lesson: a fix that
inserts a caption must not be anchored on the image reference — alt text is
filled in afterwards and the anchor no longer matches (the brief says so now).

### Italics and bold from the scan — calibrate per font

The edge-orientation tilt metric (mean orientation of strong near-vertical
edge gradients, degrees from vertical, per word after DP segmentation of the
Vision line into its tokens) separated roman and italic where the projection
variance of `italic_slant.py` overlapped. **The italic angle is per font**:
roman −2.5° / italic +11.5° in a Garamond book, but roman −2.2° / italic
+5.5° in a condensed face (threshold 3.5, not 6.5) — re-measure the clusters on
every book. Bold: stroke width per word (2·area/perimeter in the x-height
band; regular 5.4 px, bold 7–8 px at 300 dpi). Measured precision 48/48–68/68
on sampled contact sheets, recall ~86–95 %.

Applying runs: italicise a whole paragraph when ≥ 60 % of its words are in
runs (fixes the partial-line misses inside italic headnotes); widen any span
that starts or ends inside a word to the word boundary (a run beginning on the
second half of a line-break hyphenation produced `eco*nomic…*`,
`Oste*opathy*`); merge adjacent `** **` / `* *` runs so multi-line bold
headings stay one heading; split a fully bold first line off its paragraph.

### Layouts that are content

Some print layouts carry meaning and must survive the reflow:

- **Text printed between the lines.** One chapter set an italic gloss
  *between the lines* of the roman text ("Reading between the lines, one may /
  view the whole pattern…"), with underlined words linking the two. OCR made it
  alternating paragraphs and lost the underlines and the last gloss line.
  Rebuild such passages by hand as one block of `<br/>`-separated lines, gloss
  lines indented (two em spaces, U+2003) and italic, underlines as `<u>` (valid
  XHTML). audit.py's "mid-sentence paragraph ends" list is what surfaced it.
- **Centred verse with `***` separators**: keep centred consecutive lines in
  one block joined by `<br/>`; keep `***` as a scene break and never let a
  bold-style pass turn it into an empty heading.

### Boxed sidebars float across the text

Practitioner books, textbooks and manuals set case reports, tips and
definitions in **ruled boxes** that the typesetter floats wherever they fit —
at the foot of a page, or as whole pages — **in the middle of a main-text
sentence**. OCR reads the page top to bottom, so the box lands inside the
paragraph, and the page-break joiner then glues the next page's continuation
onto the *box's* last paragraph. Measured on one 124-page book: 10 boxes, 5 of
them interrupting a sentence (`…and the pattern usually settles. Such` / two
whole-page boxes / `changes are worth noting for later…`). The completeness
check surfaces them as "doubtful joins" across pages; nothing else does.

- **Find the boxes from the scan**, not the text: `sidebar_boxes.py` takes every
  long horizontal rule (on a vertically dilated mask, so a slightly skewed rule
  is one run), pairs it with the farthest opposite rule that keeps *both* side
  edges ruled (≥ 85 % of rows inked within ±30 px — scanned frame edges are
  skewed and broken), and rejects frames with a long vertical rule or heavy ink
  inside (ruled tables, framed photos). On that book: 10/10 boxes, plus 2 false
  hits — framed figures with a pale interior. **Drop every hit that overlaps a
  figure box**, and look at the rest. Measures that failed first: the longest
  dark run per row (a skewed rule splits into two runs, so the box came out
  half-width), and the nearest opposite rule (a bold title line inside the box
  passes as a rule and splits the box in two).
- **Split the blocks by position**: a block belongs to the box when more of its
  words were read by Vision inside the box than outside — or when it equals a
  Vision line inside the box (the box title often repeats a phrase the main
  text also uses, so the word count ties).
- **Emit the box after the paragraph it interrupts**: if the last main-text
  block before it ends open (no closing punctuation), defer the box until the
  next page's continuation has been joined; consecutive whole-page boxes queue
  up. A whole-page box carries its own page-break span, or page 51's marker ends
  up on page 53's text.
- **Render it as a blockquote** with the short first line as a bold title, not
  as a heading (box titles are not part of the chapter outline and would break
  the heading levels). Note refs can sit inside a box, so search the box text
  for them too. `examples/olmocr_vision/assemble.py` implements all of this
  behind `bookcfg.SIDEBARS`.

### Scan input: resolution, colour, file size

Measured on three user scans: all were **colour JPEG at 129–172 ppi** (41,
169 and 395 MB for 154, 395 and 691 pages). Their size came from colour and
light compression, not from resolution — which was *below* what OCR wants.

- **Don't downscale before OCR — upscale.** Render to 300 dpi for Vision
  (measured gain, see Pipeline step 1). olmOCR resizes every page to 1288 px on
  the long side internally, so large renders cost it nothing. The 300 dpi
  renders are temporary work files (≈ 0.9 MB/page); delete them when done.
- **Recompressing the searchable PDF**: `recompress_pdf.py IN OUT
  [--quality 75]` re-encodes every page image without colour as greyscale
  JPEG at the *same pixel size* (the OCR layer stays aligned; the text layer is
  untouched) and keeps colour pages (covers, colour photos — detected by
  saturation) as they were. Measured: 45 → 22, 177 → 87, 415 → 203 MB, text
  layer byte-identical on every page, quality 75 visually clean at 130–170 ppi.
  **Don't downsample below ~150 ppi** (footnote type breaks up) and **never
  use lossy JBIG2** for a reference copy — its pattern matching can swap
  similar glyphs. Keep the untouched scan as the master; the searchable PDF is
  derived and can be rebuilt with `vision_layer.py`.
- **Advice to give the person scanning** (record it in the handover):
  - text pages at **300 dpi greyscale** (400 dpi for small print or footnote-
    heavy books) — better OCR of small type and more reliable italic/bold
    detection from stroke geometry;
  - **colour only for the cover and colour photo pages**;
  - save as JPEG ≈ quality 85 (or a PDF with that compression), one file per
    book, pages in order, no duplicates; include **both covers** (the back
    cover usually carries the blurb for `dc:description`);
  - check the page sequence before handing over (a missed leaf costs a
    rescan later — see the folio audit).
  This gives sharper text than 150 ppi colour at a similar file size.

### Covers

Render the scan's own cover first if it has one — at 1035×1560 it beat every
web copy (333×500) of one book. For web covers, the sources that gave
full-size images: BT Publisher Services ONIX media (3672×5550 original behind
a width parameter that is ignored), the DNB cover service
(`portal.dnb.de/opac/mvb/cover?isbn=…`, ~400×600), Shopify shops'
`/products/<handle>.json` (lists original image URLs — but check for square
crops). Open Library and AbeBooks top out around 333×500; Google Books often
has only a placeholder. Always *look* at the image before using it.

### epubcheck inside the sandbox

Inside the Bash sandbox epubcheck reports **every** JPEG as `PKG-021`
(corrupt image) — even EPUBs that validated clean before. Java ImageIO fails
there; the images are fine. Run epubcheck with the sandbox disabled for the
real verdict.

## The PDF's own text layer is bad OCR — re-OCR before cleaning

*(Fallback recipe when the local Vision/olmOCR toolchain above is unavailable.)*

Some scans ship a text layer from a 1990s-era OCR pass that is damaged at
*character* level on every page, e.g. `tht• human soul`, `co1nplcx inte
raction`, `ph_)•siral energy`, `psychot i c`. No amount of cleanup repairs
this; the fix is to re-recognise the book. Tell it apart from ordinary scan
damage with one cheap metric: **stray single letters as a share of tokens**
(`\b[A-Za-z]\b` excluding "a"/"I"). Above ~2% means the layer inserts spaces
inside words and must be redone; audit.py's "isolated single characters"
counts give the same signal (750 bare `t`, 380 `i`, 184 `l` in one book).

**Do not reach for marker's `force_ocr`.** Surya measured ~3 min/page on an
M-series laptop — 22 h for a 448-page book. Use tesseract and hand marker the
result:

1. render every page at 300 dpi greyscale (pypdfium2), JPEG q80;
2. `tesseract p.jpg p --psm 1 -l eng pdf txt`, 6 worker processes;
3. `pdfunite` the per-page PDFs (in chunks of 100 — argv limit) into one
   searchable PDF. Steps 1–3 took **5 minutes** for 448 pages;
4. re-run marker over that PDF with **`disable_ocr: True`** so it uses the new
   text layer and only runs layout detection (~6.5 s/page).

**Batch step 4.** A whole-document run on a 448-page / 466 MB PDF was killed by
the OOM reaper with no traceback — the log simply stops. Convert in 32-page
batches in one process, reusing `create_model_dict()`, and `gc.collect()`
between them (~45 min total). Image filenames carry the absolute page index
(`_page_114_Picture_1.jpeg`), so batches cannot collide.

Measured on one book: stray single letters fell 2.90% → 0.92%; `the tn ind
will regress` became `the mind will regress`. Keep the original dump in
`pdf2epub-source/` and write a short `README-reocr.md` there recording what was
done, or the next person will not know the markdown came from a different OCR
pass than the PDF.

**Afterwards, expect a different damage profile**, not none: drop caps that no
OCR can read (see below), printed curly quotes read as pairs of apostrophes
(`''heat"'` for `“heat”` — 768 instances in one book; normalise `''`→`"`,
`"'`→`"`, `'"'`→`"`, rescuing `''s`→`'s` *first*), and end-of-line hyphens
dropped on genuinely hyphenated compounds (below).

**Do not use quote-mark parity as a check on an English book.** A quotation
running over several paragraphs opens at each paragraph and closes once, so odd
`"` counts per file are correct typography, not damage.

## Dropped ligatures in born-digital PDFs

Some born-digital PDFs set ligatures (fi, fl, ff, ft, Th) from a font without
a usable ToUnicode mapping. The text layer — and therefore marker 1.x and
pdftotext — keeps only one letter of the pair, so words come out one letter
short: `fnden` (finden), `häufg` (häufig), `Stofe` (Stoffe), `Botschaf`
(Botschaft), `Teater` (Theater), `Konfikt`, `überfüssig`. Measured on a
15-page excerpt of a German trade book: **152 damaged occurrences** (66
distinct words), and the damage is **systematic** — every occurrence of
"häufig" was broken, so the correct form never appears in the book.

Consequences for detection:

- **The book's own vocabulary can't confirm the repair** (the correct form is
  absent). `ligature_check.py` found 0 of 66 that way. Use a dictionary: the
  bundled `spellcheck.swift` queries the macOS system speller (every language
  macOS ships; no download). It must run **outside the Claude Code sandbox** —
  inside it the spell XPC service is blocked and every word "passes" (the
  script detects that and stops).
- **Candidates are one inserted letter**: `i/l/f/t/h` right after an `f`, `h`
  right after `T`/`t`. A repair is proposed only if the damaged form is
  rejected and exactly one candidate is accepted. Measured: **51 correct
  repairs covering 83 % of the damaged occurrences, 0 wrong repairs**.
- **Spellers accept many damaged compounds** (`ofenbar` = Ofen+bar,
  `Stafel`, `Hälfe`), and some damaged forms are real words (`hilf` for
  hilft, `verkauf`, `Profs`). Those can't be decided by spelling; the script
  lists them as **REVIEW** (damaged form and a repair both real words) — in
  the measured excerpt 30 entries, 10 of them real damage, bringing coverage
  to 91 %. Decide them in context or via the DeepSeek proofreading pass.
- **Gate on "systematic"**: an undamaged book yields 0–4 repairable words
  (coincidences like `Tai`→`Thai`, and the book's own printed typos), a
  damaged one dozens. Below `--min-repairs` (default 10) the script reports
  "no systematic ligature damage" and suppresses the review list. Measured:
  three English and one 690-page German book without the defect → 0, 0, 0
  and 4 (all correctly not called damage).
- Never apply the list blindly: the 4 hits in the undamaged German book
  included two **printed typos** an image check had deliberately restored.
- marker 2.0 re-OCRs such blocks with its VLM and fixes the ligatures (126
  words in the same excerpt) — but needs llama.cpp, is ~11× slower there and
  flattens code blocks (see the pdf2epub fork's notes); for marker 1.x output
  this script is the cheap repair.

## Hyphens dropped at a printed line break (born-digital *and* re-OCR'd)

Marker joins the two halves of a line-break hyphenation and removes the hyphen.
That is right for ordinary hyphenation (`bound-`/`aries` → `boundaries`) and
**wrong for a compound that is really spelled with a hyphen** — `self-`/`care`
silently becomes `selfcare`. Neither audit.py nor epubcheck can see it.

- **Born-digital PDFs may not use a hyphen character at all.** One 2017 book
  marked all 1539 of its line-break hyphenations with **U+0002**, which marker
  drops. Find every one from the PDF text layer and keep the joins that are not
  English words:
  ```python
  full = "".join(d[i].get_textpage().get_text_bounded() for i in range(len(d)))
  splits = re.findall(r"([A-Za-z]+)\x02\s*([A-Za-z]+)", full)
  ```
  That found 7 real drops in 1539 joins (`well-known`, `self-care`,
  `one-on-one`, `half-out`, `full-blown`, `two-year`) against a long tail of
  correct joins. A 2013 book gave 35 real drops in 49 joins — same marker,
  wildly different ratio, so don't calibrate expectations from one book.
  **Don't turn the list straight into blanket token replacements.** Check each
  joined form's frequency in the output first: one book spelled `reestablish`
  three times and only *one* of them was a broken `re-establish` (the other two
  are how the book spells the word), so that one needs an anchored replacement,
  not a `\breestablish\b` rule.
- **On a re-OCR'd scan there is no marker character**, so work from the output
  instead: take every token that is not a dictionary word and rare in the book,
  and split it where both halves are frequent words. Then resolve each
  candidate against **how the book spells that compound elsewhere** — count
  `a-b` vs `a b` vs `ab` across the whole text and take the majority. That
  cleanly separated `near-death`, `manic-depressive`, `self-awareness`,
  `long-term`, `higher-order` from `brainchild`, `lifetimes`, `madmen`,
  `overcame`, `aftereffects`, which must be left alone.
- The same scan also glues a **function word** to its neighbour (`ofthe`,
  `tothe`, `isthat`, `acommon`, `Theessence`, `Ido`). Same scan, same fix, but
  check each: `apolitical`, `asides`, `atom`, `anew`, `informs` and `attended`
  are real words the heuristic flags.

## Em dashes dropped at a printed line break (and read as list bullets)

Same defect class as the hyphen above, different character, and it reads as
ordinary prose so nothing flags it. Marker deletes an **em dash that falls at a
printed line break** — 13 of them in one 446-page born-digital book, always
mid-sentence where the dash carried the whole parenthetical:

```
PDF:  …letting our attention settle—
      can only happen if we practise.
dump: …letting our attention settle can only happen if we practise.
```

The sentence is still grammatical, which is exactly why a skim slides past it.
Two related shapes from the same book:

- **A dash that *opens* a printed line becomes a markdown list bullet.** A
  bibliography's repeated-author run (`—, Finding a Quiet Mind…`) came back as
  `- —, *Finding a Quiet Mind…*` — a bullet list where the print has paragraphs —
  and the first entry lost its dash outright (`- , *Finding…*`), because marker
  consumed `— ` as the bullet and left the comma. Fix with
  `re.sub(r"^- (—,)", r"\n\1", body, flags=re.M)` plus an anchored replacement
  for the eaten one, and re-check the blank lines: consecutive `—,` lines with
  no blank between them collapse into a single paragraph.
- **Superscript ordinals arrive detached**: `the 7 th century C.E.`,
  `the 4 th`. Safe global fix: `re.sub(r"\b(\d+) (th|st|nd|rd)\b", r"\1\2", …)`.

**Finding them is not a grep problem** — there is no local signature. Use the
token diff below with em dashes kept as their own token; it enumerates all of
them exactly.

## Two-column born-digital PDFs: rebuild the structure from the PDF itself

A PDF that reflows the printed page into two columns (common for scanned books
re-set for print-on-demand) gives marker a hard time: it keeps the words and
the italics but loses most of the structure. The PDF's own text layer, however,
is clean and carries everything marker lost, so the markdown supplies the
*wording* and the PDF supplies the *structure*. Four measurements do the work,
and each is worth running on any born-digital book:

- **Charbox coordinates are in mediabox space, not cropbox space.** A page
  reporting `get_size()` 493×630 can have char boxes out to x=584 because the
  cropbox starts at x=108. Get the column split from the *measured* x
  histogram, not from the page width, or every line comes back truncated at
  the gutter and the text reads as nonsense.
- **Cluster characters into lines by the box *bottom*, with a gap threshold**,
  not by nearest-neighbour: descenders (p, j, y, g) sit 2–3pt below the
  baseline and chain a row away from its own line if you match on "nearest
  existing row". Line pitch ~10pt, descender offset ~3pt, so a 1-D gap
  clustering at 3.5pt separates lines exactly.
- **The first line of each column says whether the markdown's block break
  there is real** (see "Paragraph structure from the printed first-line
  indent"): indent ~+12pt means a new paragraph, ~0 means the paragraph runs
  on. On one 446-page book that decided 497 joins, including the case no text
  rule can see — a paragraph that happens to start a new sentence at the top of
  a page. Two traps: the running header has to be dropped first (it sits more
  than 1.7 line pitches above the body), and a paragraph set directly under a
  chapter title is flush, so it reads as a continuation — detect the chapter
  opening from the page's first line and never join there.
- **Fonts give you italics and type size per character**
  (`FPDFText_GetFontInfo`, `FPDFText_GetFontSize`). Two uses beyond italics
  recovery: an *all-italic line* is a heading in many reference sections
  (Appendix 1's 90 work titles were recovered that way, including the ones
  marker ran into the following paragraph), and the note markers are the only
  small type on the page — see the next section.

**Chapter and section titles come from the printed table of contents.** Read
it out of the text layer, then locate each title in the dump by its own
squashed first words. The display type is letter-spaced (`Chapte r 4 Basi c
Feature s`), so match on the text with all non-alphanumerics removed, and
expect the printed heading to differ from the contents ("Sections Six and Seven"
vs "Section Six and Seven", "Sections Forty-Nine to Fifty-One" vs "Forty-Nine and
Fifty") — keep a small alias map. Normalise *at word level* before squashing,
or "Sections Six" loses the S of "Six".

## Endnote markers from the type size, not from the text

In a born-digital PDF the superscript note markers are the only characters
smaller than the body: 5.9pt against 9pt (and 6.5 against 10 on the next page,
so take the threshold relative to each page's own modal size). That makes the
marker list *exact and complete* where the markdown's is neither — marker keeps
some as `<sup>N</sup>`, turns others into bare digits glued to a word, and
loses the rest. On a 1705-note book the type-size scan found 1685 of them with
their surrounding text, which places each one to the character.

Then:

- **Align the markers to the printed numbers by sequence, not by the digits
  read.** The text layer misreads the odd superscript (every "11" was missing
  from one book's layer, "6" came through as "5"), but the reading *order* is
  reliable. LCS-align the detected numbers against `1..N`; where the detected
  sequence is already strictly ascending and within range, trust it as read.
- **Combine with marker's surviving `<sup>N</sup>` tags and its bare digits.**
  Three independent sources, each incomplete; together they placed all but 11
  of 1705 references on that book.
- **Enforce ascending order per file** — it is a free, exact invariant. Where
  two references invert, the earlier/larger one was anchored on text that
  occurs twice; drop it and re-place it between its neighbours.
- **A note whose marker is in none of the sources still needs an anchor**,
  because python-markdown silently drops an unreferenced definition. Nearly all
  of them mark the source of a block quotation, so the end of the last block
  before the next reference is the right place; log every inferred placement.
- **Watch for numbers that are not note markers**: a verse number inside a
  quoted stanza, and the chapter number on the chapter's opening page, are both
  set small. Cap at the chapter's note count and drop anything before the first
  marker that reads 1 or 2.

**Parse the notes themselves from the PDF text layer**, where each note starts
a printed line with its number and each chapter's notes restart at 1 under a
heading line. Three printed-layout artifacts break the numbering, and the order
you try the repairs in matters, because each can explain a number that does not
follow its predecessor: two notes set on one line (split at the inline number,
but only where a number is genuinely missing), a number misread by OCR
(renumber, but only a near miss), and a page reference wrapped onto a new line
(`... p.` + `243.` — merge it back). Then give each note its *markdown* wording
by aligning the two note sections token by token, so the italics survive: note
by note matching fails on about half of them because the two readings disagree
on spelling.

## A printed page missing from the source PDF

Check the folio sequence early. One 446-page PDF ran 52 → (two unnumbered
pages) → 56, and the text confirmed it: page 52 ends mid-sentence and the next
page starts a different one. Printed page 53 simply is not in the file, and
with it went the anchors for eleven endnotes — which is how it surfaced, as a
run of consecutive notes whose markers the type-size scan could not find.

Mark the gap in the text rather than letting it close silently, and attach the
orphaned notes to the marker so their text is not lost:

    Here a printed page is missing from the source this EPUB was made from:
    page 53 of the 1992 edition, with the text that carried notes 36 to
    46.[^36][^37]…[^46]

Say so in the README and to the user: a complete copy makes it repairable.

## Words broken by a stray space (and how not to over-join)

Scattered through a born-digital dump the text layer puts a space inside a
word — `o f`, `th at`, `dream ing`, `contem platio n`, `overpow ered` — and in
the worst stretches several per line. Two complementary repairs, both driven by
the book's own statistics; **do not reach for a system dictionary**, which
contains `ing`, `th` and `sam` as entries and will happily "confirm" nonsense:

1. **Merge-only re-segmentation of the damaged paragraphs.** The damage only
   *inserts* spaces, so the search space is which existing spaces to delete —
   never where to add one. A short DP over the paragraph's tokens scores a
   known word +1 (+1.2 for an everyday word) and an unknown token −5, and
   refuses any multi-token join whose result is not a word. That joins
   `th at` → `that` and `o u t o f` → `out of` while leaving `in to` and
   `a part` alone, because two real words beat one.
2. **A statistical pass over the whole book for the rest**: join `A B` when
   `AB` is common in the book (≥5), the pair `A B` is rare (≤3) and `AB` is at
   least 3× more frequent than the pair.

Guards that each cost a real false positive before being added:

- **Two halves that are each common words stay apart** — otherwise `I am` →
  `Iam`, `Good Natured` → `GoodNatured`, `my Self` → `mySelf`.
- **An initial is not a fragment**: `the N.S.A.` → `theN.S.A.` happens because
  "then" is a word. Refuse a join whose last piece is a single capital.
- **An apostrophe starts a new word**: `one's own` → `one'sown`, because "sown"
  is a word and the apostrophe splits the span.
- **Weight everyday words slightly higher**, or `an d is n o t` resolves to
  `an dis not` ("dis" being a word in a book full of Sanskrit terms).
- **Build the vocabulary from the undamaged pages only.** If the damaged region
  is in the corpus, `ing` and `th` become "words" and nothing joins.

The same vocabulary trick fixes the **letter-spaced display type** in verse
quotations set in small capitals (`T H E`, `TH E`, `WHIC H`, `THA T`): collapse
a run of single capitals, and glue a short all-caps fragment to its neighbour,
only when the result is a word the book uses. Accept the residue: a word
damaged in the one place it occurs cannot be confirmed and is best left.

## Verify against the PDF text layer — the strongest check available

On a **born-digital** dump the PDF's own text layer is a near-perfect reference
copy of the book. Diffing it against the finished chapter files at token level
is the only pass that finds *content pdf2epub silently dropped*, which is a
different failure from everything else in this skill: audit.py sees
well-formed markdown, epubcheck reports 0/0, and the prose reads fine because
what's missing left no hole.

```python
import difflib, glob, re, pypdfium2 as pdfium
d = pdfium.PdfDocument(pdf_path)
pdf = "\n".join(d[i].get_textpage().get_text_bounded() for i in range(len(d)))
pdf = pdf.replace("\x02", "-")            # the line-break hyphen marker
out = "\n".join(open(f, encoding="utf-8").read()
                for f in sorted(glob.glob("*.md")))

def norm(s):
    s = re.sub(r"<[^>]+>", " ", s)                       # drop inline HTML
    s = s.replace("‘", "'").replace("’", "'")
    s = s.replace("“", '"').replace("”", '"')
    s = re.sub(r"[—–]", " \x01 ", s)                     # keep dashes as tokens
    return re.sub(r"[^A-Za-z0-9\x01]+", " ", s).lower().split()

A, B = norm(pdf), norm(out)
for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, A, B, autojunk=False).get_opcodes():
    if tag == "equal":
        continue
    print(tag, " ".join(A[i1:i2])[:120], "||", " ".join(B[j1:j2])[:120])
```

`autojunk=False` matters — without it SequenceMatcher treats frequent tokens as
junk on a book-length sequence and the alignment falls apart.

**Read every hunk.** In one run this produced, from a book that had already
passed audit.py and epubcheck cleanly:

- **four subsection headings dropped entirely** — each sat alone at the foot of
  a printed page ("A Short Heading", "The Meaning of a Term", "Where the Energy
  Goes"); a fourth was swallowed into the following paragraph
  (`…true calm. The ReckoningWe say that…`);
- a **one-word orphan line** at the top of a page (`…more and more determined to
  learn about` + `it.` on the next page) — the sentence just stops;
- an epigraph's **closing verse line emitted two paragraphs later**, in the
  middle of the body text (so it is a *move*, not a loss — inserting it without
  deleting the stray copy duplicates it; check before you patch);
- a dropped `—AUTHOR SURNAME` epigraph attribution;
- the 13 line-break em dashes above.

Notes on reading the output:

- **Expect, and account for, every deliberate difference**: the printed TOC you
  dropped, hand-written front matter, alt text, and the `[url](url)` duplication
  markdown link syntax creates. Anything left over is a bug.
- **The PDF side has its own line-break splits** that marker correctly joined
  (`prac tices`, `comprehen sive`, `a s`) — those hunks confirm the cleanup,
  they are not defects.
- **Iterate to a clean diff**, then stop; a residue of only the known-deliberate
  hunks is strong evidence the text is complete.
- Run it **after** the page-break joiner and the SPECIALs, on the split chapter
  files — that is the artifact you ship.
- On an **OCR-scanned** book this does not work *if* the markdown came from the
  same text layer. But **check first** — see the next section; marker often runs
  its own OCR and ignores an embedded layer, and then the two sides are
  independent engines and the diff is the best check you have.

## Cross-OCR diff on a *scanned* book — when the PDF has its own text layer

A library scan usually ships an embedded text layer from the scanning service's
OCR (ABBYY etc.), while marker runs surya over the page images and **ignores
it**. So the dump and the PDF text layer are two independent recognitions of the
same paper, and diffing them finds what *one* engine dropped. Check before you
assume the PDF side is useless:

```python
tx = pdfium.PdfDocument(pdf)[50].get_textpage().get_text_bounded()
```

If that comes back as clean prose with real curly quotes (and often `\x02`
line-break-hyphen markers) while the markdown has straight ASCII quotes, it is a
*different* pass and the diff is worth running.

Character-level disagreement between two engines is constant noise, so report
only **long PDF-side gaps** (`delete`/`replace` hunks of ≥ 8–10 tokens), and
filter out printed furniture: running headers, folios and plate captions account
for nearly every hunk. Build the filter from the output files' own `# ` headings
plus digits and drop any hunk that leaves ≤ 2 other tokens. On two books this
reduced ~170 raw hunks to a dozen, of which **three were real losses**:

- an **OCR eye-skip on a repeated phrase** — a whole printed line gone, and the
  sentence still grammatical: `It will hold as long as the contract
  [holds, it will pay as long as the contract] pays, and then it will lapse.`
  Same shape in the other book:
  `but what is natural to the child [remains. And what is natural to the child?]
  What one sees…`. Nothing local flags these — only the diff does.
- the **opening of a question dropped at a page break**, so the paragraph starts
  mid-sentence.

Two caveats: the two sides disagree about *where* relocated material sits (notes
you moved into chapters, a dropped index, plate captions you re-placed), so
expect a few huge hunks that are deliberate; and a `<[^>]+>` tag-stripping regex
will eat thousands of characters if the text contains one unmatched `<` — bound
it (`<[^>\n]{1,60}>`) or the token counts come out absurdly low.

## Highlighter ink: the one loss both OCR passes share

A previous reader's highlighter defeats *every* OCR engine on that line, so the
cross-OCR diff above is blind to it — both sides are damaged the same way. It is
the only content loss in this skill that no text-based check can find, and it
reads as plausible near-prose: `In this way one can hings against which one
reacts, if only one nows how to fly`, `See only way to find the answer in ourselves
eewii is patience`, `That i is the first condition`.

Find it **from the scan's colour**, not its text — on a cream-and-black page the
ink is the only saturated pixel:

```python
im = doc[i].render(scale=0.45).to_pil().convert("HSV")
h, s, v = (c.load() for c in im.split())
n = sum(1 for y in range(0, ht, 2) for x in range(0, w, 2)
        if s[x, y] > 110 and v[x, y] > 110 and 15 <= h[x, y] <= 60)
```

Flag a page above ~0.0012 of sampled pixels; the colour cover is the one false
positive. On a 308-page book this found **13 marked pages in ~2 minutes**, of
which 4 had really lost text and 9 were fine — so highlighting does *not* imply
damage and you must check each one. Crop the highlighted band (the rows carrying
ink, ±70 px) and read it against the output; put each repair in `clean.py` as a
SPECIAL with the printed wording. The companion book, scanned from an unmarked
copy, had 0 of 307 pages flagged — so run the scan, don't assume.

## Drop caps: the chapter's first word loses its initial

A printed drop cap is display type that OCR reads as junk or not at all, so
every chapter opening starts with a mangled first word — in one book all 21 of
them: `1° NG AGO`, `T" ERE ARE LOTS`, `Ki" RLY IN THE evening`, `ps SSIONATE
ADVOCATES`, `Hi PPOCRATES`, `Axe IENT EGYPTIAN`, `"fe N'T JUST DO something`,
`HEN I FIRST met`, `AM DELIGHTED`, `OHN SMITH HAS written`. Find them by
grepping for a paragraph that opens with an ALL-CAPS run (`^.{0,6}[A-Z][A-Z' ]{6,}`)
— that's the small-caps opening line these books set after the drop cap. Each
is then fixed unambiguously *by its own sentence* (`LONG AGO`, `THERE ARE LOTS`,
`EARLY IN THE`, `PASSIONATE`, `HIPPOCRATES`, `ANCIENT`, `"DON'T`, `WHEN`,
`I AM DELIGHTED`, `JOHN SMITH`), so this is one of the few reconstructions that
does not need the page rendered. Epigraph attributions set in the same display
face are mangled too (`Marl LindqvisT` → `MARI LINDQVIST`, `Srr EDWARD
MARLOW` → `SIR EDWARD MARLOW`) and do need checking against the page.

## Chapter numbers set as display type — read them off a contact sheet

A lecture series whose chapters are *only* numbered (no titles) puts the numeral
alone on the opening page in a large display face. OCR gets maybe a quarter of
them (`1`, `2`, … then nothing until `15`, then `36`) and the embedded PDF text
layer usually gets the same quarter, so neither source can give you the
structure. Do not interpolate from page spacing — chapters in one book ran from
2 to 10 printed pages, and two of the "gaps" really did contain a chapter.

Cheap and exact: find the candidate opening pages (a page whose first lines are
a short numeric-looking token, or a small-caps run after the running header),
render the **top 6–24 % strip** of each at scale 2, stack twelve strips per
sheet with the PDF page number drawn on each, and read four images. That settled
47 chapters in one pass, including the three the text layer had lost, and the
numbers then cross-check themselves: they must run 1..N with no repeats.

Anchor each chapter by its **opening sentence**, not by line number — the
SPECIALs and the page-break joiner move lines around, and a drop-cap repair
(`1HE`→`THE`) may land before or after your split, so match on the text *after*
the first token.

In such a book the printed table of contents can be flatly wrong: one listed the
Conclusion on page 237 where the page itself prints 263. Trust the folios and
the part-divider pages, not the TOC.

## Q&A books: the question italics survive on some pages only

A lecture-plus-questions book typically sets `Question: *italic*` and
`*Answer*: roman` throughout. Marker recovers the italics from most pages and
misses whole stretches — in one book 86 of 366 questions came back roman — which
leaves the reader unable to tell question from answer. Confirm the convention on
two or three rendered pages, then restore it structurally: wrap any
`Question: …` paragraph that contains no `*` at all, keeping a trailing `[^n]`
outside the italics. Leave the ones that already have partial emphasis alone —
those are the printed roman-inside-italic contrasts (`Question: *What language
are* amka, tolu, brem?`).

Two related repairs on the same books:

- **The label itself arrives in five shapes** (`*Answer-.*`, `*Answer.*`,
  `*Answer*:`, `*Answer*;`, `Answer:`). Normalise with a line-anchored regex,
  not a string-pair list — and if your `apply_pairs` helper uses
  `str.replace(old, new, 1)` so that endnote anchors stay unique, a pair list
  will silently fix only the *first* of 99 occurrences.
- **A short answer gets merged into its question paragraph**
  (`Question: *… by breath? Answer:* Yes.`) — grep for `Answer` inside a line
  that starts with `Question:`; there were five per book, and each needs
  splitting into two paragraphs.
- The extractor also splits one italic question at its punctuation, leaving the
  comma roman (`*…to maturity*, *and on which plane?*`). Collapse `\*([,;:]) \*`
  → `\1 ` **on question lines only** — elsewhere `*Title A*, *Title B*` is two
  genuinely separate italic runs.

## A scanned page too faded to read — mark it, do not guess

Occasionally the *ink on the printed page* is too faint for any OCR: the
paragraph comes back as fluent-looking word salad (`Still found myself
samgeling. ... and warms in regional cases from in the near the chair`, then a
2285-character run of `of the second of the second`). Detect it by the share of
non-dictionary, book-rare tokens per paragraph (>7% is worth a look).

Render the page and try again with contrast enhancement
(`ImageOps.autocontrast(im, cutoff=(0.2, 12))` plus `ImageEnhance.Contrast`),
then re-run tesseract on the enhanced image. When that still fails — and it
does, when the ink is genuinely gone — **restore only the sentences you can
actually read and replace the rest with an explicit editorial marker**
(`[A passage here is too faded in the source scan to be read.]`). Inventing
connective prose to bridge the gap is the one failure mode a reader can never
detect. Record the exact replacements in a side file (`faded_page_fixes.json`)
that clean.py loads, so they are reviewable, and flag the pages to the user:
a better scan makes them redoable.

## Pre-processing: DRM-blocked PDFs

Some PDFs carry a vestigial `/EBX_HANDLER` security entry (Adobe ADEPT DRM)
that causes PDFium to reject them with "Unsupported security scheme error" —
even though `pdfinfo` and `qpdf` both report "File is not encrypted." This
happens when the content was never actually encrypted but the `/Encrypt` dict
remains. Fix before running pdf2epub:

```bash
qpdf --decrypt input.pdf output_clean.pdf
```

Verify with `python3 -c "import pypdfium2; doc = pypdfium2.PdfDocument('output_clean.pdf'); print(len(doc))"` — if it opens without error, proceed.

## Body-text page-break splits with spurious list prefix

When a page break falls inside a list item, the continuation on the new page
sometimes gets a `- ` markdown list prefix attached (pdf2epub artefact),
making it look like a new list item. In the raw source the pattern is:

```
- N. Some text ends with a hy-

<span id="page-N-0"></span>phen continuation
```
or (without a visible span):
```
- 9. Resilienz und Res-

- sourcen verfügen können
```

Fix with a SPECIAL before span removal:
```python
("Resilienz und Res-\n\n- sourcen verfügen können",
 "Resilienz und Ressourcen verfügen können"),
```

When content was lost at the page boundary (OCR gap, not just hyphenation),
the gap cannot be recovered automatically — leave it and note it for the human
review pass.

## OCR-scanned dumps (no page anchors) — scanned-book mode

A dump with **zero** `<span id="page-N-M">` anchors that also shows
character-level OCR damage is a *scanned* book (OCR text layer) — a different
artifact class from born-digital PDFs, and not a German-only phenomenon:
Internet Archive scans of English books show the same page-boundary
paragraph splits, plus the library-boilerplate and decorative-divider-image
patterns documented in their own sections below. audit.py reports both
signals. Expect, and fix in this order:

- **Every PDF page boundary became a hard paragraph break** (~1 per page,
  100+ per book): mid-word (`eines Auf-` ¶ `Stellungsleiters`), mid-sentence
  (`Der` ¶ `Mensch wäre…`), inside bold vignettes (`…abgetrie-**` ¶
  `**benen Kind…`), sometimes with the next page's figure block in between,
  sometimes with the continuation re-prefixed as a spurious `- ` list item.
  Repair with the vocabulary-driven joiner in `examples/ocr_pagebreak_join.py`:
  the book's own token frequencies decide each hyphen join (merge
  `Aufstellungsleiters`, keep `Ich-Anteil`, keep `Beziehungs- und`); sentence
  joins only when the continuation starts lowercase or the line ends with an
  article/preposition/comma; restrict sentence joins to **before the
  bibliography** (entries legitimately end without periods); re-emit skipped
  figure blocks after the joined paragraph; iterate to fixpoint, re-run
  audit.py, chase stragglers with SPECIALs.
- **Heading numbers are OCR-mangled** — `i.`→`1.`, `ii.`→`11.`, `g.`→`9.`,
  `io.`→`10.`, `IO.I`→`10.1`, `4 4`→`4.4`, `4-ii`→`4.11`, `Abbildung i:`→`1:`.
  The printed TOC table is the ground truth — verify every chapter/section
  number against it before classifying headings.
- **Letter confusions in body text** (collect as SPECIAL/GLUED): `l`↔`I`
  (`>lch`→`Ich`, `1-bisio-mal`→`1- bis 10-mal`), dropped umlauts
  (`verfugen`→`verfügen`, `fuhren`→`führen`), `sch`→`seh`
  (`Men-`+`sehen`→`Menschen`), `li`→`N`/`H`/`U` (`ResiNenz`, `MultipHzität`,
  `NationalbibUografie`), `lOO`→`100` (`lOOfache`), `\/`→`M` (`\/faße`→`Maße`),
  `seif`→`self` in English titles, stray case flips (`GeSichtspunkt`,
  `KoOrdination`, mid-heading `Im`→`im`). Isolated mangled words
  (`öelich`→`möglich`, `Propf`→`Pfropf`, `Grananten`→`Granaten`) only surface
  in a human skim — budget one.
- **Inner quotes `›…‹` arrive as `>…<`** — *in German born-digital dumps.*
  **Read a sample of the pairs before converting: on scans they are usually
  not quotes at all**, and a blanket conversion corrupts real text. Two
  false-positive classes, one per book, seen in a single session: an English
  scan whose 392 "pairs" were OCR of large display type on chapter-divider
  pages (`>NEED<`, `>SUPPORT<`, `>INTRODUCTION:<` — delete them along with the
  divider, see "Decorative chapter-divider pages"), and a German scan whose 12
  were printed-TOC table rows with wrapped subtitles (they vanish when the TOC
  table is dropped — so drop the TOC *first*, then re-count). Genuine inner
  quotes often already survive as proper `»…«`/`›…‹`, which is itself a signal
  that the `>…<` hits are something else. When they really are quotes, convert
  pairs with
  `re.sub(r'>([^<>\n]+?)<', '›\\1‹', text)` after `<sup>`/`<br>` handling, then
  warn per output file on any remaining `<`/`>`: each is an unbalanced quote
  whose closing mark OCR ate — typically rendered as a stray `e`
  (`angesehene`→`angesehen.‹`), `h` (`gekippth`→`gekippt!‹`), `s`
  (`Jugendamts`→`Jugendamt‹`) or `^` (`hinweggekommen^«`→`…kommen.‹«`). Repair
  by hand from context.
- **Figure-internal labels become headings.** If a "heading" sits directly
  against an image ref and the surrounding paragraph is split mid-word across
  it, render that PDF page (pypdfium2) and look: it is usually a label *inside*
  the diagram (e.g. `#### Horizontale Spaltung` above an anatomy figure). Drop
  the heading, rejoin the paragraph, and keep the figure block between
  paragraphs as in print.
- **Bullets degrade:** `- • item`→`- item`, bold `**• quote**`→`- **quote**`,
  lone `• `→`- `; some list items lose their bullet entirely (restore from the
  parallel items). Digit ranges gain a space (`69- 71`, `1850- 1894`) —
  collapse with `(\d)- (\d)`→`\1-\2`.
- **The glue vocabulary trick generalizes:** a rare token (freq ≤ 2) that
  splits into two frequent words — especially with a function word as one half
  (`Teilnehmerund`, `darfauch`, `reinoder`, `Hinund`) — is a lost space. Grep
  `(und|oder|auch|dann|dass|sich|für|nicht)` as glued suffixes; the audit's
  camelCase list catches the case-signal ones.
- For a single work with numbered sections, **classify headings by rule**, not
  by hand list: `x.y `→`##`; trailing `:`→`####`; starts with `»` or italic
  →`####` (vignettes); source `####` stays `####`; else `###` — plus a small
  override set. ~150 headings classify in 20 lines (see this pattern in any
  recent clean.py produced by this skill).

## Workbooks and study guides — blanks, answer boxes, lost option labels

A printed workbook (exercises, self-assessments, role plays, a Leader's Guide)
has a whole damage class of its own, because the *blank space* is content in
print and nothing in an EPUB.

- **Ask what to do with the answer boxes.** OCR turns the printed ruled writing
  area into a pipe table of empty cells. Three defensible answers — drop them,
  keep them, or replace each with an italic *(space for your answer)* line —
  and the choice changes the book, so ask. Default: drop. But sort the tables
  first: in one 20-table book only 4 were real data tables; 8 were *prose* that
  OCR boxed (the chapter's opening paragraph, wrapped into a one-cell table
  whose remaining cells were the ruling), 3 were pure answer boxes, 1 was the
  printed TOC, and 3 were interleave-scrambled. A **blank** chart whose row
  labels and column headings are authored questions is still content — keep it
  as a table.
- **A multi-column checklist is often one column-major run, not a table.** A
  five-column list of adjectives whose first column ends `efficient` and second
  begins `empathetic` is a single alphabetical sequence read top-to-bottom then
  left-to-right; rendered row-wise it is nonsense. Flatten it to one list.
- **The exercise option labels get eaten.** In a self-assessment scored by
  letter, the printed `a.`–`y.` and `A.`–`Y.` survive at maybe a third of the
  items and arrive as junk at the rest (`. Decide to talk…`, `2 Discuss…`,
  `ie Briefly…`, `ia, Call…`, `E Agreed…` for `j`, `H`, `P`). Do **not** try to
  read them per item. **Reconstruct positionally**: the markdown order matches
  the printed order, so walk the block and assign consecutive letters, stripping
  whatever ≤4-character junk precedes an uppercase/quote start. Situation
  numbers vanish the same way — a situation line is the one ending
  `you would:` / `you think:` / `this situation?`. Verify the whole run against
  2–3 rendered pages; the scoring chart makes a wrong letter a silent
  correctness bug, not a typo.
- **`pdf2epub` writes every printed numbered list as a bullet carrying a
  literal numeral** (`- 1. List the things…`). Convert `^- (\d+\. )` back to a
  real ordered list and re-indent its sub-items to 4 spaces, or the reader sees
  "• 1." throughout. Where prose sits between two items, indent that prose into
  the preceding item — otherwise the list restarts at 1.

## Page-break split with the page's footnote wedged between the halves

The ordinary page-break split puts the two halves in adjacent paragraphs. When
the printed page carried a footnote, pdf2epub emits **paragraph-tail, footnote
definition, paragraph-head** — so a two-paragraph join silently glues the
continuation onto the *footnote*, and the damage only shows up after the
footnote defs are moved to the end of the chapter file. Fix it as one
replacement over the whole three-block region: rejoin the paragraph and re-emit
the definition after it.

## Two-column interleave scrambling (silent — nothing detects it for you)

On a two-column printed page, OCR sometimes reads *across* the gutter,
alternating one line from the left column with one from the right into a
single stream. This is **not** the page-break split documented above and the
vocabulary-driven joiner will not touch it. It is the most dangerous scan
artifact in this skill, because **every automated check passes**: the markdown
is well-formed, epubcheck reports 0/0, audit.py is silent, and every word is a
real word — only the *order* is destroyed. It survives to the reader unless a
human looks.

It hits two things:

- **Tables.** Each cell becomes a scrambled bag of its own words:
  `| home Mother as long stays possible as |` for *Mother stays home as long
  as possible*; `| Continuous monitoring electronic fetal throughout mother
  every labor for |` for *Continuous electronic fetal monitoring throughout
  labor for every mother*. A two-column comparison table (the common
  "natural vs. medical", "before vs. after" layout) is the classic victim,
  since both columns are narrow and the rows line up.
- **Prose.** Consecutive lines of both columns splice into each other, so the
  paragraph reads as alternating half-sentences:
  `sense of calm and togetherness. Be- most useful thing I do. After I
  go ing part of such a quiet, steady, and home, I feel close to my
  family. I re…` — here column A is *"…togetherness. Being part of such a
  quiet, steady, and shared effort…"* and column B is *"…most
  useful thing I do. After I go home, I feel close to my family. I
  relive…"*. Note the tell: the two halves are individually fluent, so a
  skim-read slides right past it.

**How to find it.** Two greps, both cheap, run them on the *output* files:
- `[A-Za-z]{2,}- [a-z]{2,}` **inside a line** (not at end of line) — a
  hyphenated word fragment stranded mid-paragraph is the interleave
  signature; the normal page-break split puts that hyphen at the line end.
- Read every table cell. If a cell's words don't form a grammatical phrase,
  the whole table is scrambled — one bad cell means all of them.
- The vocabulary split-word scan (below) also surfaces it indirectly: a hit
  like `go ing` whose context makes no sense is a scramble, not a split.

**How to fix it.** Render the PDF page with pypdfium2 and retype from the
image — there is no way to unscramble it from the text alone, because the
line boundaries that would tell you which column a fragment came from are
exactly what was lost. Locate the page by grepping the PDF text layer for a
distinctive surviving phrase:
```python
import pypdfium2 as pdfium
doc = pdfium.PdfDocument(pdf)
for i in range(len(doc)):
    if "debrief" in doc[i].get_textpage().get_text_bounded():
        doc[i].render(scale=3).to_pil().save("p%d.png" % i)
```
Put the correction in `clean.py` (a `POST`/`POST_TABLE` string replace keyed
on the exact scrambled text), not just in the output file, so a re-run
reproduces it. Anchor the replacement on enough surrounding text to stay
unique.

**Related: the split-word vocabulary scan.** Worth running on any English
scan regardless — build the book's own token frequencies, then flag every
`"a b"` whose joined form `ab` is common in the book and whose split form is
rare (`in fants`, `pres sure`, `situ ations`, `encour agement`, `aswell`).
**Check each hit in context before fixing**: `her self-esteem`, `over all the
details`, `up on the hands and knees` and `come in to check` are correct
English that the scan flags as splits.

## Symbol-font mojibake (born-digital PDFs): a dingbat read as a letter

A born-digital PDF that sets typographic dingbats in a symbol font (Wingdings,
ZapfDingbats, a house pictogram font) gives pdf2epub the *byte* of the glyph,
not the glyph — so a decorative arrow arrives as an unrelated Unicode letter.
Neither audit.py nor epubcheck can see this: the character is valid text, it
just means nothing. In one German psychology book (2015) two showed
up, both frequent enough to matter:
- **`¤` = `→`** — the glossary's cross-reference arrow, 32×
  (`ein ¤ Anteil` → `ein → Anteil`).
- **`њ` = `↗`** — the marker the publisher prints before every URL, 16×.

**How to find them:** after the mechanical passes, list every non-ASCII
character in the book with its count. German prose uses maybe a dozen
(`äöüßÄÖÜ«»„“–—…`); anything else with a count above 1 — a Cyrillic letter, a
currency sign, a box-drawing character — is a dingbat that lost its font.
**Render the printed page to see what it really was** — do not guess from
context, the mapping is arbitrary per font.

Replace the arrow with the real character (`→`); for a link marker that only
existed because print can't be clicked, **drop it and make the URL a real
markdown link** instead (mark2epub has no autolink extension, so a bare URL
stays dead text — `re.sub(r"https?://[^\s<>\[\]]+", …)` into `[url](url)`,
stripping trailing `.,;:)` off the match). Watch the emphasis: pdf2epub emits
`*Homepage* њ *http://…*` as three runs, so deleting the arrow leaves
`*Homepage* *http://…*`. Fix those with a SPECIAL that rejoins the run
(`* њ *` → ` `) before the global delete.

## Straight quotes in a born-digital dump

pdf2epub flattens the printed `„…“` to ASCII `"` (368× in one book) — a
typographic downgrade the reader sees on every page of dialogue. Restore it
with a **global left-to-right toggle** (odd occurrence → `„`, even → `“`),
not a per-paragraph one: a German quotation running over two paragraphs opens
once and closes once, so per-paragraph pairing mislabels both halves.

Guards, all cheap: assert the total count is even *before* converting; run the
toggle **after** page-anchor/`<br>`/HTML handling so no tag attribute quotes
are eaten (a `<span id="page-7-0">` swallowed by an early toggle silently
breaks the anchor-removal regex); afterwards assert each output file's `„`
count equals its `“` count and that no file starts inside an open quote.
Inner quotes typed as `,wort'` become `‚wort‘` via SPECIAL.

**English books flatten the same way** (`“…”` → `"`), with one extra wrinkle: the
extractor often strands a **space on the inner side** of the mark — `the word "
surrender "`, `"the path, " or "the way"`. Strip it as part of the conversion
(`“ ` → `“`, ` ”` → `”`); doing it by hand first is guesswork, because you can't
tell an opening from a closing mark without the toggle.

Here a **per-block** toggle is safe where the German global one is not — but
only after you've earned it. The skill warns elsewhere that an English
quotation running over several paragraphs opens at each one and closes once, so
check first: count `"` per block and look at every block with an odd count. In
one 446-page book exactly two blocks were odd, and both were halves of a single
page-break split. So: **run the page-break joiner first, then re-count** — if
every block is even, per-block toggling is provably correct and you don't need
to reason about where a multi-paragraph quotation begins. If some blocks are
still odd, leave those blocks alone (warn and skip) rather than guessing.
Afterwards assert `“` count == `”` count per output file.

Apostrophes are then the leftover `'`. Convert them all to `’` — but handle
genuine **nested single quotes** (`said, 'Do this…,'`) as SPECIALs *first*, or
they silently become apostrophes. There are usually only a handful; find them by
listing every `'` whose neighbours don't match `[A-Za-z]'[a-z]`.

## Library/archive scan boilerplate

Books scanned by a library or archive (Internet Archive, Google Books,
HathiTrust) carry scanning-service credits and cataloging marks that pdf2epub
extracts as if they were book content — they never appeared in the printed
edition and are noise regardless of the "keep the publisher ad" default
(that default is about the *publisher's* back-cover ad; this is the *scanning
service's* stamp):
- A digitization credit line, usually alone in its own paragraph: `Digitized
  by the Internet Archive in 2023 with funding from Kahle/Austin Foundation`.
- A library call number (Library of Congress or similar), often right after
  the back-matter contributor bio, alone on its own line: `XY 123.4 .A567
  2008`.
- Occasionally a bare scanned-page folio number as its own paragraph (a lone
  `12` between two content paragraphs) when a running header/footer got
  segmented as body text instead of dropped.

audit.py's "library/archive scan boilerplate" section greps for these
patterns automatically — delete every hit.

## Decorative chapter-divider pages (scanned single-author collections)

A scanned book of numbered chapters — **zero `page-N-0` anchors** (it's a
scan, so the German-anthology anchor-split model doesn't apply) — where each
chapter opens with a *designed* "Chapter N" divider page breaks the plain
heading-classification model too, because the divider is often a **picture**,
not text. Signs: audit.py's image-triage "sparse text/graphic pages" bucket
clusters right before every chapter start, and its "possible headings emitted
as plain text" section turns up untagged bylines like `Introduction by
<Contributor>`.

- **What's baked into the image vs. left as OCR'able text is inconsistent,
  page to page, even within the same book.** Sometimes the entire "Chapter N
  / Title" graphic is one image with zero recoverable text — e.g. a page that
  renders as "Chapter Two / Working With a Group" with *nothing* in
  the markdown saying so. Sometimes only the "Chapter N" numeral-and-curve
  graphic is baked in, and the essay's own title survives as an **untagged
  plain-text paragraph** right after the image reference. Check every chapter
  start individually; don't assume one pattern holds for the whole book.
- **The front-matter printed TOC is the authoritative source for every
  chapter title** (and often the per-chapter contributor/intro name) — it's
  the one place this text reliably survives as real, extractable text, even
  though the table itself is garbled by column-splitting OCR and gets
  dropped as usual. Cross-reference it, not the divider images, to write the
  real `H1` for each chapter — e.g. source heading/paragraph `"Group Dynamics
  and Approaches to Facilitation"` → `H1` title `"3 Group Dynamics and
  Approaches to Facilitation"`. Fold any surviving plain-text duplicate of
  the title into that heading (delete the redundant paragraph).
- **Move the divider image to `images/unused/` and delete its ref.** It's
  decorative typography standing in for a heading, not a figure. Keeping it
  either duplicates the chapter title as an unreadable image (bad for
  accessibility unless you write alt text repeating the whole title) or,
  worse, leaves a screen-reader user with *nothing* at the chapter boundary
  if alt text is forgotten — the real heading text you already recovered from
  the TOC is strictly better.
- **The contributor byline (`Introduction by <Name>`) is tagged
  inconsistently** — `####` in one chapter, bare `#` in another, no heading
  markup at all (plain paragraph) in a third. Normalize every instance to the
  same level (usually one below the chapter `H1`) regardless of how pdf2epub
  happened to tag that particular occurrence; don't trust the per-instance
  level. A contributor can introduce more than one chapter when there are
  fewer contributors than chapters — a repeated byline name is not an
  extraction error.
- **Decorative display type (cover, half-title, series page) OCRs worse than
  body text.** Large stylized fonts can garble further than ordinary body OCR
  damage: `Quiet Wor GS... MARI LINDQVIST` (→ "Quiet Words...
  Mari Lindqvist"), `Selected fe rs 1971 - 1989` (→ "Selected Papers 1971 -
  1989"). Since the correct text is already known — it's the book's own
  title/author, already sitting in `description.json`'s `dc:title`/
  `dc:creator` — don't try to decode the OCR artifact from context; just
  substitute the known-correct string via a `SPECIAL`.

## Image content triage (blank scan noise vs. text graphic vs. real figure)

OCR-scanned books routinely mis-segment blank or near-blank pages as
"Picture" regions. In one 244-page scan, 15 of 34 extracted images (44%) were
pure scanner noise (dust specks, faint smudges) on an otherwise blank page —
no content at all. Eyeballing every image is slow; audit.py's "image content
triage" section automates a first pass with PIL: downsize each image to a
200×200 grayscale thumbnail and take the pixel population std-dev. Three
bands separate cleanly in practice:
- **std < 5 — blank/scan-noise.** Nothing on the page. Move to
  `images/unused/` and delete the ref without further review.
- **std 5–25 — sparse text or line-art graphic.** Usually a decorative
  chapter divider (see above), running-header logo, or simple line diagram.
  Check a sample by eye.
- **std ≥ 25 — real photo or dense figure.** Needs genuine descriptive alt
  text.
This is a triage, not proof — a full-bleed photo of a plain sky can score
low, a dense halftone artifact can score high — so use it to prioritize which
images to open, not to skip looking entirely.

## Capital "I" misread as other single characters (OCR dialogue/transcripts)

In a therapy-transcript chapter of a scanned English book, the pronoun "I"
came out as **five different glyphs** depending on where it fell — a single
underlying OCR confusion (the capital letterform is easy to misread in
isolation) that surfaces differently by position, all missed by every
generic glue/heading check because none of them look like a "word" problem:

- **A bare pipe `|`**: `| think`, `| was`, paragraph-leading `| urge the
  reader` (this one also fooled audit.py's naive `line.startswith("|")`
  table-row check — read every 1-row "table" the audit reports before
  trusting it). ~35 instances in one chapter.
- **A bare `!`** right after a speaker label's colon, with the colon's space
  dropped too: `Pat:!` → `Pat: I`. Distinguish from real exclamation
  marks by position (immediately after `Name:`) — don't blanket-replace `!`.
- **The digit `1`**: `1 feel right now` → `I feel right now`. Check every
  standalone `1` — but skip ones you deliberately inserted yourself (e.g. a
  `# 1 Chapter Title` heading number).
- **Doubled apostrophe** `''m` → `I'm` (the real apostrophe plus a
  misrecognized "I" collapsed into two ticks).
- **Merged into `Ill`** (dropped apostrophe on "I'll"): safe to fix with a
  global `\bIll\b` regex — `\b` never matches inside "Illinois" or similar,
  since there's no word-break between "Ill" and what follows there.

Grep each pattern across the **whole book**, not just the noisy chapter —
`(?<!\S)\|(?!\S)` for the pipe, `\bIll\b`, `(?<!\S)1(?!\S)`, `''m\b` — and
read every hit before replacing (a formula like `A (body) + B (brain) + …`
legitimately has isolated capital letters; don't let a blanket rule eat it).
This whole category only surfaces by grepping for *shape* (an isolated
single character), not by any word-level or glue heuristic — it's worth a
dedicated pass on any OCR-scanned book with dialogue or quoted speech.

## Interview books: restoring the lost italic of the questions

A book set as an interview (Gespräche, "Im Gespräch mit …", a named
Herausgeber) prints every **interviewer turn in italic** and every answer in
roman. OCR flattens both to plain paragraphs, so the EPUB loses the single
distinction the whole book is built on — Q and A become indistinguishable.
Restore it; it is the highest-value repair on such a book.

- **Don't try to read the italics from the PDF.** On a scan the text layer is
  OCR output in a synthetic font (`FPDFText_GetFontInfo` returns
  `GlyphLessFont`), so there is no italic flag to recover. Verify once, then
  reconstruct structurally instead.
- **The structure is a strict alternation** Q → A → Q → A, which makes the
  turns recoverable without reading every page. Classify by *signal strength*
  first, then let alternation fill the rest:
  - ends `?`/`!` **and** short (< ~550 chars) → question;
  - long (≥ ~550) **and** doesn't end `?`/`!` → answer;
  - everything else → decide from the neighbours.
  A statement-shaped prompt ("Von dieser Methode würden Sie demnach
  abraten.") is a question turn; an answer often ends on a rhetorical `?`.
  Both fall out correctly once alternation drives the ambiguous middle.
- **Run the page-break joiner first.** Alternation only holds on whole
  paragraphs; an answer split at a page boundary otherwise shifts every
  following turn by one and the drift looks like hundreds of errors.
- **Two paragraphing defects break it, and both show up as adjacent
  same-label pairs** — check for those, they are the whole error list:
  - a question glued onto the end (or front) of the neighbouring answer →
    split at the sentence boundary;
  - an answer split across a page break at a full stop → merge.
  Genuine multi-paragraph answers also show as `AA`; verify those few against
  the printed page and leave them.
- **`####` headings that are questions.** pdf2epub tags some questions as
  headings (font-size heuristic) and leaves the rest as plain text — the same
  question is a heading on one page and a paragraph on the next. Feed the
  heading text into the turn sequence as a normal Q, don't keep it as a
  heading, and remember a *question* heading means the next paragraph is an
  **answer** (a chapter heading means the next paragraph is a question).
- **The italic `?` is OCR'd as `!`** far more often than not (`Woran liegt
  das!`, `Der da wäre!`, `korrigieren?!`). Normalise a trailing `!`/`?!`/`!?`
  to `?` **on question turns only** — answers contain genuine exclamations
  inside quotations.
- **Verify by rendering ~8–10 spread-out pages**, not all of them: check that
  the turns you labelled Q are the italic ones. Getting a clean strict
  alternation plus a handful of confirmed pages is strong enough evidence.

## Endnote superscripts OCR'd into punctuation glyphs (scanned books)

In a scanned book with per-chapter **endnotes** ("Notes" back-section), the
in-text superscript numerals rarely survive as digits: OCR renders them as
punctuation garbage glued to the preceding word — `,!`=1, `:?`/`.?`=2, `\*`=4,
`,°`=5, `.®`=6 or 8, `.'`=7, `:'°`=10, `.'!`=11, `!2`=12, `!?`=13, `:'\*`=14,
`:"°`=15/20, `'®`=16, `:?'`=17, `!°`=18, `:!9`=19, `:??`=22, `:\*\*`=24 — the
**same glyph pair maps to different numbers in different places**, so never
build a glyph→digit table. Instead reconstruct **positionally, per chapter**:

- The back-section Notes lists give the ground truth — the note count and the
  reading order pin each garbled marker to its number. Work through each
  chapter start to finish, matching markers to notes 1..N in order; the note's
  *content* (source titles, "Ibid.", names) confirms each placement.
- The Notes lists themselves are OCR-damaged (`- io:` = 15, `- LM.` = 11,
  merged or unnumbered items). **Render the printed Notes pages from the PDF
  and read them by eye** — a few page images recover every entry exactly, and
  markers that OCR *lost entirely* can be verified the same way by rendering
  the body page (this also recovers text OCR swallowed with the marker, e.g. a
  whole line eaten by a run of `. . . .` dots).
- Convert each marker via context-anchored SPECIALs to `[^n]`, move each
  chapter's notes into its chapter file as `[^n]:` defs (drop the back
  section), and validate per file: every ref has a def and vice versa, and the
  def count equals the printed note count.

## Finding superscript markers on the page image

`superscript_marks.py` lists every raised, digit-sized glyph that follows a
word, with the page, the pixel box, tesseract's digit reading and the Vision
words before it, plus contact sheets. It is the image-side check for note
markers, which every OCR engine drops or misreads (Apple Vision read a German
paperback's superscripts as apostrophes or not at all). Per notes group, the
marks found between the chapter pages give the marker count and pages
independently of any OCR text: a run of notes with no marks across a page
boundary points at a missing page, a duplicate digit at a printing quirk (one
book printed the same marker number twice and omitted the next), and the mark
nearest a guessed anchor tells you where the note really goes. What it took to
get usable numbers out of it, on a German paperback with 58 markers verified by
eye:

- Take each line's baseline from Vision's line box, not from the page's ink
  profile (adjacent lines merge into one band), and only from the lower half
  of the box — Vision's boxes are taller than the line pitch, so the line
  above leaks in and every ordinary letter looks raised.
- Require ~x-height (0.75–1.15): apostrophes and the raised German closing
  quote “ are the commonest false hits and are shorter.
- The glyph to the left must reach the baseline — directly, or through the
  dot of `?`/`!`. German typesetting kerns the full stop *under* the
  superscript, so "something below the mark" must only reject letter-sized
  glyphs (accents), never dots.
- Run tesseract with the crop's directory as cwd and bare file names
  (Leptonica fails on absolute temp paths and every reading comes back
  empty). Even then it read old-style superscript figures ~60 % exactly —
  the digit is a hint; the note sequence and the image decide.
- Result: 50/58 markers + 53 false hits (mostly the curve of `?`/`!`, which
  geometry cannot tell from a mark with a kerned full stop), or with
  `--digits-only` 36/58 + 6 false. Use the full list with the contact sheets
  for checking, the filtered one when you need few false positives.

## Linking endnotes to their markers

`endnotes_link.py` does the mechanical part of "Endnote superscripts OCR'd
into punctuation glyphs" once the
chapter files exist: it parses the endnotes file into numbering runs, finds
the marker candidates in the chapter text, aligns them to 1..N, writes `[^n]`
refs and moves each definition into the file that cites it (popup footnotes in
the EPUB; the notes file is emptied and dropped from the chapter list).

- **A numbering run is not a chapter file.** Notes sections are grouped under
  the headings the *author* numbered by — often a part that the Contents (and
  so your split) divides into several chapters, each case history its own
  file. `groups.json` maps each notes-section heading to the run of files it
  covers; numbering continues across them, and each note lands in whichever
  file holds its marker.
- **Align by sequence, never by the digits alone.** OCR turns a superscript
  into a digit glued to the preceding word (`word3`, `»…«12`, `work.4`) —
  olmOCR does this consistently — but also misreads some and drops others, and
  ordinary text has glued digits too (`Typ2`, `B12`). The candidates' values
  in reading order are aligned to 1..N by longest common subsequence, so a
  misread or a stray digit costs only itself instead of shifting every later
  note. Exclude what is never a marker before aligning: decimals, thousands
  and times (`3,5`, `1.200`, `15.30`), references after an abbreviation
  (`S.12`, `Abb.2`, `p.4`), markup (page spans, link targets, existing `[^n]`).
- **Inferred anchors are reported, not hidden.** A note without a found
  marker is anchored at the end of the block before the next linked marker
  (python-markdown drops an unreferenced definition, so it must sit
  *somewhere*) and printed as `INFERRED` — check each on the page image and
  move it with a fix. Measured on a synthetic test (markers injected into real
  chapter text, some dropped, one misread, glued-digit distractors added):
  every present marker linked, exactly the dropped and misread ones inferred,
  no distractor linked.
- **Vision is no source for the markers.** Apple Vision read the superscripts
  of a German paperback as apostrophes or not at all (`Kinderzimmer'`), so
  run the linker on the olmOCR-based text; for a note olmOCR also missed, the
  page image is the only evidence.
- Run it last, after all word fixes, on the files you ship; it refuses files
  that already contain `[^n]` refs.
- Check every `INFERRED` anchor against `superscript_marks.py` (previous
  section) and the page image, then repair the *text* with a fix (add or
  correct the marker digit) rather than moving the anchor: the run stays
  reproducible. First real run (a 1997 German paperback, 58 endnotes in six
  runs, olmOCR text after cross-engine adjudication): 51 linked directly,
  7 inferred. Of those, olmOCR had dropped 4 markers, misread 2 (`3`→`5`,
  `30`→`50`) and read 1 as `*`. One note had no marker in print at all. The
  print also repeated one number for a second marker. After the 7 marker
  fixes, 57/58 linked, each on the page the audit found it on. The unprinted
  note stays inferred, and the duplicate is linked as a second `[^n]` to the
  same note, as printed.
- The notes file keeps its title and page spans after linking; drop it from
  the chapter list (the page-list loses those pages, which hold no text now).

## Bare footnote ref glued to a heading

When a bare digit is the last character of a heading (e.g. `#### Vorbemerkung1`),
it is almost always an in-text footnote reference that pdf2epub glued to the
heading text. Remove it via SPECIAL before heading classification:
```python
("#### Vorbemerkung1\n", "#### Vorbemerkung\n"),
```
The corresponding def (`[^1]: …`) will be orphaned if no other ref exists in
that chapter — python-markdown silently drops it. If the footnote content is
important, add `[^1]` to the first paragraph of that section instead.

## Paragraph structure from the printed first-line indent

On a book whose paragraphs are indented (most trade books are), the scan itself
records where every paragraph begins, and that is a stronger signal than any
text heuristic. Absolute x is useless — the pages of a scan are individually
skewed — but a line's offset from **its own page's modal left margin** is
stable: body lines sit at ~0, a first line at ~+25 to +30pt.

```python
lines = page_lines(doc[p])                       # chars grouped into printed lines
longs = [L for L in lines if len(L[2]) > 30]
margin = statistics.median(x0 for x0, _, _ in longs)
indent = x0 - margin                             # > ~12 means a new paragraph
```

Two uses, both in `para_indent.py` / `para_check.py`:

- **Page boundaries.** Match each page's first body line against the output's
  block starts; if the printed line is flush (indent < 12) the paragraph ran on
  and the two blocks must be joined. This is the only way to catch the case a
  text rule cannot see at all: a paragraph that *happens to start a new
  sentence* at the top of a page. On one 180-page book the lowercase-continuation
  rule found 160 joins and the indent found 10 more that it structurally could
  not have found. Exclude headings, images and table rows from joining, and
  never join onto an attribution line — allowing a block that opens with a
  quotation mark to be joined merged every "Praise for…" attribution into the
  testimonial below it.
- **Mid-page merges.** Run the same measurement over *every* line, not just the
  page's first, and report any printed paragraph start that is not a block start
  in the output. That found 6 paragraph breaks marker had silently dropped in a
  book that already passed audit.py, epubcheck and the PDF text-layer diff —
  the diff is blind to them because no *text* is missing. Three false-positive
  classes to filter: centred chapter-title continuation lines, the lines that
  wrap around a three-line drop cap (they clear the cap, so they look indented),
  and block quotations (every line sits at the indent).

## Italics on a scan: measure the stroke slant

A scanned book's text layer is OCR output in a synthetic font
(`FPDFText_GetFontInfo` → `GlyphLessFont`), so it carries **no style
information**; and marker recovers the printed italics only patchily — 31 runs
out of several hundred in one 1998 book, which loses the author's emphasis on
nearly every page. There is nothing to read the italics from except the page
image, and there is a cheap way to read them.

Palatino italic slants about 11°. Take each word's bounding box from the text
layer, crop the rendered page, and compare the ink's column-projection variance
at 0° against the same projection sheared by -11°. Upright type peaks at 0°,
italic at -11°, and the difference separates them: measured on one page, roman
0.00–0.06 and italic 0.08–0.46. `italic_slant.py` does this in two phases —
`--scan` renders and scores every word into `italic_scores.json` (the slow
part), then the run-building and anchoring re-run in a second off that cache so
the rules can be tuned without re-rendering.

Rules learned by measuring, not guessing — **spot-check a random sample by
cropping each detected run from its own page into a contact sheet and reading
it**; that is what produced each of these:

- **Reject a one- or two-letter single-word run.** In a 24-run sample every
  false positive was one: a paragraph-opening `A`, `At`, `as`, `go`. Too little
  ink for the metric. That one rule took precision from 61% to 91%, and cost two
  true positives (`if`, `we`).
- **Reject a lone determiner/copula** (`the`, `and`, `was`, `for`, `its`).
  The remaining false positive in a second sample was a lone `the`.
- **Bridge a one-word dip inside a run, and widen by one soft word at each
  end.** Otherwise a printed italic `Quiet Water` comes out `Quiet *Water*`,
  which is a visible error rather than a missed one.
- **Anchor, do not place.** Locate the run by its surrounding roman words,
  widening the anchor a word at a time until it is unique, never across a block
  break; skip any run that stays ambiguous and log it. Precision is what
  matters here, recall is not — a wrongly italicised word is a defect the reader
  sees, a missed one merely leaves the status quo.
- **Skip the front matter** (title page, copyright, printed TOC) — it is
  rebuilt by hand anyway, and it is where the metric misfires most.
- **A section of uniformly italic short lines is better handled as a block.**
  The praise-page attribution lines fragment under word-level detection; in that
  chapter the rule "a block that does not open with a quotation mark is an
  attribution" sets them all correctly in one line of code.

Measured on one book: 66 runs restored on top of marker's 31, precision 20/22
and 20/21 on two random samples, recall about a third of the runs detected.
State that trade-off to the user — partial restoration is worth shipping only
because every applied change is individually checkable in `italic_fixes.json`.

## Bulk AI passes (DeepSeek)

Two jobs in this pipeline are hundreds of small model calls per book — alt text
and OCR proofreading. Run them on **DeepSeek**, not Claude: it is billed
separately from the Claude Code subscription and a whole book costs cents.
Key: `~/.claude/secrets/deepseek.env`.

```bash
set -a; . ~/.claude/secrets/deepseek.env; set +a
python3 <skilldir>/deepseek_alt.py "$PWD" --lang English \
    --book "a scanned 1999 English-language workbook
            with cartoons, diagrams and decorative page graphics"
python3 <skilldir>/deepseek_proof.py run "Book.md" --lang English --book "…"
```

**Model.** `deepseek-flash` *is* V4.1 Flash and does **text and vision**, so one
id covers both scripts. `deepseek-v4-pro` costs ~4× and, from 2026-09-14,
DeepSeek routes it to Flash anyway. **Never hard-code a dated id** — the
`deepseek-v4.1-flash-expires-on-MMDD` names expire and then hard-fail. The
`/models` list is not exhaustive; probe a name before concluding it is gone
(`python3 <skilldir>/deepseek.py` prints the list).

**Both are reasoning models** — `reasoning_tokens` are billed as completion and
count against `max_tokens`. Starve the budget and `content` comes back **empty**:
measured, 111 of 142 chunks empty at `max_tokens=4000` with 15 KB chunks, about
half a $1 run wasted. The defaults in these scripts (12000 for an 8 KB text
chunk, 1800 for one image) are the fixed version; `deepseek.py` also retries an
empty reply at double the budget.

**Cost, measured.** 371 images of alt text: **$0.13**; 104 images: **$0.064**.
A 700 KB book proofread: ~$1.00 (half of it the empty-budget waste above); a
230 KB book, 19 chunks: **$0.38**. Rates per 1M tokens, peak: in $0.30 /
out $1.20 — off-peak is half. **Output dominates the proofreading bill**: 28
calls spent 65 K prompt tokens and 309 K completion tokens, 307 K of them
*reasoning*. Budget ~11 K completion tokens per 8 KB chunk when you quote a
figure (`deepseek_proof.py run --dry-run` now estimates on that basis; it used
to assume 3 K and came out 4× low). Per the global instruction: state provider,
model, call count and estimated cost, and get confirmation before a bulk run —
and report the *actual* cost afterwards.

**Alt text — what to check.** Quality is high (29/30 and 16/16 correct on two
books' spot checks, including reading a five-phase pentagram diagram and
identifying a Chinese character), but the model **misjudges *kind***: it will
write confident alt text for a blank scanned page or a publisher logo that
should have been dropped instead. On one 104-image workbook **69 of 104
classifications were wrong**, all in that direction. The script gives it an
explicit way out — `DECORATIVE` (→ `images/unused/`) and `TEXT: <words>` (→
recover the words as a heading, then drop the image, see "Decorative
chapter-divider pages") — but still open every image you ship an alt for. Alt
text drafted by *any* agent can describe the wrong artwork: 5 of 14 were wrong
in one German book, two of them swapped with each other.

**Deduplicate the images before you spend anything on them.** Two extraction
patterns waste calls *and* produce contradictory output:
- **Repeated section-marker icons.** A workbook that prints a light bulb before
  every "For Discussion/Reflection", a figure before every "Exercise N" and a
  hat before every "For Next Time" yields 55 near-identical files. The model
  writes a fresh, fluent, slightly different sentence for each — and was
  **self-inconsistent on byte-identical images**, calling 7 of 16 copies
  DECORATIVE and inventing content alt for the other 9. Hash (or perceptually
  hash) the files first, classify each cluster once, and check the icon→heading
  mapping is 1:1 before dropping the lot as ornament.
- **A cartoon strip extracted twice**: once as the whole four-panel strip and
  again as one file per panel, with *all* of them referenced in the markdown.
  Keep the whole strip, drop the crops. Elsewhere in the same book the strips
  were split into panels with **no** whole-strip file, so check per occurrence.

**Proofreading — ask for a diff, never for corrected text.** The JSON
`bad`/`good`/`why` shape means the model cannot silently paraphrase the author
and every suggestion is checkable in context. Prompted for precision over
recall it returned 18 suggestions on a 452-page scan and all 18 were correct —
recall is the trade, so pair it with the deterministic vocabulary glue/split
scan, which finds a disjoint set. Verify every entry in context, save the
survivors, then `deepseek_proof.py finalize` merges them into non-overlapping,
uniquely-locatable, idempotent windows for `clean.py` to `str.replace`.

Two false-positive classes are worth culling wholesale, and the distinction
matters: **hyphen → en/em dash** is typography, not damage; the
**`non-`/`pre-`/`post-` prefix compounds** are valid spellings (`nonlinear` is a
word) and the hyphenated form is house style. But do **not** cull `self-`/`well-`
the same way — `selfregulation` is not a word in any variety. State that
distinction explicitly when you brief an agent on this pass.

**On a re-OCR'd scan, check each finding against the second engine before
the image.** On a 393-page olmOCR text (92 calls, **$0.35 actual** against a
dry-run estimate of $0.64–1.28 — the estimate runs 2–4× high), DeepSeek
returned 24 findings: 7 the image adjudication had already fixed, **4 new real
ones** (two split italic markers, a glued `boxcoupling`, `Johan- na`), and
**13 that were printed exactly so** ("flax cerebri", "rather that
information", "sheet lightening", "caused by of disease"). A finding whose
`bad` form Vision also reads is almost certainly the author's; confirm on the
image and keep it.

## Parallel subagents — what to farm out

Three passes read the **untouched source** and write **separate artifact
files**, so they have no shared state and can run at once while you build
`clean.py`:

1. **Alt text** — run `deepseek_alt.py`, then open every kept image and check
   the sentence against it; return `alt_text.json` plus a DECORATIVE/TEXT list.
2. **Proofreading** — run `deepseek_proof.py run`, verify each finding in
   context, run `finalize`; return `proof_fixes.json`.
3. **Table / two-column-scramble repair** — render the printed pages with
   pypdfium2 and retype; return `POST_TABLE` replacement pairs.

4. **Metadata research** — publisher/library records for the blurb, subject
   headings, print ISBN, edition year; return a drafted `dc:description` (with
   the URLs it came from) plus `dc:subject`/`dc:publisher`/`dc:date`. Tell the
   agent to paraphrase, never paste, and to report "not found" rather than
   fill the gap from the title — an invented blurb is the one failure mode
   here, and it is invisible in the finished EPUB.

On a big book add a fifth for **endnote reconstruction** (splitting 164
endnotes across four agents with one shared written brief worked). Anything
that edits `clean.py` or the chapter files is *not* independent — keep it.

For a book re-OCR'd with the local toolchain, these CPU-only passes read
only the page renders and `vision300.jsonl`, so they start as soon as the
Vision pass is done and finish long before olmOCR does (tell every agent not to
touch the GPU and to keep ≤ 6 worker processes):

5. **Cover + metadata** — web search for the largest real cover, viewed before
   use (see "Covers"), plus the metadata research above. ~2 min.
6. **Index rebuild from Vision geometry** — columns split by x, indent levels
   from the measured left ink edge, wrapped page lists merged, every page
   number a `[N](#pN)` link, checked column by column on the image and against
   ascending order. 449 entries / 1402 links and 286 entries / 4832 links on
   two books, ~5–7 min each; `build_front.py` rewrites `#pN` to the chapter
   file that holds the span.
7. **Italics / bold detection** — reuse the scripts from a previous book, but
   re-measure the font's tilt and stroke-width clusters (see "Italics and bold
   from the scan"). 15–95 s of CPU per book plus verification sheets.
8. **Cross-engine adjudication** (after olmOCR) — the `disagreements.json`
   list, one crop per entry, `{old,new,file}` fixes unique per file. 191
   entries in ~3.5 min.

Rules learned the hard way:

- **Put only verified examples in the brief.** One brief contained a wrong
  example; an agent caught and corrected it, which is the good outcome, but
  the other three could as easily have copied it.
- **Give each agent a uniquely-named scratch file.** Agents sharing
  `/tmp/<generic-name>.py` overwrote each other mid-run.
- **Tell them to render the page, not to trust a glyph table.** Every
  reconstruction claim in this skill is verifiable against the PDF image, and
  that is the only ground truth for scrambles, dingbats and OCR'd superscripts.
- **The returned artifact is a proposal, not a commit.** Spot-check it yourself
  before folding it into `clean.py` — an agent's report is not evidence.
- **Do not edit an agent's deliverable until its completion notification
  arrives.** A half-written `*.json` in the work dir does not mean the agent is
  finished: one rewrote `proof_verified.json` after a self-check *and* re-ran
  its finalize step, silently reinstating an entry that had already been
  removed. The overlap only surfaced because `clean.py` warns on every anchor
  it cannot find.
- **Expect the passes to overlap and make `clean.py` tolerant of it.** The
  table-repair agent rewrites whole blocks and legitimately swallows individual
  proofreading windows inside them (18 of 58 here), and hand-written SPECIALs
  duplicate what an agent already fixed. Treat "anchor not found, but the
  intended text is already present" as *superseded*, print it, and only fail on
  a genuine ambiguity — otherwise the warning list is noise and you stop reading
  it. When two passes fix the same span *differently*, keep the one with the
  better structure and delete the other entry rather than reordering the passes.

## Caveat — always do a human review pass

The mechanical transforms and the lower→Upper map are reliable. The
**all-lowercase** glues cannot be found exhaustively by regex (a script can't
know `denfolgenden` needs a space but `durcheinanderbringen` does not). After
`clean.py`, skim the prose (especially dense case-study / quotation sections) and
fix stragglers by hand. Tell the user this limit; don't over-claim completeness.

**This pass is not optional ceremony, and a green epubcheck is not evidence it
can be skipped.** The worst artifact in this skill — two-column interleave
scrambling (see its section) — produces a book that validates 0 errors / 0
warnings, passes every audit heuristic, and is unreadable in two places. It was
found only by reading. Budget the skim even when everything else is green, and
read every table cell.

For **English** books, the audit's "long all-lowercase tokens 12–20" list is
much noisier signal-to-noise than for German: English doesn't glue by
compounding, so the list is mostly ordinary long words (`accomplishing`,
`characteristically`, …), not glue candidates. Skim it anyway — it does
occasionally surface a real hyphen-drop (`wellintegrated`, `wifeswapping`) —
but expect mostly false positives, unlike the German case where the list is a
reliable compounding signal.

**The skim and the PDF text-layer diff cover disjoint failures — do both.** The
diff is exhaustive about *what is missing or moved* and blind to *what is
wrong*, because it compares against the same source pdf2epub read: an interleave
scramble, a mojibake dingbat and the book's own typos all survive it untouched.
The skim is the opposite. Neither substitutes for the other, and on a
born-digital book the diff is the cheaper of the two to run first — it turns a
vague "read the whole book" into a short list of places to look.

**Don't "fix" the author.** Before correcting any odd word, grep it in the PDF
text layer: if it's there verbatim, it is the publisher's text, not extraction
damage. One book yielded `might a well`, `contruct`, `recieve`, `occured` and
two different misspellings of the book's own title, all genuinely printed. Leave
them; silently editing the source text is a change the reader can never detect
or undo.

## Scrub the EPUB of build-machine and toolchain traces

The finished EPUB should carry the *book's* metadata and nothing about who
built it or with what. mark2epub itself writes no user identity, but four
things leak anyway, and all four are fixed after the build by
`scrub_epub.py <epub>` (bundled in this skill dir):

- **Zip entry timestamps.** Every entry carries the local build date/time.
  Rewrite the archive with a fixed timestamp (`1980-01-01`, the zip epoch) and
  keep `mimetype` first and **stored uncompressed** — that is an EPUB
  requirement, and a naive rezip breaks it (epubcheck PKG-006/PKG-007).
- **`dcterms:modified`.** Required by EPUB 3, so it cannot be dropped; set it to
  a coarse value (the publication year's `-01-01T00:00:00Z`) instead of the
  build minute.
- **`dc:identifier`.** mark2epub's default is `id-<build timestamp>` and
  pdf2epub seeds `id-<the source filename>`, which is usually the user's own
  file naming. Set it to the print ISBN (`isbn-…`) — that is also what
  `dc:source` wants.
- **Image EXIF.** Images extracted by pdf2epub normally have none, but a cover
  you rendered or edited yourself can carry software tags and timestamps.
  Re-save every image without EXIF before building.

Then **grep the finished container** for anything left: the username, `/Users/`
or `/home/`, the hostname, `claude`, `anthropic`, `pdf2epub`, `mark2epub`, and
the original PDF's filename. `scrub_epub.py --check` does exactly that and
exits non-zero on a hit. Do this on every book, not only when asked: a stray
absolute path in an `href` or a leftover `dc:publisher: PDF2EPUB` is the kind
of thing nobody notices until the file is somewhere else.

Also check what is *next to* the EPUB if you hand over the folder: `clean.py`,
`work/`, `pdf2epub-source/` and `.claude/` are build scaffolding, not part of
the book. They are worth keeping for reproducibility — just don't ship them.

## epubcheck results — what's benign vs. what to fix

Not a defect at all: **PKG-021 "corrupt image" on every JPEG** when epubcheck
runs inside the Claude Code Bash sandbox — rerun it unsandboxed (see
"epubcheck inside the sandbox").

A real one with a non-obvious cause: **RSC-012 "fragment identifier is not
defined" on dozens of nav links into a kept printed-Contents file** — its
`##` lines (with links and page numbers in them) were nested into the EPUB
TOC by mark2epub. Set the chapter lines of a kept printed Contents as bold
paragraphs, not headings.

Fix in the **markdown** (not the tool):
- **RSC-016 FATAL** `<br>` must be closed → normalise to `<br/>` (template does
  this). Watch for the **RSC-012** cascade in the same file (footnote-ref
  fragments) — it clears once the FATAL is gone.
- **missing-resource** → a `![](…)` ref to an image you moved to `images/unused/`;
  delete the ref (or move the image back).

Fix in **description.json**:
- **PKG-010** (spaces in internal filenames) → rename the chapter files to
  ASCII slugs and carry the readable label in the chapter's `"title"` field.
  A clean build is **0 errors, 0 warnings**.

Older mark2epub copies (check the source if epubcheck disagrees with this
list): mis-tagged `.jpeg` as `image/jpg` (*error*), omitted chapter `<title>`
(RSC-017), hardcoded `lang="en"`, no per-chapter `"title"`, no landmarks/a11y
metadata, and no auto `properties="mathml"` (→ **OPF-014** on stray `$…$`).
The current copy at the path above fixes all of these.
