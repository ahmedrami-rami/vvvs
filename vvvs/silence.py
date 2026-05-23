"""كشف لقطات الصمت في الفيديو باستخدام فلتر FFmpeg silencedetect."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List

from .utils import log, run, which_or_die


@dataclass
class SilenceRange:
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


_RE_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_RE_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")


def detect_silence(
    video: Path,
    *,
    noise_db: float = -30.0,
    min_silence: float = 0.5,
    duration: float | None = None,
) -> List[SilenceRange]:
    """يُعيد قائمة بفترات الصمت [start,end] بالثواني.

    Args:
        video: مسار الفيديو.
        noise_db: حد الضوضاء بالديسيبل (مثل -30 dB). أي صوت أقل من هذا يُعتبر صمتاً.
        min_silence: أقصر مدة (بالثواني) لاعتبار اللقطة صمتاً.
        duration: مدة الفيديو الكاملة (لإغلاق آخر فترة صمت إن لم ينتهِ silencedetect عندها).
    """
    ffmpeg = which_or_die("ffmpeg")
    filt = f"silencedetect=noise={noise_db}dB:d={min_silence}"
    cmd = [
        ffmpeg,
        "-nostats",
        "-hide_banner",
        "-i", str(video),
        "-vn",  # تجاهل الفيديو لتسريع المرور
        "-af", filt,
        "-f", "null",
        "-",
    ]
    log.info("كشف الصمت (noise=%.1fdB, min=%.2fs)…", noise_db, min_silence)
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    # silencedetect يكتب إلى stderr
    stderr = res.stderr or ""

    ranges: List[SilenceRange] = []
    cur_start: float | None = None
    for line in stderr.splitlines():
        if "silence_start" in line:
            m = _RE_START.search(line)
            if m:
                cur_start = max(0.0, float(m.group(1)))
        elif "silence_end" in line:
            m = _RE_END.search(line)
            if m:
                end = float(m.group(1))
                start = cur_start if cur_start is not None else max(0.0, end - float(m.group(2)))
                ranges.append(SilenceRange(start=start, end=end))
                cur_start = None

    # حالة: silence_start بدون silence_end (الصمت يمتد حتى نهاية الفيديو)
    if cur_start is not None and duration is not None and duration > cur_start:
        ranges.append(SilenceRange(start=cur_start, end=duration))

    log.info("تم العثور على %d فترة صمت", len(ranges))
    return ranges
