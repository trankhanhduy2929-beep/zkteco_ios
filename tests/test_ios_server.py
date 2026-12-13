"""Kiểm thử ios_server.py ở chế độ stub (đúng môi trường iOS: không có FastAPI).

Chạy server thật bằng tiến trình con rồi gọi HTTP như Safari trên iPhone.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _Client:
    def __init__(self, port: int):
        self.port = port
        self.cookie = ""

    def request(self, method: str, path: str, body=None, form=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {}
        payload = None
        if form is not None:
            payload = urllib.parse.urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            payload = json.dumps(body)
            headers["Content-Type"] = "application/json"
        if self.cookie:
            headers["Cookie"] = self.cookie
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        for header in resp.getheaders():
            if header[0].lower() == "set-cookie" and "chamcong_session=" in header[1]:
                value = header[1].split(";", 1)[0]
                if "Max-Age=0" in header[1] or "Expires=Thu, 01 Jan 1970" in header[1]:
                    self.cookie = ""
                else:
                    self.cookie = value
        return resp.status, resp_headers, data

    def json(self, method: str, path: str, **kw):
        status, headers, data = self.request(method, path, **kw)
        return status, headers, json.loads(data.decode("utf-8")) if data else {}


@pytest.fixture(scope="module")
def ios_client():
    port = _free_port()
    data_dir = tempfile.mkdtemp(prefix="cham-cong-ios-")
    env = {
        **os.environ,
        "CHAMCONG_IOS_STUB": "1",
        "IOS_SKIP_AUTH": "0",
        "IOS_HOST": "127.0.0.1",
        "IOS_PORT": str(port),
        "APP_DATA_DIR": data_dir,
        "ZK_IP": "192.0.2.1",
        "ZK_TIMEOUT": "1",
        "PYTHONUNBUFFERED": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "ios_server.py"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    client = _Client(port)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise AssertionError(f"ios_server exited early:\n{output}")
            try:
                status, _, _ = client.request("GET", "/api/health")
                if status == 200:
                    break
            except OSError:
                time.sleep(0.3)
        else:
            raise AssertionError("ios_server did not become healthy")
        yield client
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def test_ios_health_and_setup_pages(ios_client):
    status, _, payload = ios_client.json("GET", "/api/health")
    assert status == 200 and payload == {"status": "ok"}

    status, _, data = ios_client.request("GET", "/")
    text = data.decode("utf-8")
    assert status == 200
    assert "Tạo tài khoản quản trị" in text
    assert "apple-mobile-web-app-capable" in text
    assert "static/manifest.webmanifest" in text

    status, _, data = ios_client.request("GET", "/static/manifest.webmanifest")
    manifest = json.loads(data.decode("utf-8"))
    assert status == 200 and manifest["display"] == "standalone"

    status, headers, data = ios_client.request("GET", "/static/apple-touch-icon.png")
    assert status == 200 and data[:8] == b"\x89PNG\r\n\x1a\n"
    assert headers.get("content-type") == "image/png"


def test_ios_setup_login_and_empty_data(ios_client):
    status, headers, _ = ios_client.request(
        "POST", "/setup",
        form={"username": "admin", "password": "password123", "confirm_password": "password123"},
    )
    assert status == 303 and headers.get("location") == "/"
    assert ios_client.cookie.startswith("chamcong_session=")

    status, _, data = ios_client.request("GET", "/")
    text = data.decode("utf-8")
    assert status == 200 and "page-dashboard" in text and "static/app.js" in text

    status, _, me = ios_client.json("GET", "/api/me")
    assert status == 200 and me == {"username": "admin"}

    status, _, dashboard = ios_client.json("GET", "/api/dashboard")
    assert status == 200 and dashboard["employees"] == 0

    status, _, employees = ios_client.json("GET", "/api/employees?q=")
    assert status == 200 and employees == []

    status, _, timesheet = ios_client.json("GET", "/api/timesheet")
    assert status == 200 and timesheet["items"] == [] and timesheet["total"] == 0

    status, _, data = ios_client.json("GET", "/api/attendance/range")
    assert status == 200 and data["total"] == 0


def test_ios_requires_login_for_api(ios_client):
    saved = ios_client.cookie
    ios_client.cookie = ""
    try:
        status, _, payload = ios_client.json("GET", "/api/me")
        assert status == 401 and "hết hạn" in payload["detail"]
        status, _, _ = ios_client.json("GET", "/api/dashboard")
        assert status == 401
    finally:
        ios_client.cookie = saved


def test_ios_wrong_password_then_logout(ios_client):
    # Đảm bảo đã có tài khoản quản trị (vô hại nếu chạy riêng lẻ từng test)
    ios_client.request(
        "POST", "/setup",
        form={"username": "admin", "password": "password123", "confirm_password": "password123"},
    )
    saved = ios_client.cookie
    ios_client.cookie = ""
    try:
        status, headers, _ = ios_client.request(
            "POST", "/login", form={"username": "admin", "password": "sai-mat-khau"}
        )
        assert status == 303 and "login_error=1" in headers.get("location", "")
        status, _, data = ios_client.request("GET", "/?login_error=1")
        assert "Tên đăng nhập hoặc mật khẩu không đúng" in data.decode("utf-8")
    finally:
        ios_client.cookie = saved

    status, _, _ = ios_client.request("POST", "/api/logout", body={})
    assert status == 204 and ios_client.cookie == ""
    status, _, _ = ios_client.json("GET", "/api/me")
    assert status == 401


def test_ios_preset_crud_without_device(ios_client):
    status, headers, _ = ios_client.request(
        "POST", "/login", form={"username": "admin", "password": "password123"}
    )
    assert status == 303 and ios_client.cookie.startswith("chamcong_session=")

    payload = {
        "name": "Preset iOS",
        "value": "2026-12-13T08:00:00",
        "temporary": True,
        "restore_after_seconds": 10,
        "restore_on_punch": True,
        "post_punch_delay_seconds": 3,
    }
    status, _, created = ios_client.json("POST", "/api/device/time-presets", body=payload)
    assert status == 201 and created["name"] == "Preset iOS" and created["temporary"] is True
    preset_id = created["id"]

    status, _, listing = ios_client.json("GET", "/api/device/time-presets")
    assert status == 200 and listing["total"] == 1

    payload["name"] = "Preset đã sửa"
    payload["temporary"] = False
    status, _, updated = ios_client.json("PUT", f"/api/device/time-presets/{preset_id}", body=payload)
    assert status == 200 and updated["name"] == "Preset đã sửa"

    status, _, _ = ios_client.request("DELETE", f"/api/device/time-presets/{preset_id}")
    assert status == 204
    status, _, listing = ios_client.json("GET", "/api/device/time-presets")
    assert status == 200 and listing["total"] == 0


def test_ios_live_poll_timeout_returns_empty(ios_client):
    # Hết thời gian chờ long-poll phải trả 200 rỗng, không phải 500
    # (trên Python 3.9 của iSH, wait_for ném asyncio.TimeoutError).
    status, _, payload = ios_client.json("GET", "/api/attendance/live?after_id=0&wait=1")
    assert status == 200
    assert payload["items"] == []
    assert payload["latest_id"] == 0


def test_ios_device_unreachable_is_503(ios_client):
    status, _, payload = ios_client.json("GET", "/api/device/status")
    assert status == 503 and payload["detail"]


@pytest.fixture(scope="module")
def ios_skip_client():
    """Server iOS ở chế độ mặc định mới: bỏ qua đăng nhập, mở là vào thẳng."""
    port = _free_port()
    data_dir = tempfile.mkdtemp(prefix="cham-cong-ios-skip-")
    env = {
        **os.environ,
        "CHAMCONG_IOS_STUB": "1",
        "IOS_HOST": "127.0.0.1",
        "IOS_PORT": str(port),
        "APP_DATA_DIR": data_dir,
        "ZK_IP": "192.0.2.1",
        "ZK_TIMEOUT": "1",
        "PYTHONUNBUFFERED": "1",
    }
    env.pop("IOS_SKIP_AUTH", None)  # để mặc định của ios_server: skip_auth=True
    proc = subprocess.Popen(
        [sys.executable, "ios_server.py"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    client = _Client(port)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise AssertionError(f"ios_server (skip-auth) exited early:\n{output}")
            try:
                status, _, _ = client.request("GET", "/api/health")
                if status == 200:
                    break
            except OSError:
                time.sleep(0.3)
        else:
            raise AssertionError("ios_server (skip-auth) did not become healthy")
        yield client
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def test_ios_skip_auth_goes_straight_in(ios_skip_client):
    # Chưa tạo tài khoản, chưa đăng nhập: mở / là vào thẳng giao diện chính.
    status, _, data = ios_skip_client.request("GET", "/")
    assert status == 200 and "page-dashboard" in data.decode("utf-8")
    status, _, me = ios_skip_client.json("GET", "/api/me")
    assert status == 200 and me == {"username": "admin"}
    status, _, dashboard = ios_skip_client.json("GET", "/api/dashboard")
    assert status == 200 and dashboard["employees"] == 0
