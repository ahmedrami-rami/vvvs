"""واجهة سطر الأوامر:  vvvs INPUT [-o OUTPUT] [خيارات]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Tuple

from . import __version__
from .editor import render
from .probe import probe
from .repetition import find_repetitions, transcribe
from .segments import compute_keep_segments
from .silence import detect_silence
from .utils import humanize_duration, log, setup_logging


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vvvs",
        description=(
            "أداة مونتاج فيديو خفيفة: قص لقطات الصمت والكلام المكرر تلقائياً "
            "مع الحفاظ على الجودة الأصلية."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("input", type=Path, help="مسار ملف الفيديو المدخل")
    p.add_argument(
        "-o", "--output", type=Path, default=None,
        help="مسار الفيديو الناتج (افتراضياً: <name>.edited.<ext>)",
    )

    g_sil = p.add_argument_group("كشف الصمت")
    g_sil.add_argument(
        "--noise", type=float, default=-30.0, metavar="dB",
        help="حد ضوضاء الصمت بالديسيبل (الأعلى سالباً = أكثر تشدداً)",
    )
    g_sil.add_argument(
        "--min-silence", type=float, default=0.5, metavar="SEC",
        help="أقصر مدة (بالثواني) لاعتبار اللقطة صمتاً",
    )
    g_sil.add_argument(
        "--padding", type=float, default=0.08, metavar="SEC",
        help="هامش حول كل قطع لتجنب قطع الكلام (يتمدد المقطع المحفوظ)",
    )
    g_sil.add_argument(
        "--min-keep", type=float, default=0.15, metavar="SEC",
        help="إسقاط أي مقطع محفوظ أقصر من هذه المدة",
    )

    g_rep = p.add_argument_group("كشف الكلام المكرر (يتطلب faster-whisper)")
    g_rep.add_argument(
        "--detect-repeats", action="store_true",
        help="تفعيل قص الإعادات/المحاولات المكررة (يحتفظ بالمحاولة الأخيرة)",
    )
    g_rep.add_argument(
        "--whisper-model", default="small",
        help="اسم نموذج faster-whisper (tiny|base|small|medium|large-v3)",
    )
    g_rep.add_argument(
        "--language", default=None,
        help="لغة الكلام (مثل: ar, en). إن تُرك فارغاً يُكتشَف تلقائياً.",
    )
    g_rep.add_argument(
        "--similarity", type=float, default=0.82, metavar="0..1",
        help="عتبة التشابه لاعتبار مقطعَين إعادة لبعضهما",
    )
    g_rep.add_argument(
        "--max-gap", type=float, default=2.0, metavar="SEC",
        help="أقصى فجوة زمنية بين مقطعَين لمقارنتهما كإعادة",
    )

    g_enc = p.add_argument_group("جودة الإخراج")
    g_enc.add_argument(
        "--fade", type=float, default=0.04, metavar="SEC",
        help="مدة الـ fade على حواف كل مقطع لتنعيم الانتقال (0 لتعطيله)",
    )
    g_enc.add_argument(
        "--crf", type=int, default=18,
        help="جودة الفيديو (أقل = أعلى جودة، 18 ≈ بصرياً بدون فقد)",
    )
    g_enc.add_argument(
        "--preset", default="medium",
        help="سرعة/كفاءة x264/x265 (ultrafast..veryslow)",
    )
    g_enc.add_argument(
        "--audio-bitrate", default=None, metavar="BITRATE",
        help="بت ريت الصوت (مثل 192k). افتراضياً: نفس الأصلي.",
    )

    p.add_argument("--dry-run", action="store_true", help="تحليل فقط دون كتابة الإخراج")
    p.add_argument("-v", "--verbose", action="store_true", help="تسجيل تفصيلي")
    p.add_argument("-V", "--version", action="version", version=f"vvvs {__version__}")
    return p


def _default_output(inp: Path) -> Path:
    stem = inp.stem
    ext = inp.suffix or ".mp4"
    return inp.with_name(f"{stem}.edited{ext}")


def main(argv: List[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    setup_logging(verbose=args.verbose)

    if not args.input.exists():
        log.error("الملف غير موجود: %s", args.input)
        return 2

    output = args.output or _default_output(args.input)

    log.info("تحليل الفيديو: %s", args.input)
    info = probe(args.input)
    log.info(
        "المدة=%s | الدقة=%dx%d | %.2ffps | فيديو=%s | صوت=%s",
        humanize_duration(info.duration),
        info.width, info.height, info.fps,
        info.video.codec,
        info.audio.codec if info.audio else "—",
    )

    if not info.has_audio:
        log.error("الملف لا يحتوي على دفق صوتي؛ لا يمكن كشف الصمت.")
        return 3

    silences = detect_silence(
        args.input,
        noise_db=args.noise,
        min_silence=args.min_silence,
        duration=info.duration,
    )

    extra_cuts: List[Tuple[float, float]] = []
    if args.detect_repeats:
        segs = transcribe(
            args.input,
            model_name=args.whisper_model,
            language=args.language,
        )
        extra_cuts = find_repetitions(
            segs,
            similarity_threshold=args.similarity,
            max_gap=args.max_gap,
        )

    keeps = compute_keep_segments(
        info.duration,
        silences,
        extra_cuts=extra_cuts,
        padding=args.padding,
        min_keep=args.min_keep,
    )

    if not keeps:
        log.error("بعد القص لم يتبقَّ أي محتوى؛ راجع إعدادات الكشف.")
        return 4

    total_keep = sum(k.duration for k in keeps)
    saved = info.duration - total_keep
    pct = (saved / info.duration * 100) if info.duration > 0 else 0.0
    log.info(
        "%d مقطع محفوظ | المدة الجديدة=%s (وفّرنا %s ≈ %.1f%%)",
        len(keeps),
        humanize_duration(total_keep),
        humanize_duration(saved),
        pct,
    )
    if args.verbose:
        for i, k in enumerate(keeps, 1):
            log.debug("  [%d] %.3f → %.3f  (%.2fs)", i, k.start, k.end, k.duration)

    if args.dry_run:
        log.info("(--dry-run) لم يُكتَب أي ملف.")
        return 0

    try:
        render(
            info,
            keeps,
            output,
            fade=max(0.0, args.fade),
            crf=args.crf,
            preset=args.preset,
            audio_bitrate=args.audio_bitrate,
        )
    except Exception as e:  # noqa: BLE001
        log.exception("فشل الترميز: %s", e)
        return 5

    return 0


if __name__ == "__main__":
    sys.exit(main())
