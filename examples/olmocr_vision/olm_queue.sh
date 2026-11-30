#!/bin/bash
# Sequential olmOCR (mlx-vlm) queue: one ~9 GB model instance at a time
# (a second instance on a 24 GB Mac swaps). Resumable per page.
#
#   olm_queue.sh WORKDIR BOOK [BOOK ...]
#
# Expects WORKDIR/ocr_<BOOK>/pages/p-NNN.jpg (300 dpi renders) and writes
# WORKDIR/ocr_<BOOK>/olmocr.jsonl + olmocr.log. Waits while another image_ocr.py
# run is active. Must run outside the Claude Code Bash sandbox (Metal).
set -u
WORK="$1"; shift
S="${IMAGE_OCR:-$HOME/.claude/skills/image-ocr/scripts/image_ocr.py}"
cd "$WORK" || exit 1
while pgrep -f "image_ocr.py pages/p-" >/dev/null; do sleep 60; done
for B in "$@"; do
  ( cd "ocr_$B" || exit 1
    ls pages/p-*.jpg > olm_pages.txt          # edit to drop blank/duplicate pages
    caffeinate -i python3 "$S" $(cat olm_pages.txt) -f jsonl -o olmocr.jsonl --resume > olmocr.log 2>&1
    echo "$B rc=$? lines=$(wc -l < olmocr.jsonl) errors=$(grep -c ERROR olmocr.log) $(date +%T)" )
done
