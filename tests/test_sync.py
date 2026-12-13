from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app import main as app_main
from app.database import db


class FakeDevice:
    def __init__(self, users: list[tuple[int, str, str]]) -> None:
        self.users = users
        self.attendance: list[SimpleNamespace] = []

    def get_users(self) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(
                uid=uid,
                user_id=user_id,
                name=name,
                privilege=0,
                group_id="",
                card=0,
            )
            for uid, user_id, name in self.users
        ]

    def get_attendance(self) -> list[SimpleNamespace]:
        return self.attendance


def _rows() -> list[dict[str, Any]]:
    with db() as conn:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT user_id,device_uid,active FROM employees ORDER BY user_id"
            )
        ]


def test_sync_tracks_uid_change_and_removal(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeDevice([(1, "A", "An"), (2, "B", "Binh")])
    monkeypatch.setattr(app_main.device, "get_users", fake.get_users)
    monkeypatch.setattr(app_main.device, "get_attendance", fake.get_attendance)

    assert app_main._sync_all() == {"users": 2, "attendance": 0, "inserted": 0}
    assert _rows() == [
        {"user_id": "A", "device_uid": 1, "active": 1},
        {"user_id": "B", "device_uid": 2, "active": 1},
    ]

    fake.users = [(2, "A", "An"), (3, "C", "Chi")]
    assert app_main._sync_all() == {"users": 2, "attendance": 0, "inserted": 0}
    assert _rows() == [
        {"user_id": "A", "device_uid": 2, "active": 1},
        {"user_id": "B", "device_uid": -1000000002, "active": 0},
        {"user_id": "C", "device_uid": 3, "active": 1},
    ]


def test_sync_deduplicates_live_and_full_attendance(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeDevice([(1, "A", "An")])
    punch = SimpleNamespace(
        user_id="A",
        uid=1,
        timestamp=datetime(2026, 8, 9, 8, 0, 0),  # noqa: DTZ001
        status=1,
        punch=0,
    )
    fake.attendance = [punch]
    monkeypatch.setattr(app_main.device, "get_users", fake.get_users)
    monkeypatch.setattr(app_main.device, "get_attendance", fake.get_attendance)

    assert app_main._sync_all()["inserted"] == 1
    assert app_main._sync_all()["inserted"] == 0
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 1


def test_sync_lock_rejects_concurrent_run(client: Any) -> None:
    app_main._sync_lock.acquire()
    try:
        with pytest.raises(app_main.SyncInProgress):
            app_main._sync_all()
    finally:
        app_main._sync_lock.release()

def test_sync_deduplicates_when_device_fields_change(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeDevice([(7, "7", "Bay")])
    first = SimpleNamespace(
        user_id="7",
        uid=0,
        timestamp=datetime(2026, 8, 9, 8, 0, 0),  # noqa: DTZ001
        status=0,
        punch=0,
    )
    second = SimpleNamespace(
        user_id="7",
        uid=7,
        timestamp=datetime(2026, 8, 9, 8, 0, 0),  # noqa: DTZ001
        status=1,
        punch=1,
    )
    monkeypatch.setattr(app_main.device, "get_users", fake.get_users)
    monkeypatch.setattr(app_main.device, "get_attendance", fake.get_attendance)

    fake.attendance = [first]
    assert app_main._sync_all()["inserted"] == 1
    fake.attendance = [second]
    assert app_main._sync_all()["inserted"] == 0
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 1


def test_init_db_removes_existing_duplicate_rows(
    client: Any,
) -> None:
    from app.database import init_db

    with db() as conn:
        conn.execute("DROP INDEX IF EXISTS idx_attendance_unique_punch")
        first = conn.execute(
            """
            INSERT INTO attendance(source_key,user_id,device_uid,timestamp,status,punch,synced_at)
            VALUES('legacy-1','7',0,'2026-08-09 08:00:00',0,0,'2026-08-09 08:00:01')
            """
        ).lastrowid
        second = conn.execute(
            """
            INSERT INTO attendance(source_key,user_id,device_uid,timestamp,status,punch,synced_at)
            VALUES('legacy-2','7',7,'2026-08-09 08:00:00',1,1,'2026-08-09 08:00:02')
            """
        ).lastrowid
        conn.execute(
            """
            INSERT INTO corrections(attendance_id,corrected_time,corrected_punch,reason,active,created_by,created_at)
            VALUES(?, '2026-08-09 08:01:00', 0, 'test', 1, 'admin', '2026-08-09 08:02:00')
            """,
            (second,),
        )
    assert first != second

    init_db()

    with db() as conn:
        rows = conn.execute("SELECT id FROM attendance").fetchall()
        assert len(rows) == 1
        kept_id = rows[0][0]
        corrections = conn.execute(
            "SELECT attendance_id,active FROM corrections"
        ).fetchall()
        assert len(corrections) == 1
        assert corrections[0]["attendance_id"] == kept_id
        assert corrections[0]["active"] == 1
