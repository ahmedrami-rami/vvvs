#!/usr/bin/env bash
# مثال تجريبي على استخدام vvvs.
# الاستخدام:  bash examples/demo.sh INPUT.mp4

set -e
INPUT="${1:-input.mp4}"

echo "==> 1) فحص أولي (dry-run) لمعاينة المقاطع المُكتشفة"
python -m vvvs "$INPUT" --dry-run -v

echo
echo "==> 2) قص الصمت فقط (افتراضي)"
python -m vvvs "$INPUT" -o "${INPUT%.*}.silence-only.mp4"

echo
echo "==> 3) قص الصمت + الكلام المكرر (يتطلب faster-whisper)"
python -m vvvs "$INPUT" \
    --detect-repeats --language ar \
    -o "${INPUT%.*}.full.mp4"
