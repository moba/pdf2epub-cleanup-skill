# Cross-engine adjudication brief — part {K}

<!-- Template: copy per part, fill every {PLACEHOLDER}, delete the comments.
     One part per agent; xocr_words.py + adjudicate_crops.py --split N make the
     parts and sheets. -->

<!-- {BOOK}: one line - author, title, language, year, kind of text, e.g.
     "a 2016 English practitioner handbook with footnotes and photo captions".
     {BOOK_RULES}: footnote style, special characters, terms to keep, text
     rebuilt by hand that must not be "fixed". Every placeholder is one line,
     so a script can fill them with str.replace. -->
Book: {BOOK}.
Work dir: {WORKDIR}

The chapter files in {OUTDIR}/*.md were assembled from olmOCR (a vision-language
model). Apple Vision read the same pages. {PARTFILE} lists every word-level
disagreement between the two engines on pages {FIRST}–{LAST}:

    {"id", "page", "vision", "olm", "ctx", "lines", "bbox"}

  (`id` is the entry number on the sheets.)

- `vision` / `olm`: each engine's tokens (punctuation and markup stripped;
  empty = that engine has nothing there). `ctx`: olmOCR tokens before ⟨⟩ and
  after the hunk, to find the place in the chapter files.
- `page`: PDF page; the image is {PAGES_DIR}/p-NNN.jpg (300 dpi).
- `bbox`: where the hunk is on the page (normalised x0, y0, x1, y1, top-left).
- Sheets {SHEETS} in {SHEET_DIR} show each entry's crop with both readings in
  the caption (#id). Read those first; crop and upscale the page image
  yourself (PIL, into your own scratch dir {SCRATCH}) whenever a sheet crop is
  too small or cut off.

**Task:** decide every entry from the PAGE IMAGE — the image is the ground truth,
not either engine — and write fixes for the places where the chapter text
differs from the print.

Output (only these two files):

1. `{FIXES}` — JSON list of `{"file", "old", "new", "id", "why"}`:
   - `file`: basename in {OUTDIR}/ that holds the text (grep for `ctx`).
   - `old`: an exact substring of that file that occurs EXACTLY ONCE in it
     (check with Python `str.count`); short but unique — add neighbouring
     words. Copy markup inside the span verbatim (`[^N]`, `*italic*`,
     `**bold**`, curly quotes ’ “ ” „ » «, `<span …>` page breaks).
   - `new`: `old` with only the wrong characters changed to match the print.
   - Anchor on text, never on an image reference `![…](…)`: alt text is
     filled in later and changes it, so the fix would stop matching.
2. `{REPORT}` — counts (chapter text correct / fixed / unclear), one line per
   fix and per unclear or noteworthy case.

Rules:
- **Reproduce the print exactly**, including the author's spelling mistakes,
  old spellings and non-standard forms. olmOCR silently "corrects" printed
  words (an old spelling, an unusual name, a foreign term, a diacritic, the
  author's typo) — restore the print. Never modernise or correct the author.
- Most entries are Vision misreadings (Vision confuses f/t, rn/m, reads curly
  quotes and superscripts as letters, garbles display type and drop caps):
  the chapter text is right, no fix — just count them.
- **Vision-only text** (`olm` empty): if it is body, caption or note text the
  chapter file is missing, insert it with a fix anchored on neighbouring text.
  Labels inside figures/diagrams are expected to be missing (the figure is an
  image); running heads and page numbers are filtered on purpose: ignore them.
- **olmOCR-only text** (`vision` empty): usually Vision skipped a line — check
  it is printed. If the chapter text contains words that are not on the page
  (the model invented or repeated them), remove them with a fix.
- Reordered text (a whole line or phrase in a different place in the two
  engines) is checked line by line against the image.
- {BOOK_RULES}
- Do not edit {OUTDIR}/*.md or any other file directly (they are regenerated);
  do not run the assembler. Each `old` must be unique in its file as it stands.
