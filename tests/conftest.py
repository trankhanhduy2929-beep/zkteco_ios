from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="cham-cong-tests-"))
os.environ["APP_DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["APP_AUTH_DISABLED"] = "true"
os.environ["ZK_IP"] = "127.0.0.1"
os.environ["ZK_PORT"] = "1"
os.environ["ZK_TIMEOUT"] = "1"
os.environ["ZK_FORCE_UDP"] = "false"
os.environ["ZK_OMIT_PING"] = "true"

from app import main as app_main
from app.config import settings
from app.database import init_db


def _reset_data_dir() -> None:
    for path in TEST_DATA_DIR.iterdir():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    _reset_data_dir()
    init_db()
    with TestClient(app_main.app) as test_client:
        yield test_client


@pytest.fixture()
def ingress_headers() -> dict[str, str]:
    return {
        "x-remote-user-name": "alice",
        "x-remote-user-id": "alice-id",
        "x-ingress-path": "/api/hassio_ingress/test",
    }


@pytest.fixture(autouse=True)
def restore_auth_setting() -> Iterator[None]:
    yield
    object.__setattr__(settings, "auth_disabled", True)
