from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.device import DeviceError


def test_set_time_receives_only_datetime(
    client: TestClient, ingress_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_set_time(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(app_main.device, "set_time", fake_set_time)
    response = client.post(
        "/api/device/time",
        json={"value": "2026-08-09T10:20:30", "temporary": False},
        headers=ingress_headers,
    )
    assert response.status_code == 200
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert kwargs == {}
    assert len(args) == 1
    assert isinstance(args[0], datetime)
    assert args[0].isoformat(sep=" ", timespec="seconds") == "2026-08-09 10:20:30"


def test_temporary_restore_receives_only_datetime(
    client: TestClient, ingress_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_set_time(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(app_main.device, "set_time", fake_set_time)
    response = client.post(
        "/api/device/time",
        json={
            "value": "2026-08-09T10:20:30",
            "temporary": True,
            "restore_after_seconds": 3,
        },
        headers=ingress_headers,
    )
    assert response.status_code == 200
    assert client.post(
        "/api/device/time/temporary/restore", headers=ingress_headers
    ).status_code == 200
    assert len(calls) >= 2
    for args, kwargs in calls:
        assert kwargs == {}
        assert len(args) == 1
        assert isinstance(args[0], datetime)


def test_restart_receives_no_identity(
    client: TestClient, ingress_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_restart(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(app_main.device, "restart", fake_restart)
    response = client.post(
        "/api/device/restart",
        json={"confirmation": "KHOI DONG LAI"},
        headers=ingress_headers,
    )
    assert response.status_code == 204
    assert calls == [((), {})]


def test_device_time_rejects_non_datetime() -> None:
    with pytest.raises(DeviceError):
        app_main.device.set_time("2026-08-09T10:20:30")  # type: ignore[arg-type]

def test_temporary_session_exposes_server_clock(
    client: TestClient, ingress_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_main.device, "set_time", lambda *args, **kwargs: None)
    response = client.post(
        "/api/device/time",
        json={
            "value": "2026-08-09T10:20:30",
            "temporary": True,
            "restore_after_seconds": 3,
        },
        headers=ingress_headers,
    )
    assert response.status_code == 200
    session = response.json()["session"]
    assert datetime.fromisoformat(session["server_now"]).tzinfo is not None
    assert session["seconds_remaining"] >= 3
    client.post("/api/device/time/temporary/restore", headers=ingress_headers)
