"""أدوات مساعدة عامة: تنفيذ الأوامر، تنسيق الوقت، تسجيل الأحداث."""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Sequence

log = logging.getLogger("vvvs")


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def which_or_die(binary: str) -> str:
    """يتحقق من وجود ثنائي خارجي ويُرجع مساره الكامل."""
    path = shutil.which(binary)
    if not path:
        sys.stderr.write(
            f"[vvvs] خطأ: لم يتم العثور على «{binary}». يرجى تثبيته أولاً.\n"
        )
        raise SystemExit(2)
    return path


def run(cmd: Sequence[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    """تشغيل أمر فرعي مع تسجيله."""
    log.debug("$ %s", " ".join(map(str, cmd)))
    result = subprocess.run(
        list(map(str, cmd)),
        check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
    )
    if check and result.returncode != 0:
        if capture:
            sys.stderr.write(result.stderr or "")
        raise subprocess.CalledProcessError(
            result.returncode, cmd, result.stdout, result.stderr
        )
    return result


def fmt_ts(seconds: float) -> str:
    """تحويل ثوانٍ إلى HH:MM:SS.mmm"""
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds - (h * 3600 + m * 60)
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def humanize_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.2f}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{int(m)}m {s:.1f}s"
    h, m = divmod(m, 60)
    return f"{int(h)}h {int(m)}m {s:.0f}s"


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
