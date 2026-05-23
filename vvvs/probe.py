"""قراءة معلومات الفيديو الأصلي عبر ffprobe لإعادة استخدامها في الإخراج (للحفاظ على الجودة)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .utils import run, which_or_die


@dataclass
class StreamInfo:
    codec: str
    bitrate: Optional[int]  # bits/sec
    extra: dict


@dataclass
class MediaInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    pix_fmt: str
    video: StreamInfo
    audio: Optional[StreamInfo]
    container: str
    overall_bitrate: Optional[int]

    @property
    def has_audio(self) -> bool:
        return self.audio is not None


def _to_int(v) -> Optional[int]:
    try:
        return int(v) if v not in (None, "", "N/A") else None
    except (TypeError, ValueError):
        return None


def _parse_fps(rate: str) -> float:
    if not rate or rate == "0/0":
        return 0.0
    if "/" in rate:
        num, den = rate.split("/", 1)
        try:
            n, d = float(num), float(den)
            return n / d if d else 0.0
        except ValueError:
            return 0.0
    try:
        return float(rate)
    except ValueError:
        return 0.0


def probe(path: Path) -> MediaInfo:
    """يُعيد كائن MediaInfo يصف ملف الفيديو."""
    ffprobe = which_or_die("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = run(cmd, capture=True)
    data = json.loads(res.stdout)

    fmt = data.get("format", {})
    streams = data.get("streams", [])

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if v_stream is None:
        raise ValueError(f"لم يتم العثور على دفق فيديو في {path}")

    duration = float(fmt.get("duration", v_stream.get("duration", 0.0) or 0.0))
    fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate", "0/0"))

    video = StreamInfo(
        codec=v_stream.get("codec_name", "h264"),
        bitrate=_to_int(v_stream.get("bit_rate")),
        extra={
            "profile": v_stream.get("profile"),
            "level": v_stream.get("level"),
            "color_range": v_stream.get("color_range"),
            "color_space": v_stream.get("color_space"),
            "color_primaries": v_stream.get("color_primaries"),
            "color_transfer": v_stream.get("color_transfer"),
        },
    )

    audio: Optional[StreamInfo] = None
    if a_stream is not None:
        audio = StreamInfo(
            codec=a_stream.get("codec_name", "aac"),
            bitrate=_to_int(a_stream.get("bit_rate")),
            extra={
                "sample_rate": _to_int(a_stream.get("sample_rate")),
                "channels": _to_int(a_stream.get("channels")) or 2,
            },
        )

    return MediaInfo(
        path=path,
        duration=duration,
        width=_to_int(v_stream.get("width")) or 0,
        height=_to_int(v_stream.get("height")) or 0,
        fps=fps,
        pix_fmt=v_stream.get("pix_fmt", "yuv420p"),
        video=video,
        audio=audio,
        container=Path(path).suffix.lstrip(".") or "mp4",
        overall_bitrate=_to_int(fmt.get("bit_rate")),
    )
