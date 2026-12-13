from __future__ import annotations

import stat

from fastapi.testclient import TestClient

from app.auth import _secret, clear_login_failures
from app.config import settings


def test_health_stays_open_for_watchdog(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_rejects_request_without_ingress_identity(client: TestClient) -> None:
    assert client.get("/api/me").status_code == 401


def test_api_accepts_ingress_identity(client: TestClient, ingress_headers: dict[str, str]) -> None:
    response = client.get("/api/me", headers=ingress_headers)
    assert response.status_code == 200
    assert response.json() == {"username": "alice"}


def test_security_headers_present(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'self'" in response.headers["content-security-policy"]


def test_secret_file_is_private() -> None:
    _secret()
    assert stat.S_IMODE(settings.secret_path.stat().st_mode) & 0o077 == 0


def test_standalone_setup_login_and_logout(client: TestClient) -> None:
    clear_login_failures("admin")
    object.__setattr__(settings, "auth_disabled", False)
    try:
        response = client.post(
            "/setup",
            data={
                "username": "admin",
                "password": "password123",
                "confirm_password": "password123",
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert client.get("/api/me").status_code == 200

        assert client.post("/api/logout").status_code == 204
        assert client.get("/api/me").status_code == 401

        response = client.post(
            "/login",
            data={"username": "admin", "password": "password123"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert client.get("/api/me").status_code == 200
    finally:
        object.__setattr__(settings, "auth_disabled", True)


def test_login_rate_limit_blocks_repeated_failures(client: TestClient) -> None:
    clear_login_failures("admin")
    object.__setattr__(settings, "auth_disabled", False)
    try:
        client.post(
            "/setup",
            data={
                "username": "admin",
                "password": "password123",
                "confirm_password": "password123",
            },
            follow_redirects=False,
        )
        client.post("/api/logout")
        for _ in range(5):
            client.post(
                "/login",
                data={"username": "admin", "password": "wrong-password"},
                follow_redirects=False,
            )
        response = client.post(
            "/login",
            data={"username": "admin", "password": "password123"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"].endswith("login_error=rate")
    finally:
        clear_login_failures("admin")
        object.__setattr__(settings, "auth_disabled", True)

def test_static_assets_disable_browser_cache(client: TestClient) -> None:
    response = client.get("/static/app.js")
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
