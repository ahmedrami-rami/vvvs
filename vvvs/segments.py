"""حساب المقاطع المُحتفَظ بها بناءً على فترات الصمت/التكرار."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Tuple

from .silence import SilenceRange


@dataclass
class KeepSegment:
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _merge_overlaps(ranges: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """دمج الفترات المتداخلة."""
    if not ranges:
        return []
    ranges = sorted(ranges, key=lambda r: r[0])
    merged: List[Tuple[float, float]] = [ranges[0]]
    for start, end in ranges[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def compute_keep_segments(
    total_duration: float,
    silences: Iterable[SilenceRange],
    *,
    extra_cuts: Iterable[Tuple[float, float]] = (),
    padding: float = 0.08,
    min_keep: float = 0.15,
) -> List[KeepSegment]:
    """يحسب المقاطع المُحتفَظ بها بطرح فترات الصمت/التكرار من المدة الكاملة.

    Args:
        total_duration: المدة الإجمالية للفيديو بالثواني.
        silences: فترات الصمت المكتشفة.
        extra_cuts: فترات إضافية للقص (مثل الكلام المكرر).
        padding: هامش (ثوانٍ) يُترَك حول كل قص لتجنب قطع المقاطع الصوتية فجأة.
        min_keep: أقصر مدة (ثوانٍ) للمقطع المُحتفَظ به (يُهمَل ما هو أقصر).
    """
    cuts: List[Tuple[float, float]] = []
    for s in silences:
        a = max(0.0, s.start + padding)
        b = max(a, s.end - padding)
        if b > a:
            cuts.append((a, b))
    for a, b in extra_cuts:
        a = max(0.0, float(a))
        b = max(a, float(b))
        if b > a:
            cuts.append((a, b))

    cuts = _merge_overlaps(cuts)

    keeps: List[KeepSegment] = []
    cursor = 0.0
    for a, b in cuts:
        if a > cursor:
            keeps.append(KeepSegment(start=cursor, end=min(a, total_duration)))
        cursor = max(cursor, b)
    if cursor < total_duration:
        keeps.append(KeepSegment(start=cursor, end=total_duration))

    # إسقاط المقاطع القصيرة جداً
    keeps = [k for k in keeps if k.duration >= min_keep]
    return keeps
