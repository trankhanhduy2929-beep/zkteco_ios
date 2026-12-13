"""Kiểm thử tự dò IP máy ZKTeco trong LAN, tự kết nối và ghi nhớ IP."""
from __future__ import annotations

import json
from typing import Any

import pytest

from app import main as app_main
from app import config as config_module
from app.config import settings
from app.device import choose_device_candidate


def _candidate(ip: str = "192.168.1.55", serial: str = "SN-001") -> dict[str, Any]:
    return {
        "ip": ip,
        "port": 4370,
        "firmware": "Ver 1.0",
        "platform": "ZMM220",
        "device_name": "ZKTECO",
        "serial_number": serial,
        "mac": "00:11:22:33:44:55",
        "time": "2026-12-13 08:00:00",
    }


@pytest.fixture()
def restore_ip():
    original = settings.zk_ip
    yield
    object.__setattr__(settings, "zk_ip", original)


def test_choose_candidate_prefers_remembered_serial() -> None:
    first = _candidate("192.168.1.55", "SN-001")
    second = _candidate("192.168.1.56", "SN-002")
    assert choose_device_candidate([first, second], "SN-002") is second
    assert choose_device_candidate([first, second], "") is None
    assert choose_device_candidate([first], "") is first
    assert choose_device_candidate([], "SN-001") is None


def test_persist_zk_ip_updates_existing_ios_config(tmp_path, monkeypatch) -> None:
    target = tmp_path / "ios_config.json"
    target.write_text(
        json.dumps({"zk_ip": "192.168.1.100", "zk_port": 4370, "zk_timeout": 8}),
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "ROOT_DIR", tmp_path)
    assert config_module.persist_zk_ip("192.168.1.200", "SN-001") is True
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["zk_ip"] == "192.168.1.200"
    assert data["zk_serial"] == "SN-001"
    assert data["zk_port"] == 4370 and data["zk_timeout"] == 8


def test_persist_zk_ip_without_ios_config_returns_false(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config_module, "ROOT_DIR", tmp_path)
    assert config_module.persist_zk_ip("192.168.1.200") is False
    assert not (tmp_path / "ios_config.json").exists()


def test_auto_connect_single_candidate_adopts_and_persists(
    client, ingress_headers, monkeypatch, restore_ip
) -> None:
    saved: dict[str, Any] = {}
    monkeypatch.setattr(
        app_main.device,
        "discover",
        lambda cidr="": {
            "cidr": "192.168.1.0/24",
            "scanned_hosts": 254,
            "open_port_hosts": 1,
            "devices": [_candidate()],
        },
    )
    monkeypatch.setattr(
        app_main.device,
        "status",
        lambda: {"online": True, "ip": "192.168.1.55", "platform": "ZMM220"},
    )

    def _persist(ip: str, serial: str | None = None) -> bool:
        saved.update(ip=ip, serial=serial)
        return True

    monkeypatch.setattr(app_main, "persist_zk_ip", _persist)
    object.__setattr__(settings, "zk_ip", "192.168.1.100")

    response = client.post(
        "/api/device/auto-connect", json={}, headers=ingress_headers
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["adopted"]["ip"] == "192.168.1.55"
    assert payload["adopted"]["previous_ip"] == "192.168.1.100"
    assert payload["adopted"]["persisted"] is True
    assert saved == {"ip": "192.168.1.55", "serial": "SN-001"}
    assert settings.zk_ip == "192.168.1.55"


def test_auto_connect_multiple_candidates_waits_for_choice(
    client, ingress_headers, monkeypatch, restore_ip
) -> None:
    monkeypatch.setattr(
        app_main.device,
        "discover",
        lambda cidr="": {
            "cidr": "192.168.1.0/24",
            "scanned_hosts": 254,
            "open_port_hosts": 2,
            "devices": [_candidate("192.168.1.55", "SN-001"), _candidate("192.168.1.56", "SN-002")],
        },
    )
    monkeypatch.setattr(app_main, "read_ios_config", lambda: {})
    object.__setattr__(settings, "zk_ip", "192.168.1.100")

    response = client.post(
        "/api/device/auto-connect", json={}, headers=ingress_headers
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["adopted"] is None
    assert len(payload["candidates"]) == 2
    assert settings.zk_ip == "192.168.1.100"


def test_auto_connect_explicit_ip_probes_then_adopts(
    client, ingress_headers, monkeypatch, restore_ip
) -> None:
    monkeypatch.setattr(
        app_main.device, "probe", lambda ip: _candidate(ip, "SN-009")
    )
    monkeypatch.setattr(
        app_main.device,
        "status",
        lambda: {"online": True, "ip": "192.168.1.77", "platform": "ZMM220"},
    )
    monkeypatch.setattr(app_main, "persist_zk_ip", lambda ip, serial=None: False)
    object.__setattr__(settings, "zk_ip", "192.168.1.100")

    response = client.post(
        "/api/device/auto-connect",
        json={"ip": "192.168.1.77"},
        headers=ingress_headers,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["adopted"]["ip"] == "192.168.1.77"
    assert payload["adopted"]["persisted"] is False  # thiếu ios_config.json (môi trường test)
    assert settings.zk_ip == "192.168.1.77"
