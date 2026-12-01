"""fnmusic-ext 版本号管理.

版本号规则（语义化）：
- Bug 修复: +0.0.1
- 功能新增: +0.1.0
- 大版本重构: +1.0.0

版本号来自 manifest；安装后由 TRIM_APPVER / FNMUSIC_VERSION 传入。
"""
from __future__ import annotations

import os
from pathlib import Path

FALLBACK_VERSION = "0.0.0"


def _read_version_file(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "version":
            return value.strip()
    return ""


def get_version() -> str:
    """返回当前 fnmusic-ext 版本号。

    优先级: TRIM_APPVER > FNMUSIC_VERSION > 仓库 manifest > FALLBACK_VERSION
    """
    env_ver = (os.environ.get("TRIM_APPVER") or os.environ.get("FNMUSIC_VERSION") or "").strip()
    if env_ver:
        return env_ver.splitlines()[0].strip()
    candidates = (
        Path(__file__).resolve().parents[2] / "manifest",
        Path.cwd() / "manifest",
    )
    for cand in candidates:
        ver = _read_version_file(cand)
        if ver:
            return ver
    return FALLBACK_VERSION


__version__ = get_version()
