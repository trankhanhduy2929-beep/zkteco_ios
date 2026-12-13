"""Kiểm thử dùng lại kết nối lệnh tới máy chấm công và khoá phiên giờ tạm."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest

from app import main as app_main
from app.config import settings
from app.device import DeviceError, ZKDevice, device


class FakeZK:
    """Giả lập pyzk: mỗi lần connect() tạo một 'kết nối' đếm được."""

    def __init__(self, counters: dict[str, Any]) -> None:
        self.counters = counters

    def connect(self) -> "FakeZK":
        self.counters["connects"] += 1
        return self

    def disconnect(self) -> None:
        self.counters["disconnects"] += 1

    def set_time(self, value: datetime) -> bool:
        if self.counters.get("fail_next"):
            self.counters["fail_next"] = False
            raise RuntimeError("mất kết nối giữa chừng")
        self.counters["set_times"].append(value)
        return True

    def get_time(self) -> datetime:
        return datetime(2026, 12, 13, 8, 0, 0)


@pytest.fixture()
def fake_zk(monkeypatch):
    counters: dict[str, Any] = {"connects": 0, "disconnects": 0, "set_times": [], "fail_next": False}
    original_ip = settings.zk_ip
    with device._lock:
        device._drop_command_connection_locked()
    monkeypatch.setattr(
        ZKDevice, "_zk_client", staticmethod(lambda **_kw: FakeZK(counters))
    )
    yield counters
    with device._lock:
        device._drop_command_connection_locked()
    object.__setattr__(settings, "zk_ip", original_ip)


def test_set_time_reuses_open_connection(fake_zk) -> None:
    first = datetime(2026, 12, 13, 9, 0, 0)
    second = datetime(2026, 12, 13, 10, 0, 0)
    device.set_time(first)
    device.set_time(second)
    assert fake_zk["connects"] == 1
    assert fake_zk["disconnects"] == 0
    assert fake_zk["set_times"] == [first, second]


def test_connection_dropped_after_error_then_reconnects(fake_zk) -> None:
    device.set_time(datetime(2026, 12, 13, 9, 0, 0))
    fake_zk["fail_next"] = True
    with pytest.raises(DeviceError):
        device.set_time(datetime(2026, 12, 13, 10, 0, 0))
    assert fake_zk["disconnects"] == 1
    device.set_time(datetime(2026, 12, 13, 11, 0, 0))
    assert fake_zk["connects"] == 2
    assert fake_zk["set_times"][-1] == datetime(2026, 12, 13, 11, 0, 0)


def test_set_ip_drops_cached_connection(fake_zk) -> None:
    device.set_time(datetime(2026, 12, 13, 9, 0, 0))
    device.set_ip("192.168.1.200")
    assert fake_zk["disconnects"] == 1
    device.set_time(datetime(2026, 12, 13, 10, 0, 0))
    assert fake_zk["connects"] == 2


def test_temporary_time_lock_works_across_event_loops() -> None:
    # Khoá của phiên giờ tạm phải dùng được ở event-loop khác loop lúc import
    # (Python 3.9 trên iSH từng văng "attached to a different loop").
    manager = app_main.TemporaryTimeManager()
    assert asyncio.run(manager.status()) == {"active": False}
    assert asyncio.run(manager.status()) == {"active": False}
