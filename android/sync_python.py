"""Chép mã Python vào project Android (Chaquopy) trước khi build APK.

Chạy: python android/sync_python.py
Sau đó build: cd android && gradlew.bat assembleDebug
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "android" / "app" / "src" / "main" / "python"

SKIP_DIRS = {"__pycache__", "data", ".pytest_cache", ".git"}
SKIP_FILES = {"ios_config.json", ".env"}


def copy_dir(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        source,
        target,
        ignore=shutil.ignore_patterns(*SKIP_DIRS, *SKIP_FILES),
    )


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "ios_server.py", TARGET / "ios_server.py")
    copy_dir(ROOT / "app", TARGET / "app")
    # Trên Android, thư mục gốc Python nằm trên sys.path nên đặt `zk` ngay gốc
    # để `import zk` hoạt động (iOS dùng vendor/ qua sys.path).
    zk_target = TARGET / "zk"
    if zk_target.exists():
        shutil.rmtree(zk_target)
    shutil.copytree(
        ROOT / "vendor" / "zk",
        zk_target,
        ignore=shutil.ignore_patterns(*SKIP_DIRS, *SKIP_FILES),
    )
    print(f"Đã chép mã Python vào {TARGET}")


if __name__ == "__main__":
    main()
