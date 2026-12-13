from __future__ import annotations

from typing import Any

from app.database import db


def _employee(conn: Any, device_uid: int, user_id: str, name: str) -> int:
    cursor = conn.execute(
        """
        INSERT INTO employees(device_uid,user_id,name,privilege,group_id,card,active,synced_at)
        VALUES(?,?,?,0,'',0,1,'2026-11-10 08:00:00')
        """,
        (device_uid, user_id, name),
    )
    return int(cursor.lastrowid)


def _punch(conn: Any, user_id: str, timestamp: str, uid: int) -> None:
    conn.execute(
        """
        INSERT INTO attendance(source_key,user_id,device_uid,timestamp,status,punch,synced_at)
        VALUES(?,?,?,?,1,0,'2026-11-10 18:00:00')
        """,
        (f"{user_id}-{timestamp}", user_id, uid, timestamp),
    )


def test_timesheet_estimates_two_and_four_punch_days(
    client: Any, ingress_headers: dict[str, str]
) -> None:
    with db() as conn:
        employee_id = _employee(conn, 1, "A", "An")
        _punch(conn, "A", "2026-11-10 08:00:00", 1)
        _punch(conn, "A", "2026-11-10 17:00:00", 1)
        _punch(conn, "A", "2026-11-11 08:00:00", 1)
        _punch(conn, "A", "2026-11-11 12:00:00", 1)
        _punch(conn, "A", "2026-11-11 13:00:00", 1)
        _punch(conn, "A", "2026-11-11 17:30:00", 1)

    response = client.get(
        f"/api/employees/{employee_id}/timesheet?month=2026-11",
        headers=ingress_headers,
    )
    assert response.status_code == 200
    data = response.json()
    rows = {item["work_date"]: item for item in data["items"]}

    assert rows["2026-11-10"]["work_seconds"] == 9 * 3600
    assert rows["2026-11-10"]["break_seconds"] == 0
    assert rows["2026-11-11"]["work_seconds"] == int(8.5 * 3600)
    assert rows["2026-11-11"]["break_seconds"] == 3600
    assert data["total_work_seconds"] == int(17.5 * 3600)


def test_timesheet_ignores_unpaired_last_punch(
    client: Any, ingress_headers: dict[str, str]
) -> None:
    with db() as conn:
        _employee(conn, 2, "B", "Binh")
        _punch(conn, "B", "2026-11-10 08:00:00", 2)
        _punch(conn, "B", "2026-11-10 17:00:00", 2)
        _punch(conn, "B", "2026-11-10 18:00:00", 2)

    response = client.get(
        "/api/timesheet?start=2026-11-10&end=2026-11-10",
        headers=ingress_headers,
    )
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["work_seconds"] == 9 * 3600
    assert row["break_seconds"] == 0
    assert row["unpaired_punch"]["effective_time"] == "2026-11-10 18:00:00"
