#!/usr/bin/env bash
# Build an EPUB from cleaned markdown with mark2epub, non-interactively, then
# validate with epubcheck if available.
#
# Usage:  bash build.sh [work_dir] [out.epub]
# Env:    MARK2EPUB=/path/to/mark2epub.py
#         PDF2EPUB=/path/to/pdf2epub/checkout
#         (without either, the usual checkout locations are probed, see below)
#
# Uses mark2epub --yes (non-interactive: description.json taken as-is). For
# older mark2epub copies without --yes, pipe blank lines + 'n's instead.
set -euo pipefail

DIR="${1:-$PWD}"
OUT="${2:-$DIR/$(basename "$DIR").epub}"
if [[ -z "${MARK2EPUB:-}" ]]; then
  # Probe the usual places for a pdf2epub checkout; $PDF2EPUB wins.
  for cand in "${PDF2EPUB:-}/modules/mark2epub.py" \
              "$HOME/projects/pdf2epub/modules/mark2epub.py" \
              "$HOME/src/pdf2epub/modules/mark2epub.py" \
              "$HOME/pdf2epub/modules/mark2epub.py"; do
    # plain `if`, not `[[ ]] && …`: a failing AND-list trips `set -e`
    if [[ -f "$cand" ]]; then MARK2EPUB="$cand"; break; fi
  done
fi

if [[ -z "${MARK2EPUB:-}" || ! -f "$MARK2EPUB" ]]; then
  echo "mark2epub not found — set \$MARK2EPUB=/path/to/modules/mark2epub.py" \
       "or \$PDF2EPUB=/path/to/pdf2epub checkout" >&2
  exit 1
fi

python3 "$MARK2EPUB" --yes "$DIR" "$OUT"

echo
if command -v epubcheck >/dev/null 2>&1; then
  epubcheck "$OUT" || true              # show warnings/errors without aborting
else
  echo "epubcheck not installed — skipping validation"
fi

# Accessibility check with DAISY Ace, if installed (npm i -g @daisy/ace)
if command -v ace >/dev/null 2>&1; then
  ace -f -s -o "${OUT%.epub}-ace-report" "$OUT" || true
fi
