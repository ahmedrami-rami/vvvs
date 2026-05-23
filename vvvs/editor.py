"""قص ودمج المقاطع المحتفظ بها مع انتقالات سلسة، مع الحفاظ على الجودة الأصلية.

الاستراتيجية:
    1) لكل مقطع keep، نُنشئ زوج (video, audio) عبر trim/atrim + setpts/asetpts.
    2) نطبّق fade صغير (افتراضياً 40ms) على بداية ونهاية كل مقطع لتنعيم الانتقال
       (يمنع النقرات/الأصوات المفاجئة).
    3) نستخدم concat filter لدمج جميع المقاطع في دفقَين خرجَين v/a.
    4) نُرمّز بنفس codec الأصلي وبجودة CRF عالية + bitrate من الفيديو الأصلي
       للحفاظ على الجودة المرئية والصوتية.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .probe import MediaInfo
from .segments import KeepSegment
from .utils import ensure_parent, log, run, which_or_die

# تخطيط codec المصدر -> codec الإنتاج
_VCODEC_MAP = {
    "h264": "libx264",
    "avc1": "libx264",
    "hevc": "libx265",
    "h265": "libx265",
    "vp9": "libvpx-vp9",
    "vp8": "libvpx",
    "av1": "libaom-av1",
    "mpeg4": "mpeg4",
}

_ACODEC_MAP = {
    "aac": "aac",
    "mp3": "libmp3lame",
    "opus": "libopus",
    "vorbis": "libvorbis",
    "ac3": "ac3",
    "flac": "flac",
    "pcm_s16le": "pcm_s16le",
}


def _pick_video_encoder(src_codec: str) -> str:
    return _VCODEC_MAP.get(src_codec.lower(), "libx264")


def _pick_audio_encoder(src_codec: str) -> str:
    return _ACODEC_MAP.get(src_codec.lower(), "aac")


def _build_filter_complex(
    keeps: List[KeepSegment],
    *,
    has_audio: bool,
    fade: float,
) -> str:
    """يبني سلسلة filter_complex:
       - trim/atrim لكل مقطع
       - fade in/out قصير على الحواف
       - concat لدمج المقاطع
    """
    parts: List[str] = []
    v_labels: List[str] = []
    a_labels: List[str] = []

    for i, k in enumerate(keeps):
        dur = max(0.001, k.duration)
        # حماية: fade لا يتجاوز نصف المقطع
        f = min(fade, dur / 3.0)

        v_in = f"[0:v]"
        v_chain = (
            f"{v_in}trim=start={k.start:.6f}:end={k.end:.6f},"
            f"setpts=PTS-STARTPTS"
        )
        if f > 0:
            v_chain += (
                f",fade=t=in:st=0:d={f:.4f},"
                f"fade=t=out:st={(dur - f):.4f}:d={f:.4f}"
            )
        v_label = f"v{i}"
        parts.append(f"{v_chain}[{v_label}]")
        v_labels.append(v_label)

        if has_audio:
            a_in = f"[0:a]"
            a_chain = (
                f"{a_in}atrim=start={k.start:.6f}:end={k.end:.6f},"
                f"asetpts=PTS-STARTPTS"
            )
            if f > 0:
                a_chain += (
                    f",afade=t=in:st=0:d={f:.4f},"
                    f"afade=t=out:st={(dur - f):.4f}:d={f:.4f}"
                )
            a_label = f"a{i}"
            parts.append(f"{a_chain}[{a_label}]")
            a_labels.append(a_label)

    # concat
    if has_audio:
        concat_inputs = "".join(f"[{v}][{a}]" for v, a in zip(v_labels, a_labels))
        concat = f"{concat_inputs}concat=n={len(keeps)}:v=1:a=1[vout][aout]"
    else:
        concat_inputs = "".join(f"[{v}]" for v in v_labels)
        concat = f"{concat_inputs}concat=n={len(keeps)}:v=1:a=0[vout]"

    parts.append(concat)
    return ";".join(parts)


def render(
    info: MediaInfo,
    keeps: List[KeepSegment],
    output: Path,
    *,
    fade: float = 0.04,
    crf: int = 18,
    preset: str = "medium",
    audio_bitrate: Optional[str] = None,
    overwrite: bool = True,
) -> None:
    """ينفّذ القص والدمج وكتابة الفيديو الناتج.

    Args:
        info: معلومات الفيديو الأصلي (لاختيار codec/bitrate مطابق).
        keeps: المقاطع المُحتفَظ بها.
        output: مسار الإخراج.
        fade: مدة الـ fade على حواف كل مقطع (ثوانٍ). يجعل الانتقال سلساً.
        crf: جودة الترميز للفيديو (أقل = أفضل، 18 ≈ بصرياً بدون فقد).
        preset: سرعة/كفاءة الضغط لـ x264/x265.
        audio_bitrate: مثل "192k". إن لم يُمرَّر، نستخدم البت ريت الأصلي.
    """
    if not keeps:
        raise ValueError("لا توجد مقاطع للحفاظ عليها — كل الفيديو صمت!")

    ensure_parent(output)
    ffmpeg = which_or_die("ffmpeg")

    has_audio = info.has_audio
    filter_complex = _build_filter_complex(keeps, has_audio=has_audio, fade=fade)

    v_enc = _pick_video_encoder(info.video.codec)
    cmd: List[str] = [
        ffmpeg,
        "-hide_banner",
        "-y" if overwrite else "-n",
        "-i", str(info.path),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
    ]

    if has_audio:
        cmd += ["-map", "[aout]"]

    # إعدادات الفيديو
    cmd += ["-c:v", v_enc]
    if v_enc in ("libx264", "libx265"):
        cmd += ["-preset", preset, "-crf", str(crf)]
        # الحفاظ على pixel format
        cmd += ["-pix_fmt", info.pix_fmt or "yuv420p"]
        if info.fps and info.fps > 0:
            cmd += ["-r", f"{info.fps:.5f}".rstrip("0").rstrip(".")]
    elif v_enc == "libvpx-vp9":
        cmd += ["-b:v", "0", "-crf", str(crf), "-row-mt", "1"]
    elif v_enc == "libaom-av1":
        cmd += ["-crf", str(crf), "-b:v", "0"]
    else:
        # ترميز عام
        if info.video.bitrate:
            cmd += ["-b:v", str(info.video.bitrate)]

    # إعدادات الصوت
    if has_audio:
        a_enc = _pick_audio_encoder(info.audio.codec)  # type: ignore[union-attr]
        cmd += ["-c:a", a_enc]
        if audio_bitrate:
            cmd += ["-b:a", audio_bitrate]
        elif info.audio and info.audio.bitrate:
            cmd += ["-b:a", str(info.audio.bitrate)]
        else:
            cmd += ["-b:a", "192k"]
        sr = info.audio.extra.get("sample_rate") if info.audio else None  # type: ignore[union-attr]
        if sr:
            cmd += ["-ar", str(sr)]
        ch = info.audio.extra.get("channels") if info.audio else None  # type: ignore[union-attr]
        if ch:
            cmd += ["-ac", str(ch)]

    # metadata: نضع علامة أن الفيديو حُرِّر
    cmd += [
        "-movflags", "+faststart",
        "-metadata", "comment=edited by vvvs",
        str(output),
    ]

    log.info("ترميز الإخراج (%s, crf=%d, preset=%s)…", v_enc, crf, preset)
    run(cmd)
    log.info("تم الحفظ: %s", output)
