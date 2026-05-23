"""كشف الكلام المكرر (إعادات/محاولات) عبر تفريغ نصي بـ faster-whisper.

المنطق:
    - تفريغ الفيديو إلى مقاطع كلام (segments) بطوابع زمنية.
    - تطبيع نص كل مقطع.
    - عند العثور على مقاطع متتالية ذات نص متشابه (تطابق غامض > عتبة)،
      نعتبرها إعادات ونحتفظ بآخر محاولة (الأنظف عادةً) ونطلب قص ما قبلها.

هذه الوحدة اختيارية: إن لم تكن faster-whisper مثبَّتة، تُعيد قائمة فارغة.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Tuple

from .utils import log


@dataclass
class SpeechSegment:
    start: float
    end: float
    text: str


_NORM_RE = re.compile(r"[^\w\s]+", re.UNICODE)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = _NORM_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def transcribe(
    video: Path,
    *,
    model_name: str = "small",
    language: str | None = None,
    device: str = "cpu",
    compute_type: str = "int8",
) -> List[SpeechSegment]:
    """ينفّذ التفريغ النصي. يُعيد قائمة فارغة إن لم تكن المكتبة متاحة."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        log.warning(
            "faster-whisper غير مثبَّتة؛ تخطي كشف الكلام المكرر. "
            "ثبّتها بـ:  pip install faster-whisper"
        )
        return []

    log.info("تحميل نموذج Whisper '%s' (%s, %s)…", model_name, device, compute_type)
    model = WhisperModel(model_name, device=device, compute_type=compute_type)

    log.info("تفريغ الصوت إلى نص…")
    segments_iter, info = model.transcribe(
        str(video),
        language=language,
        vad_filter=True,
        beam_size=1,
    )
    segments: List[SpeechSegment] = []
    for s in segments_iter:
        segments.append(SpeechSegment(start=float(s.start), end=float(s.end), text=s.text or ""))
    log.info("تم تفريغ %d مقطع كلامي (لغة=%s)", len(segments), getattr(info, "language", "?"))
    return segments


def find_repetitions(
    segments: List[SpeechSegment],
    *,
    similarity_threshold: float = 0.82,
    max_gap: float = 2.0,
    min_words: int = 2,
) -> List[Tuple[float, float]]:
    """يجد فترات الإعادات/الكلام المكرر ويعيد قائمة (start, end) لقصها.

    عند تطابق مقطع B مع مقطع سابق A بدرجة عالية وقريب زمنياً، نقص A
    (نحتفظ بـ B الأحدث الذي يكون عادةً أكثر سلاسة).
    """
    cuts: List[Tuple[float, float]] = []
    if len(segments) < 2:
        return cuts

    norms = [_normalize(s.text) for s in segments]

    n = len(segments)
    cut_idx: set[int] = set()
    for i in range(n):
        if i in cut_idx:
            continue
        if len(norms[i].split()) < min_words:
            continue
        # نبحث في المقاطع التالية القريبة زمنياً
        j = i + 1
        while j < n and (segments[j].start - segments[i].end) <= max_gap:
            if j in cut_idx:
                j += 1
                continue
            if len(norms[j].split()) >= min_words:
                sim = _similarity(norms[i], norms[j])
                if sim >= similarity_threshold:
                    # نحتفظ بـ j الأحدث ونقص i
                    cut_idx.add(i)
                    break
            j += 1

    for i in sorted(cut_idx):
        cuts.append((segments[i].start, segments[i].end))

    if cuts:
        log.info("اكتُشف %d مقطع مُكرَّر سيتم قصه", len(cuts))
    else:
        log.info("لم يتم اكتشاف كلام مكرر")
    return cuts
