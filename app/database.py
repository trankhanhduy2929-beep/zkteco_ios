from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import DATA_DIR, settings

HO_CHI_MINH = ZoneInfo("Asia/Ho_Chi_Minh")

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
PRAGMA synchronous=NORMAL;
PRAGMA wal_autocheckpoint=1000;
PRAGMA journal_size_limit=8388608;

CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_uid INTEGER NOT NULL UNIQUE,
    user_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    privilege INTEGER NOT NULL DEFAULT 0,
    group_id TEXT NOT NULL DEFAULT '',
    card INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_key TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    device_uid INTEGER,
    timestamp TEXT NOT NULL,
    status INTEGER NOT NULL DEFAULT 0,
    punch INTEGER NOT NULL DEFAULT 0,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attendance_id INTEGER NOT NULL,
    corrected_time TEXT NOT NULL,
    corrected_punch INTEGER,
    reason TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(attendance_id) REFERENCES attendance(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS time_presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target_time TEXT NOT NULL,
    is_temporary INTEGER NOT NULL DEFAULT 0,
    restore_after_seconds INTEGER NOT NULL DEFAULT 10,
    restore_on_punch INTEGER NOT NULL DEFAULT 0,
    post_punch_delay_seconds INTEGER NOT NULL DEFAULT 3,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attendance_time ON attendance(timestamp);
CREATE INDEX IF NOT EXISTS idx_attendance_user ON attendance(user_id);
CREATE INDEX IF NOT EXISTS idx_corrections_attendance ON corrections(attendance_id, active);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_time_presets_created ON time_presets(created_at);
"""


def now_iso() -> str:
    return datetime.now(HO_CHI_MINH).replace(tzinfo=None).isoformat(timespec="seconds")


def attendance_source_key(user_id: Any, timestamp: Any) -> str:
    return hashlib.sha256(f"{user_id}|{timestamp}".encode()).hexdigest()


def _deduplicate_attendance(conn: sqlite3.Connection) -> None:
    index_name = "idx_attendance_unique_punch"
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (index_name,)
    ).fetchone()
    if exists:
        return
    duplicates = conn.execute(
        """
        SELECT 1 FROM attendance
        GROUP BY user_id, timestamp
        HAVING COUNT(*) > 1
        LIMIT 1
        """
    ).fetchone()
    if duplicates:
        conn.execute(
            """
            UPDATE corrections
            SET attendance_id = (
                SELECT MIN(keep.id)
                FROM attendance AS keep
                JOIN attendance AS duplicate
                  ON duplicate.user_id = keep.user_id
                 AND duplicate.timestamp = keep.timestamp
                WHERE duplicate.id = corrections.attendance_id
            )
            WHERE attendance_id IN (
                SELECT id FROM attendance
                WHERE id NOT IN (
                    SELECT MIN(id) FROM attendance GROUP BY user_id, timestamp
                )
            )
            """
        )
        conn.execute(
            """
            DELETE FROM attendance
            WHERE id NOT IN (
                SELECT MIN(id) FROM attendance GROUP BY user_id, timestamp
            )
            """
        )
        conn.execute(
            """
            UPDATE corrections
            SET active = 0
            WHERE active = 1
              AND id NOT IN (
                  SELECT MAX(id) FROM corrections WHERE active = 1 GROUP BY attendance_id
              )
            """
        )
    conn.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} ON attendance(user_id, timestamp)"
    )


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(settings.database_path) as conn:
        conn.executescript(SCHEMA)
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(time_presets)").fetchall()
        }
        migrations = {
            "is_temporary": "INTEGER NOT NULL DEFAULT 0",
            "restore_after_seconds": "INTEGER NOT NULL DEFAULT 10",
            "restore_on_punch": "INTEGER NOT NULL DEFAULT 0",
            "post_punch_delay_seconds": "INTEGER NOT NULL DEFAULT 3",
        }
        for column, definition in migrations.items():
            if column not in columns:
                conn.execute(f"ALTER TABLE time_presets ADD COLUMN {column} {definition}")
        employee_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(employees)").fetchall()
        }
        if "password" in employee_columns:
            conn.execute("UPDATE employees SET password='' WHERE password<>''")
        _deduplicate_attendance(conn)


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(settings.database_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA wal_autocheckpoint=1000")
    conn.execute("PRAGMA journal_size_limit=8388608")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row else None


def audit(
    conn: sqlite3.Connection,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str | int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log(actor, action, entity_type, entity_id, details, created_at) VALUES(?,?,?,?,?,?)",
        (actor, action, entity_type, str(entity_id) if entity_id is not None else None,
         json.dumps(details or {}, ensure_ascii=False, default=str), now_iso()),
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = encoded.split("$", 2)
        if algorithm != "scrypt":
            return False
        candidate = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1
        )
        return secrets.compare_digest(candidate.hex(), digest_hex)
    except (ValueError, TypeError):
        return False
