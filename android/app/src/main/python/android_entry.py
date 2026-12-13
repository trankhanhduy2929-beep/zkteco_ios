"""Điểm vào Python của app Android: chạy server Chấm Công tại localhost.

Chaquopy gọi main(home) một lần khi app mở. Dữ liệu (SQLite, ios_config.json)
được đặt trong thư mục riêng của app để không mất khi nâng cấp APK.
"""
from __future__ import annotations

import os
import sys


_STARTED = False


def main(home: str) -> None:
    global _STARTED
    if _STARTED:
        return
    _STARTED = True
    os.environ["APP_DATA_DIR"] = home
    os.environ["IOS_CONFIG_FILE"] = os.path.join(home, "ios_config.json")
    os.environ["IOS_HOST"] = "127.0.0.1"
    os.environ["IOS_PORT"] = "8765"
    os.environ.setdefault("APP_AUTH_DISABLED", "false")

    base = os.path.dirname(os.path.abspath(__file__))
    for path in (base, os.path.join(base, "vendor")):
        if path not in sys.path:
            sys.path.insert(0, path)

    import ios_server

    try:
        ios_server.main()
    except Exception:
        _STARTED = False
        raise
