from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from .auth import (
    COOKIE_NAME,
    SESSION_SECONDS,
    clear_login_failures,
    create_token,
    current_user,
    has_admin,
    login_allowed,
    record_login_failure,
)
from .config import HO_CHI_MINH_TZ, ROOT_DIR, persist_zk_ip, read_ios_config, settings
from .database import (
    attendance_source_key,
    audit,
    db,
    hash_password,
    init_db,
    now_iso,
    row_dict,
    verify_password,
)
from .device import DeviceError, choose_device_candidate, device

app = FastAPI(title="Chấm Công Local", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
app.mount("/static", StaticFiles(directory=ROOT_DIR / "app" / "static"), name="static")
templates = Jinja2Templates(directory=ROOT_DIR / "app" / "templates")


@app.middleware("http")
async def disable_dynamic_cache(request: Request, call_next: Any) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'"
    )
    if request.url.path == "/" or request.url.path.startswith(("/api/", "/static/")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


class CorrectionInput(BaseModel):
    corrected_time: datetime
    corrected_punch: int | None = Field(default=None, ge=0, le=255)
    reason: str = Field(default="", max_length=500)


class TimeInput(BaseModel):
    value: datetime | None = None
    temporary: bool = False
    restore_after_seconds: int = Field(default=10, ge=3, le=300)
    restore_on_punch: bool = False
    post_punch_delay_seconds: int = Field(default=3, ge=1, le=30)


class TimePresetInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    value: datetime
    temporary: bool = False
    restore_after_seconds: int = Field(default=10, ge=3, le=300)
    restore_on_punch: bool = False
    post_punch_delay_seconds: int = Field(default=3, ge=1, le=30)


class ConfirmInput(BaseModel):
    confirmation: str


class AutoConnectInput(BaseModel):
    cidr: str = Field(default="", max_length=64)
    ip: str = Field(default="", max_length=64)


class SyncInProgress(RuntimeError):
    pass


_live_stop = threading.Event()
_live_thread: threading.Thread | None = None
_app_loop: asyncio.AbstractEventLoop | None = None
_live_condition: asyncio.Condition | None = None
_live_revision = 0
_sync_lock = threading.Lock()

HO_CHI_MINH = HO_CHI_MINH_TZ
TEMPORARY_TIME_STATE_KEY = "temporary_time_session"
RESTORE_RETRY_SECONDS = 5


def _ho_chi_minh_now() -> datetime:
    return datetime.now(HO_CHI_MINH).replace(tzinfo=None)


def _normalize_device_time(value: datetime) -> datetime:
    if value.tzinfo is not None:
        value = value.astimezone(HO_CHI_MINH).replace(tzinfo=None)
    if not 2000 <= value.year <= 2100:
        raise HTTPException(422, "Năm đặt giờ phải nằm trong khoảng 2000–2100")
    return value


class TemporaryTimeManager:
    def __init__(self) -> None:
        self._lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None
        self._session: dict[str, Any] | None = None
        self._task: asyncio.Task[None] | None = None

    def _get_lock(self) -> asyncio.Lock:
        # Gắn khoá với event-loop đang chạy. Tạo khoá lúc import (chưa có loop)
        # sẽ gắn nhầm loop của luồng chính trên Python 3.9 (iSH) và văng lỗi
        # "attached to a different loop" ngay khi có tranh chấp khoá.
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _parse_utc(value: Any) -> datetime:
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _persist(self, session: dict[str, Any]) -> None:
        with db() as conn:
            conn.execute(
                """
                INSERT INTO app_state(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (TEMPORARY_TIME_STATE_KEY, json.dumps(session, ensure_ascii=False)),
            )

    def _clear_persisted(self) -> None:
        with db() as conn:
            conn.execute("DELETE FROM app_state WHERE key=?", (TEMPORARY_TIME_STATE_KEY,))

    def _load_persisted(self) -> dict[str, Any] | None:
        with db() as conn:
            row = conn.execute(
                "SELECT value FROM app_state WHERE key=?", (TEMPORARY_TIME_STATE_KEY,)
            ).fetchone()
        if not row:
            return None
        try:
            session = json.loads(row["value"])
            if not isinstance(session, dict):
                raise TypeError("Invalid temporary time state")
        except (TypeError, ValueError, json.JSONDecodeError):
            session = {}
        session.setdefault("id", uuid4().hex)
        session.setdefault("name", "Phiên giờ tạm cần khôi phục")
        session.setdefault("target_time", None)
        session.setdefault("duration_seconds", 0)
        session.setdefault("restore_on_punch", False)
        session.setdefault("post_punch_delay_seconds", 3)
        session.setdefault("actor", "system")
        session.setdefault("status", "recovering")
        session.setdefault("restore_at", self._utc_now().isoformat(timespec="milliseconds"))
        return session

    def _public(self, session: dict[str, Any] | None = None) -> dict[str, Any]:
        session = session if session is not None else self._session
        if not session:
            return {"active": False}
        now = self._utc_now()
        try:
            remaining = max(
                0,
                math.ceil(
                    (self._parse_utc(session["restore_at"]) - now).total_seconds()
                ),
            )
        except (KeyError, TypeError, ValueError):
            remaining = 0
        return {
            "active": True,
            "session_id": session["id"],
            "preset_id": session.get("preset_id"),
            "name": session.get("name", "Giờ tạm"),
            "source": session.get("source", "preset"),
            "value": session.get("target_time"),
            "duration_seconds": int(session.get("duration_seconds", 0)),
            "restore_at": session.get("restore_at"),
            "server_now": now.isoformat(timespec="milliseconds"),
            "seconds_remaining": remaining,
            "restore_on_punch": bool(session.get("restore_on_punch")),
            "post_punch_delay_seconds": int(session.get("post_punch_delay_seconds", 3)),
            "punch_detected": bool(session.get("punch_detected_at")),
            "punch_detected_at": session.get("punch_detected_at"),
            "punch_user_id": session.get("punch_user_id"),
            "punch_time": session.get("punch_time"),
            "status": session.get("status", "active"),
            "last_error": session.get("last_error"),
        }

    def _cancel_task_locked(self) -> None:
        task = self._task
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()
        self._task = None

    def _schedule_locked(self) -> None:
        self._cancel_task_locked()
        if self._session:
            self._task = asyncio.create_task(
                self._restore_worker(self._session["id"]),
                name=f"restore-zkteco-time-{self._session['id'][:8]}",
            )

    async def resume(self) -> None:
        async with self._get_lock():
            session = self._load_persisted()
            if not session:
                return
            self._session = session
            self._schedule_locked()

    async def status(self) -> dict[str, Any]:
        async with self._get_lock():
            return self._public()

    async def start(
        self,
        *,
        preset_id: int | None,
        name: str,
        source: str,
        target_time: datetime,
        duration_seconds: int,
        restore_on_punch: bool,
        post_punch_delay_seconds: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self._get_lock():
            previous_session = dict(self._session) if self._session else None
            previous_task = self._task
            session = {
                "id": uuid4().hex,
                "preset_id": preset_id,
                "name": name,
                "source": source,
                "target_time": target_time.isoformat(sep=" ", timespec="seconds"),
                "duration_seconds": duration_seconds,
                "restore_on_punch": restore_on_punch,
                "post_punch_delay_seconds": post_punch_delay_seconds,
                "actor": actor,
                "status": "arming",
                "restore_at": self._utc_now().isoformat(timespec="milliseconds"),
            }
            self._persist(session)
            try:
                await asyncio.to_thread(device.set_time, target_time)
            except DeviceError:
                if previous_session:
                    self._persist(previous_session)
                else:
                    self._clear_persisted()
                raise

            started_at = self._utc_now()
            session["started_at"] = started_at.isoformat(timespec="milliseconds")
            session["restore_at"] = (
                started_at + timedelta(seconds=duration_seconds)
            ).isoformat(timespec="milliseconds")
            session["status"] = "active"
            self._persist(session)
            self._session = session
            if previous_task and previous_task is not asyncio.current_task() and not previous_task.done():
                previous_task.cancel()
            self._task = asyncio.create_task(
                self._restore_worker(session["id"]),
                name=f"restore-zkteco-time-{session['id'][:8]}",
            )
            return self._public(session)

    async def set_permanent(self, value: datetime) -> bool:
        async with self._get_lock():
            await asyncio.to_thread(device.set_time, value)
            cancelled_temporary = self._session is not None
            self._cancel_task_locked()
            self._session = None
            self._clear_persisted()
            return cancelled_temporary

    async def restore_now(
        self, actor: str, reason: str, *, only_if_active: bool = False
    ) -> dict[str, Any]:
        async with self._get_lock():
            session = dict(self._session) if self._session else None
            if only_if_active and not session:
                return {"active": False}
            value = _ho_chi_minh_now()
            await asyncio.to_thread(device.set_time, value)
            self._cancel_task_locked()
            self._session = None
            self._clear_persisted()
            with db() as conn:
                audit(
                    conn,
                    actor,
                    "restore_temporary_time",
                    "device",
                    settings.zk_ip,
                    {
                        "value": value,
                        "timezone": "Asia/Ho_Chi_Minh",
                        "reason": reason,
                        "session": session,
                    },
                )
            return {
                "active": False,
                "value": value.isoformat(sep=" ", timespec="seconds"),
                "timezone": "Asia/Ho_Chi_Minh",
                "utc_offset": "+07:00",
            }

    async def notify_punch(self, user_id: str, punch_time: datetime) -> None:
        async with self._get_lock():
            if not self._session or not self._session.get("restore_on_punch"):
                return
            if self._session.get("punch_detected_at"):
                return
            detected_at = self._utc_now()
            delay = int(self._session.get("post_punch_delay_seconds", 3))
            early_restore_at = detected_at + timedelta(seconds=delay)
            try:
                current_restore_at = self._parse_utc(self._session["restore_at"])
            except (KeyError, TypeError, ValueError):
                current_restore_at = early_restore_at
            self._session["punch_detected_at"] = detected_at.isoformat(timespec="milliseconds")
            self._session["punch_user_id"] = user_id
            self._session["punch_time"] = punch_time.isoformat(sep=" ", timespec="seconds")
            self._session["restore_at"] = min(
                current_restore_at, early_restore_at
            ).isoformat(timespec="milliseconds")
            self._session["status"] = "punch_detected"
            self._persist(self._session)
            with db() as conn:
                audit(
                    conn,
                    "system",
                    "temporary_time_punch_detected",
                    "device",
                    settings.zk_ip,
                    {
                        "session_id": self._session["id"],
                        "preset_id": self._session.get("preset_id"),
                        "user_id": user_id,
                        "punch_time": punch_time,
                        "restore_at": self._session["restore_at"],
                    },
                )
            self._schedule_locked()

    async def _restore_worker(self, session_id: str) -> None:
        current_task = asyncio.current_task()
        try:
            while True:
                async with self._get_lock():
                    if not self._session or self._session.get("id") != session_id:
                        return
                    try:
                        delay = max(
                            0,
                            (
                                self._parse_utc(self._session["restore_at"])
                                - self._utc_now()
                            ).total_seconds(),
                        )
                    except (KeyError, TypeError, ValueError):
                        delay = 0
                if delay:
                    await asyncio.sleep(delay)

                async with self._get_lock():
                    if not self._session or self._session.get("id") != session_id:
                        return
                    session = dict(self._session)
                    value = _ho_chi_minh_now()
                    try:
                        await asyncio.to_thread(device.set_time, value)
                    except DeviceError as exc:
                        self._session["status"] = "retrying"
                        self._session["last_error"] = str(exc)
                        self._session["restore_at"] = (
                            self._utc_now() + timedelta(seconds=RESTORE_RETRY_SECONDS)
                        ).isoformat(timespec="milliseconds")
                        self._persist(self._session)
                        continue
                    self._session = None
                    self._clear_persisted()
                    with db() as conn:
                        audit(
                            conn,
                            "system",
                            "restore_temporary_time",
                            "device",
                            settings.zk_ip,
                            {
                                "value": value,
                                "timezone": "Asia/Ho_Chi_Minh",
                                "reason": "automatic",
                                "session": session,
                            },
                        )
                    return
        except asyncio.CancelledError:
            return
        finally:
            if self._task is current_task:
                self._task = None


temporary_time = TemporaryTimeManager()


@app.on_event("startup")
async def startup() -> None:
    global _app_loop, _live_condition, _live_thread
    init_db()
    _app_loop = asyncio.get_running_loop()
    _live_condition = asyncio.Condition()
    await temporary_time.resume()
    if _live_thread is None or not _live_thread.is_alive():
        _live_stop.clear()
        _live_thread = threading.Thread(
            target=device.live_capture_loop,
            args=(_store_live_attendance, _live_stop),
            name="zkteco-live-capture",
            daemon=True,
        )
        _live_thread.start()


@app.on_event("shutdown")
async def shutdown() -> None:
    try:
        await temporary_time.restore_now("system", "addon_shutdown", only_if_active=True)
    except DeviceError:
        pass
    _live_stop.set()
    device.stop_live_capture()
    if _live_thread is not None:
        _live_thread.join(timeout=3)


def _home_redirect(request: Request) -> str:
    return request.headers.get("x-ingress-path", "").rstrip("/") or "/"


@app.exception_handler(DeviceError)
async def device_error_handler(_: Request, exc: DeviceError) -> Response:
    return Response(
        content=json.dumps({"detail": str(exc)}, ensure_ascii=False),
        status_code=503,
        media_type="application/json",
    )


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> Response:
    ingress_path = request.headers.get("x-ingress-path", "").rstrip("/")
    base_path = f"{ingress_path}/" if ingress_path else "/"
    if settings.auth_disabled:
        try:
            current_user(request)
        except HTTPException as exc:
            return HTMLResponse(
                "Chỉ có thể mở Add-on qua Home Assistant Ingress.",
                status_code=exc.status_code,
            )
    elif not has_admin():
        return templates.TemplateResponse(request, "setup.html", {"base_path": base_path})
    else:
        try:
            current_user(request)
        except HTTPException:
            return templates.TemplateResponse(request, "login.html", {"base_path": base_path})
    return templates.TemplateResponse(
        request,
        "index.html",
        {"device_ip": settings.zk_ip, "base_path": base_path,
         "auth_disabled": settings.auth_disabled},
    )


@app.post("/setup")
def setup_admin(
    request: Request, username: str = Form(...), password: str = Form(...),
    confirm_password: str = Form(...)
) -> Response:
    if settings.auth_disabled:
        return RedirectResponse(_home_redirect(request), status_code=303)
    if has_admin():
        return RedirectResponse(_home_redirect(request), status_code=303)
    username = username.strip()
    if len(username) < 3 or len(password) < 8 or password != confirm_password:
        return RedirectResponse(f"{_home_redirect(request)}?setup_error=1", status_code=303)
    with db() as conn:
        conn.execute(
            "INSERT INTO admins(username, password_hash, created_at) VALUES(?,?,?)",
            (username, hash_password(password), now_iso()),
        )
        audit(conn, username, "setup", "admin", username)
    response = RedirectResponse(_home_redirect(request), status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        create_token(username),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path=_home_redirect(request),
    )
    return response


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)) -> Response:
    if settings.auth_disabled:
        return RedirectResponse(_home_redirect(request), status_code=303)
    login_name = username.strip()
    login_key = login_name.lower()
    if not login_allowed(login_key):
        return RedirectResponse(f"{_home_redirect(request)}?login_error=rate", status_code=303)
    with db() as conn:
        admin = conn.execute(
            "SELECT username, password_hash FROM admins WHERE username=?", (login_name,)
        ).fetchone()
        if not admin or not verify_password(password, admin["password_hash"]):
            record_login_failure(login_key)
            return RedirectResponse(f"{_home_redirect(request)}?login_error=1", status_code=303)
        clear_login_failures(login_key)
        audit(conn, admin["username"], "login", "session")
    response = RedirectResponse(_home_redirect(request), status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        create_token(admin["username"]),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path=_home_redirect(request),
    )
    return response


@app.post("/api/logout")
def logout(request: Request, username: str = Depends(current_user)) -> Response:
    with db() as conn:
        audit(conn, username, "logout", "session")
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path=_home_redirect(request))
    return response


@app.get("/api/me")
def get_me(username: str = Depends(current_user)) -> dict[str, str]:
    return {"username": username}


@app.get("/api/dashboard")
def dashboard(username: str = Depends(current_user)) -> dict[str, Any]:
    del username
    today = _ho_chi_minh_now().date().isoformat()
    with db() as conn:
        employees = conn.execute("SELECT COUNT(*) FROM employees WHERE active=1").fetchone()[0]
        punches_today = conn.execute(
            """
            SELECT COUNT(*) FROM attendance a
            LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
            WHERE substr(COALESCE(c.corrected_time,a.timestamp),1,10)=?
            """,
            (today,),
        ).fetchone()[0]
        corrected = conn.execute("SELECT COUNT(*) FROM corrections WHERE active=1").fetchone()[0]
        last_sync_row = conn.execute(
            "SELECT value FROM app_state WHERE key='last_sync'"
        ).fetchone()
        recent = [dict(row) for row in conn.execute(
            """
            SELECT a.id, a.user_id, COALESCE(e.name, '') AS name,
                   a.timestamp AS original_time,
                   COALESCE(c.corrected_time, a.timestamp) AS effective_time,
                   a.punch, CASE WHEN c.id IS NULL THEN 0 ELSE 1 END AS corrected
            FROM attendance a
            LEFT JOIN employees e ON e.user_id=a.user_id
            LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
            ORDER BY effective_time DESC LIMIT 8
            """
        ).fetchall()]
    return {
        "employees": employees,
        "punches_today": punches_today,
        "corrections": corrected,
        "last_sync": last_sync_row["value"] if last_sync_row else None,
        "recent": recent,
    }


@app.get("/api/device/status")
async def device_status(username: str = Depends(current_user)) -> dict[str, Any]:
    del username
    return await asyncio.to_thread(device.status)


def _persist_attendance_items(
    conn: sqlite3.Connection, items: list[Any], synced_at: str
) -> int:
    inserted = 0
    for item in items:
        timestamp = item.timestamp.isoformat(sep=" ", timespec="seconds")
        source_key = attendance_source_key(item.user_id, timestamp)
        result = conn.execute(
            """
            INSERT OR IGNORE INTO attendance(source_key,user_id,device_uid,timestamp,status,punch,synced_at)
            VALUES(?,?,?,?,?,?,?)
            """,
            (
                source_key,
                str(item.user_id),
                int(getattr(item, "uid", 0) or 0),
                timestamp,
                int(item.status or 0),
                int(item.punch or 0),
                synced_at,
            ),
        )
        inserted += result.rowcount
    return inserted


def _discard_background_result(future: Any) -> None:
    if not future.cancelled():
        future.exception()


async def _notify_live_attendance(user_id: str, punch_time: datetime) -> None:
    global _live_revision
    if _live_condition is not None:
        async with _live_condition:
            _live_revision += 1
            _live_condition.notify_all()
    await temporary_time.notify_punch(user_id, punch_time)


def _store_live_attendance(item: Any) -> None:
    synced_at = now_iso()
    with db() as conn:
        inserted = _persist_attendance_items(conn, [item], synced_at)
        if inserted:
            conn.execute(
                """
                INSERT INTO app_state(key,value) VALUES('last_live_capture',?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (synced_at,),
            )
    if inserted and _app_loop and _app_loop.is_running():
        future = asyncio.run_coroutine_threadsafe(
            _notify_live_attendance(str(item.user_id), item.timestamp), _app_loop
        )
        future.add_done_callback(_discard_background_result)


def _sync_all() -> dict[str, int]:
    if not _sync_lock.acquire(blocking=False):
        raise SyncInProgress("Đang có một phiên đồng bộ khác chạy")
    try:
        users = device.get_users()
        synced_at = now_iso()
        with db() as conn:
            conn.execute("UPDATE employees SET active=0")
            for user in users:
                device_uid = int(user.uid)
                user_id = str(user.user_id)
                conflict = conn.execute(
                    "SELECT id,user_id FROM employees WHERE device_uid=?",
                    (device_uid,),
                ).fetchone()
                if conflict and str(conflict["user_id"]) != user_id:
                    conn.execute(
                        "UPDATE employees SET device_uid=?,active=0 WHERE id=?",
                        (-(1_000_000_000 + int(conflict["id"])), int(conflict["id"])),
                    )
                conn.execute(
                    """
                    INSERT INTO employees(device_uid,user_id,name,privilege,group_id,card,active,synced_at)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        device_uid=excluded.device_uid, name=excluded.name,
                        privilege=excluded.privilege, group_id=excluded.group_id,
                        card=excluded.card, active=1, synced_at=excluded.synced_at
                    """,
                    (
                        device_uid,
                        user_id,
                        str(user.name or ""),
                        int(user.privilege or 0),
                        str(user.group_id or ""),
                        int(user.card or 0),
                        1,
                        synced_at,
                    ),
                )
        attendance = device.get_attendance()
        attendance_count = len(attendance)
        with db() as conn:
            inserted = _persist_attendance_items(conn, attendance, synced_at)
            conn.execute(
                "INSERT INTO app_state(key,value) VALUES('last_sync',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (synced_at,),
            )
        return {"users": len(users), "attendance": attendance_count, "inserted": inserted}
    finally:
        _sync_lock.release()


@app.post("/api/sync")
async def sync_device(username: str = Depends(current_user)) -> dict[str, int]:
    try:
        result = await asyncio.to_thread(_sync_all)
    except SyncInProgress as exc:
        raise HTTPException(409, str(exc)) from exc
    with db() as conn:
        audit(conn, username, "sync", "device", settings.zk_ip, result)
    return result


@app.get("/api/employees")
def list_employees(
    q: str = "", username: str = Depends(current_user)
) -> list[dict[str, Any]]:
    del username
    pattern = f"%{q.strip()}%"
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id, device_uid, user_id, name, privilege, group_id, card, active, synced_at
            FROM employees
            WHERE active=1 AND (name LIKE ? OR user_id LIKE ?)
            ORDER BY CAST(user_id AS INTEGER), user_id
            """,
            (pattern, pattern),
        ).fetchall()
    return [dict(row) for row in rows]


def _attendance_where(start: date | None, end: date | None, q: str) -> tuple[str, list[Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if start:
        clauses.append("date(COALESCE(c.corrected_time,a.timestamp)) >= date(?)")
        params.append(start.isoformat())
    if end:
        clauses.append("date(COALESCE(c.corrected_time,a.timestamp)) <= date(?)")
        params.append(end.isoformat())
    if q.strip():
        clauses.append("(a.user_id LIKE ? OR e.name LIKE ?)")
        params.extend([f"%{q.strip()}%", f"%{q.strip()}%"])
    return " AND ".join(clauses), params


@app.get("/api/attendance")
def list_attendance(
    start: date | None = None,
    end: date | None = None,
    q: str = "",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=10, le=200),
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    where, params = _attendance_where(start, end, q)
    with db() as conn:
        total = conn.execute(
            f"""
            SELECT COUNT(*) FROM attendance a
            LEFT JOIN employees e ON e.user_id=a.user_id AND e.active=1
            LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
            WHERE {where}
            """,
            params,
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT a.id, a.user_id, a.device_uid, COALESCE(e.name,'') AS name,
                   a.timestamp AS original_time, a.status, a.punch,
                   c.id AS correction_id, c.corrected_time, c.corrected_punch, c.reason,
                   COALESCE(c.corrected_time,a.timestamp) AS effective_time,
                   COALESCE(c.corrected_punch,a.punch) AS effective_punch,
                   CASE WHEN instr(a.source_key, ':') > 0 THEN 'local_history' ELSE 'device' END AS source
            FROM attendance a
            LEFT JOIN employees e ON e.user_id=a.user_id AND e.active=1
            LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
            WHERE {where}
            ORDER BY effective_time DESC
            LIMIT ? OFFSET ?
            """,
            params + [limit, (page - 1) * limit],
        ).fetchall()
    return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit}


@app.get("/api/attendance/range")
def attendance_data_range(username: str = Depends(current_user)) -> dict[str, Any]:
    del username
    with db() as conn:
        row = conn.execute(
            """
            SELECT MIN(COALESCE(c.corrected_time,a.timestamp)) AS min_time,
                   MAX(COALESCE(c.corrected_time,a.timestamp)) AS max_time,
                   COUNT(*) AS total,
                   COUNT(DISTINCT substr(COALESCE(c.corrected_time,a.timestamp),1,10)) AS total_days
            FROM attendance a
            LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
            """
        ).fetchone()
        last_sync = conn.execute(
            "SELECT value FROM app_state WHERE key='last_sync'"
        ).fetchone()
    return {
        "min_time": row["min_time"],
        "max_time": row["max_time"],
        "total": row["total"],
        "total_days": row["total_days"],
        "last_sync": last_sync["value"] if last_sync else None,
    }


def _live_attendance_snapshot(after_id: int | None) -> dict[str, Any]:
    with db() as conn:
        latest_id = int(conn.execute("SELECT COALESCE(MAX(id),0) FROM attendance").fetchone()[0])
        rows = []
        if after_id is not None:
            rows = conn.execute(
                """
                SELECT a.id,a.user_id,COALESCE(e.name,'') AS name,a.timestamp,a.status,a.punch
                FROM attendance a
                LEFT JOIN employees e ON e.user_id=a.user_id AND e.active=1
                WHERE a.id>? ORDER BY a.id ASC LIMIT 50
                """,
                (after_id,),
            ).fetchall()
    return {
        "latest_id": latest_id,
        "items": [dict(row) for row in rows],
        "capture": device.live_status(),
    }


@app.get("/api/attendance/live")
async def live_attendance_updates(
    after_id: int | None = Query(default=None, ge=0),
    wait_seconds: float = Query(default=0, alias="wait", ge=0, le=20),
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    revision = _live_revision
    snapshot = _live_attendance_snapshot(after_id)
    if (
        after_id is not None
        and not snapshot["items"]
        and wait_seconds > 0
        and _live_condition is not None
    ):
        try:
            async with _live_condition:
                if revision == _live_revision:
                    await asyncio.wait_for(_live_condition.wait(), timeout=wait_seconds)
        except (TimeoutError, asyncio.TimeoutError):
            # Python 3.9 (iSH) ném asyncio.TimeoutError, Python >= 3.11 đổi thành TimeoutError.
            pass
        snapshot = _live_attendance_snapshot(after_id)
    return snapshot


def _timesheet_filters(
    start: date | None, end: date | None, q: str, exact_user_id: str | None = None
) -> tuple[list[str], list[Any]]:
    clauses = ["1=1"]
    params: list[Any] = []
    if start:
        clauses.append("date(COALESCE(c.corrected_time,a.timestamp)) >= date(?)")
        params.append(start.isoformat())
    if end:
        clauses.append("date(COALESCE(c.corrected_time,a.timestamp)) <= date(?)")
        params.append(end.isoformat())
    if q.strip():
        clauses.append("(a.user_id LIKE ? OR e.name LIKE ?)")
        params.extend([f"%{q.strip()}%", f"%{q.strip()}%"])
    if exact_user_id is not None:
        clauses.append("a.user_id = ?")
        params.append(exact_user_id)
    return clauses, params


def _timesheet_rows(
    conn: sqlite3.Connection, start: date | None, end: date | None, q: str,
    exact_user_id: str | None = None,
    keys: list[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    clauses, params = _timesheet_filters(start, end, q, exact_user_id)
    if keys is not None:
        if not keys:
            return []
        clauses.append("(" + " OR ".join(
            "(a.user_id=? AND substr(COALESCE(c.corrected_time,a.timestamp),1,10)=?)"
            for _ in keys
        ) + ")")
        for user_id, work_date in keys:
            params.extend([user_id, work_date])
    rows = conn.execute(
        f"""
        SELECT a.id, a.user_id, COALESCE(e.name,'') AS name, a.source_key, a.punch,
               a.timestamp AS original_time,
               COALESCE(c.corrected_time,a.timestamp) AS effective_time,
               c.id AS correction_id, c.reason
        FROM attendance a
        LEFT JOIN employees e ON e.user_id=a.user_id AND e.active=1
        LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
        WHERE {' AND '.join(clauses)}
        ORDER BY effective_time ASC
        """,
        params,
    ).fetchall()
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in rows:
        item = dict(raw)
        work_date = str(item["effective_time"])[:10]
        key = (str(item["user_id"]), work_date)
        punch = {
            "id": item["id"],
            "effective_time": item["effective_time"],
            "corrected": item["correction_id"] is not None,
            "reason": item["reason"],
            "source": "local_history" if ":" in str(item["source_key"]) else "device",
            "punch": item["punch"],
        }
        if key not in groups:
            groups[key] = {
                "user_id": item["user_id"],
                "name": item["name"],
                "work_date": work_date,
                "events": [punch],
            }
        else:
            groups[key]["events"].append(punch)
    for group in groups.values():
        events = group.pop("events")
        group["punches"] = events
        group["total_punches"] = len(events)
        group["check_in"] = events[0]
        group["check_out"] = events[-1] if len(events) > 1 and len(events) % 2 == 0 else None
        group["unpaired_punch"] = events[-1] if len(events) % 2 else None
        group["work_seconds"] = _work_seconds(group)
        group["break_seconds"] = _break_seconds(group)
    return sorted(
        groups.values(),
        key=lambda item: (
            item["work_date"],
            (item["check_in"] or item["check_out"])["effective_time"],
        ),
        reverse=True,
    )


def _timesheet_page_keys(
    conn: sqlite3.Connection, start: date | None, end: date | None, q: str,
    limit: int, offset: int,
) -> tuple[int, list[tuple[str, str]]]:
    clauses, params = _timesheet_filters(start, end, q)
    from_sql = """
        FROM attendance a
        LEFT JOIN employees e ON e.user_id=a.user_id AND e.active=1
        LEFT JOIN corrections c ON c.attendance_id=a.id AND c.active=1
    """
    group_sql = "GROUP BY a.user_id, substr(COALESCE(c.corrected_time,a.timestamp),1,10)"
    total = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT 1 {from_sql} WHERE {' AND '.join(clauses)} {group_sql})",
        params,
    ).fetchone()[0]
    rows = conn.execute(
        f"""
        SELECT a.user_id,
               substr(COALESCE(c.corrected_time,a.timestamp),1,10) AS work_date,
               MIN(COALESCE(c.corrected_time,a.timestamp)) AS first_time
        {from_sql}
        WHERE {' AND '.join(clauses)}
        {group_sql}
        ORDER BY work_date DESC, first_time DESC
        LIMIT ? OFFSET ?
        """,
        params + [limit, offset],
    ).fetchall()
    return int(total), [(str(row["user_id"]), str(row["work_date"])) for row in rows]


@app.get("/api/timesheet")
def list_timesheet(
    start: date | None = None,
    end: date | None = None,
    q: str = "",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1),
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    # Backward compatible with cached v1.x/v2.0.0 mobile clients that sent 5000.
    limit = min(limit, 200)
    offset = (page - 1) * limit
    with db() as conn:
        total, keys = _timesheet_page_keys(conn, start, end, q, limit, offset)
        rows = _timesheet_rows(conn, start, end, q, keys=keys)
    return {
        "items": rows,
        "total": total,
        "page": page,
        "limit": limit,
    }


def _month_bounds(month: str) -> tuple[date, date]:
    try:
        start = date.fromisoformat(f"{month}-01")
    except ValueError as exc:
        raise HTTPException(422, "Tháng phải có định dạng YYYY-MM") from exc
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


@app.get("/api/employees/{employee_id}/timesheet")
def employee_month_timesheet(
    employee_id: int,
    month: str = Query(pattern=r"^\d{4}-\d{2}$"),
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    start, end = _month_bounds(month)
    with db() as conn:
        employee = row_dict(conn.execute(
            "SELECT id,user_id,name,device_uid FROM employees WHERE id=? AND active=1",
            (employee_id,),
        ).fetchone())
        if not employee:
            raise HTTPException(404, "Không tìm thấy nhân viên")
        rows = _timesheet_rows(conn, start, end, "", employee["user_id"])
    return {
        "employee": employee,
        "month": month,
        "items": rows,
        "work_days": len(rows),
        "total_punches": sum(row["total_punches"] for row in rows),
        "total_work_seconds": sum(row["work_seconds"] for row in rows),
    }


@app.post("/api/attendance/{attendance_id}/correction")
def correct_attendance(
    attendance_id: int, data: CorrectionInput, username: str = Depends(current_user)
) -> dict[str, Any]:
    with db() as conn:
        original = row_dict(conn.execute("SELECT * FROM attendance WHERE id=?", (attendance_id,)).fetchone())
        if not original:
            raise HTTPException(404, "Không tìm thấy bản ghi chấm công")
        conn.execute("UPDATE corrections SET active=0 WHERE attendance_id=? AND active=1", (attendance_id,))
        cursor = conn.execute(
            """
            INSERT INTO corrections(attendance_id,corrected_time,corrected_punch,reason,active,created_by,created_at)
            VALUES(?,?,?,?,1,?,?)
            """,
            (attendance_id, data.corrected_time.isoformat(sep=" ", timespec="seconds"),
             data.corrected_punch, data.reason.strip(), username, now_iso()),
        )
        audit(conn, username, "correct", "attendance", attendance_id,
              {"original_time": original["timestamp"], "corrected_time": data.corrected_time,
               "corrected_punch": data.corrected_punch, "reason": data.reason.strip()})
    return {"id": cursor.lastrowid, "attendance_id": attendance_id}


@app.delete("/api/attendance/{attendance_id}/correction", status_code=204)
def remove_correction(attendance_id: int, username: str = Depends(current_user)) -> Response:
    with db() as conn:
        correction = row_dict(conn.execute(
            "SELECT * FROM corrections WHERE attendance_id=? AND active=1", (attendance_id,)
        ).fetchone())
        if not correction:
            raise HTTPException(404, "Bản ghi chưa có điều chỉnh")
        conn.execute("UPDATE corrections SET active=0 WHERE id=?", (correction["id"],))
        audit(conn, username, "revert", "attendance", attendance_id,
              {"correction_id": correction["id"], "reason": correction["reason"]})
    return Response(status_code=204)


def _report_bounds(period: str, value: str) -> tuple[date, date, str]:
    today = _ho_chi_minh_now().date()
    if period == "day":
        try:
            selected = date.fromisoformat(value or today.isoformat())
        except ValueError as exc:
            raise HTTPException(422, "Ngày phải có định dạng YYYY-MM-DD") from exc
        return selected, selected, selected.isoformat()
    if period == "month":
        selected = value or today.strftime("%Y-%m")
        start, end = _month_bounds(selected)
        return start, end, selected
    if period == "year":
        selected = value or str(today.year)
        if not selected.isdigit() or not 2000 <= int(selected) <= 2100:
            raise HTTPException(422, "Năm phải nằm trong khoảng 2000–2100")
        year = int(selected)
        return date(year, 1, 1), date(year, 12, 31), selected
    raise HTTPException(422, "Phạm vi xuất phải là day, month hoặc year")


def _work_seconds(row: dict[str, Any]) -> int:
    timestamps = [
        datetime.fromisoformat(str(item["effective_time"]).replace(" ", "T"))
        for item in row["punches"]
    ]
    total = 0
    for index in range(0, len(timestamps) - 1, 2):
        seconds = int((timestamps[index + 1] - timestamps[index]).total_seconds())
        if 0 < seconds <= 24 * 60 * 60:
            total += seconds
    return total


def _break_seconds(row: dict[str, Any]) -> int:
    timestamps = [
        datetime.fromisoformat(str(item["effective_time"]).replace(" ", "T"))
        for item in row["punches"]
    ]
    total = 0
    for index in range(2, len(timestamps) - 1, 2):
        seconds = int((timestamps[index] - timestamps[index - 1]).total_seconds())
        if 0 < seconds <= 24 * 60 * 60:
            total += seconds
    return total


def _duration_text(seconds: int) -> str:
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes = remainder // 60
    return f"{hours:02d}:{minutes:02d}"


def _csv_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.lstrip(" \t\r\n")
    if value.startswith(("\t", "\r", "\n")) or stripped.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _csv_row(values: list[Any]) -> list[Any]:
    return [_csv_safe(value) for value in values]


@app.get("/api/reports/attendance.csv")
def export_attendance_report(
    period: str = Query(default="month", pattern=r"^(day|month|year)$"),
    value: str = "",
    username: str = Depends(current_user),
) -> StreamingResponse:
    start, end, selected = _report_bounds(period, value)
    with db() as conn:
        daily_rows = _timesheet_rows(conn, start, end, "")
        employees = [dict(row) for row in conn.execute(
            "SELECT user_id,name FROM employees WHERE active=1 ORDER BY CAST(user_id AS INTEGER),user_id"
        ).fetchall()]
        audit(
            conn,
            username,
            "export",
            "attendance_report",
            details={"period": period, "value": selected, "daily_rows": len(daily_rows)},
        )

    identities = {str(item["user_id"]): item["name"] for item in employees}
    for row in daily_rows:
        identities.setdefault(str(row["user_id"]), row["name"])

    if period == "day":
        by_user = {str(row["user_id"]): row for row in daily_rows}
        for user_id, name in identities.items():
            if user_id not in by_user:
                daily_rows.append({
                    "user_id": user_id,
                    "name": name,
                    "work_date": start.isoformat(),
                    "check_in": None,
                    "check_out": None,
                    "unpaired_punch": None,
                    "total_punches": 0,
                    "punches": [],
                })

    daily_rows.sort(key=lambda item: (item["work_date"], str(item["user_id"])))
    month_keys: list[str] = []
    if period == "month":
        month_keys = [start.strftime("%Y-%m")]
    elif period == "year":
        month_keys = [f"{start.year}-{month:02d}" for month in range(1, 13)]

    summaries: dict[tuple[str, str], dict[str, int]] = {
        (user_id, month): {"days": 0, "seconds": 0}
        for month in month_keys
        for user_id in identities
    }
    calculated_rows: list[tuple[dict[str, Any], int]] = []
    for row in daily_rows:
        seconds = _work_seconds(row)
        calculated_rows.append((row, seconds))
        month = str(row["work_date"])[:7]
        key = (str(row["user_id"]), month)
        if key in summaries and row["total_punches"]:
            summaries[key]["days"] += 1
            summaries[key]["seconds"] += seconds

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(_csv_row([
        "Loại dòng", "Mã nhân viên", "Họ tên", "Ngày", "Tháng",
        "Giờ vào", "Giờ ra", "Số lượt chấm", "Lượt chưa ghép",
        "Giờ công ngày (HH:MM)", "Giờ công ngày (thập phân)",
        "Số ngày có chấm", "Tổng giờ tháng (HH:MM)", "Tổng giờ tháng (thập phân)",
    ]))
    for row, seconds in calculated_rows:
        writer.writerow(_csv_row([
            "CHI TIẾT NGÀY", row["user_id"], row["name"], row["work_date"],
            str(row["work_date"])[:7],
            str(row["check_in"]["effective_time"])[11:19] if row["check_in"] else "",
            str(row["check_out"]["effective_time"])[11:19] if row["check_out"] else "",
            row["total_punches"], row["total_punches"] % 2,
            _duration_text(seconds), f"{seconds / 3600:.2f}", "", "", "",
        ]))
    for month in month_keys:
        for user_id, name in identities.items():
            summary = summaries[(user_id, month)]
            writer.writerow(_csv_row([
                "TỔNG THÁNG", user_id, name, "", month, "", "", "", "", "", "",
                summary["days"], _duration_text(summary["seconds"]),
                f"{summary['seconds'] / 3600:.2f}",
            ]))

    filename = f"bao-cao-cham-cong-{period}-{selected}.csv"
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/device/time")
async def get_device_time(username: str = Depends(current_user)) -> dict[str, str]:
    del username
    value = await asyncio.to_thread(device.get_time)
    return {"value": value.isoformat(sep=" ", timespec="seconds")}


@app.post("/api/device/time")
async def set_device_time(data: TimeInput, username: str = Depends(current_user)) -> dict[str, Any]:
    value = _normalize_device_time(data.value or _ho_chi_minh_now())
    # Security boundary: only the new time crosses into the ZKTeco command layer.
    # The web actor/session remains local and is used only by the audit record below.
    session = None
    cancelled_temporary = False
    if data.temporary:
        session = await temporary_time.start(
            preset_id=None,
            name="Đặt giờ từ Tổng quan",
            source="dashboard",
            target_time=value,
            duration_seconds=data.restore_after_seconds,
            restore_on_punch=data.restore_on_punch,
            post_punch_delay_seconds=data.post_punch_delay_seconds,
            actor=username,
        )
    else:
        cancelled_temporary = await temporary_time.set_permanent(value)
    with db() as conn:
        audit(
            conn,
            username,
            "set_time",
            "device",
            settings.zk_ip,
            {
                "value": value,
                "temporary": data.temporary,
                "restore_after_seconds": data.restore_after_seconds,
                "restore_on_punch": data.restore_on_punch and data.temporary,
                "post_punch_delay_seconds": data.post_punch_delay_seconds,
                "cancelled_temporary_session": cancelled_temporary,
                "session_id": session["session_id"] if session else None,
            },
        )
    return {
        "value": value.isoformat(sep=" ", timespec="seconds"),
        "temporary": data.temporary,
        "session": session,
    }


@app.post("/api/device/time/ho-chi-minh")
async def sync_ho_chi_minh_time(username: str = Depends(current_user)) -> dict[str, str]:
    value = _ho_chi_minh_now()
    # Never forward username, cookies, headers, or other web identity to the device.
    cancelled_temporary = await temporary_time.set_permanent(value)
    with db() as conn:
        audit(conn, username, "set_time", "device", settings.zk_ip,
              {"value": value, "timezone": "Asia/Ho_Chi_Minh", "utc_offset": "+07:00",
               "cancelled_temporary_session": cancelled_temporary})
    return {
        "value": value.isoformat(sep=" ", timespec="seconds"),
        "timezone": "Asia/Ho_Chi_Minh",
        "utc_offset": "+07:00",
    }


@app.get("/api/device/time/temporary")
async def temporary_time_status(username: str = Depends(current_user)) -> dict[str, Any]:
    del username
    return await temporary_time.status()


@app.post("/api/device/time/temporary/restore")
async def restore_temporary_time(username: str = Depends(current_user)) -> dict[str, Any]:
    return await temporary_time.restore_now(username, "manual")


def _preset_device_time(value: datetime) -> datetime:
    return _normalize_device_time(value)


def _time_preset_payload(preset: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(preset["id"]),
        "name": preset["name"],
        "value": preset.get("value", preset.get("target_time")),
        "temporary": bool(preset.get("is_temporary", preset.get("temporary", 0))),
        "restore_after_seconds": int(preset.get("restore_after_seconds", 10)),
        "restore_on_punch": bool(preset.get("restore_on_punch", 0)),
        "post_punch_delay_seconds": int(preset.get("post_punch_delay_seconds", 3)),
        "created_by": preset.get("created_by"),
        "created_at": preset.get("created_at"),
    }


@app.get("/api/device/time-presets")
def list_time_presets(username: str = Depends(current_user)) -> dict[str, Any]:
    del username
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id,name,target_time AS value,is_temporary,restore_after_seconds,
                   restore_on_punch,post_punch_delay_seconds,created_by,created_at
            FROM time_presets ORDER BY id DESC
            """
        ).fetchall()
    return {"items": [_time_preset_payload(dict(row)) for row in rows], "total": len(rows)}


@app.post("/api/device/time-presets", status_code=201)
def create_time_preset(
    data: TimePresetInput, username: str = Depends(current_user)
) -> dict[str, Any]:
    name = data.name.strip()
    if not name:
        raise HTTPException(422, "Tên nút đặt giờ không được để trống")
    value = _preset_device_time(data.value)
    value_text = value.isoformat(sep=" ", timespec="seconds")
    created_at = now_iso()
    with db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO time_presets(
                name,target_time,is_temporary,restore_after_seconds,
                restore_on_punch,post_punch_delay_seconds,created_by,created_at
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                name,
                value_text,
                int(data.temporary),
                data.restore_after_seconds,
                int(data.restore_on_punch and data.temporary),
                data.post_punch_delay_seconds,
                username,
                created_at,
            ),
        )
        preset_id = int(cursor.lastrowid)
        audit(
            conn,
            username,
            "create_time_preset",
            "time_preset",
            preset_id,
            {
                "name": name,
                "value": value_text,
                "temporary": data.temporary,
                "restore_after_seconds": data.restore_after_seconds,
                "restore_on_punch": data.restore_on_punch and data.temporary,
                "post_punch_delay_seconds": data.post_punch_delay_seconds,
            },
        )
    return _time_preset_payload(
        {
            "id": preset_id,
            "name": name,
            "value": value_text,
            "is_temporary": data.temporary,
            "restore_after_seconds": data.restore_after_seconds,
            "restore_on_punch": data.restore_on_punch and data.temporary,
            "post_punch_delay_seconds": data.post_punch_delay_seconds,
            "created_by": username,
            "created_at": created_at,
        }
    )


@app.put("/api/device/time-presets/{preset_id}")
def update_time_preset(
    preset_id: int,
    data: TimePresetInput,
    username: str = Depends(current_user),
) -> dict[str, Any]:
    name = data.name.strip()
    if not name:
        raise HTTPException(422, "Tên nút đặt giờ không được để trống")
    value = _preset_device_time(data.value)
    value_text = value.isoformat(sep=" ", timespec="seconds")
    with db() as conn:
        preset = row_dict(
            conn.execute(
                """
                SELECT id,name,target_time,is_temporary,restore_after_seconds,
                       restore_on_punch,post_punch_delay_seconds,created_by,created_at
                FROM time_presets WHERE id=?
                """,
                (preset_id,),
            ).fetchone()
        )
        if not preset:
            raise HTTPException(404, "Không tìm thấy nút đặt giờ")
        conn.execute(
            """
            UPDATE time_presets
            SET name=?,target_time=?,is_temporary=?,restore_after_seconds=?,
                restore_on_punch=?,post_punch_delay_seconds=?
            WHERE id=?
            """,
            (
                name,
                value_text,
                int(data.temporary),
                data.restore_after_seconds,
                int(data.restore_on_punch and data.temporary),
                data.post_punch_delay_seconds,
                preset_id,
            ),
        )
        audit(
            conn,
            username,
            "update_time_preset",
            "time_preset",
            preset_id,
            {
                "old_name": preset["name"],
                "old_value": preset["target_time"],
                "name": name,
                "value": value_text,
                "temporary": data.temporary,
                "restore_after_seconds": data.restore_after_seconds,
                "restore_on_punch": data.restore_on_punch and data.temporary,
                "post_punch_delay_seconds": data.post_punch_delay_seconds,
            },
        )
    return _time_preset_payload(
        {
            "id": preset_id,
            "name": name,
            "value": value_text,
            "is_temporary": data.temporary,
            "restore_after_seconds": data.restore_after_seconds,
            "restore_on_punch": data.restore_on_punch and data.temporary,
            "post_punch_delay_seconds": data.post_punch_delay_seconds,
            "created_by": preset["created_by"],
            "created_at": preset["created_at"],
        }
    )


@app.post("/api/device/time-presets/{preset_id}/apply")
async def apply_time_preset(
    preset_id: int, username: str = Depends(current_user)
) -> dict[str, Any]:
    with db() as conn:
        preset = row_dict(
            conn.execute(
                """
                SELECT id,name,target_time,is_temporary,restore_after_seconds,
                       restore_on_punch,post_punch_delay_seconds
                FROM time_presets WHERE id=?
                """,
                (preset_id,),
            ).fetchone()
        )
    if not preset:
        raise HTTPException(404, "Không tìm thấy nút đặt giờ")
    value = _preset_device_time(datetime.fromisoformat(preset["target_time"]))
    is_temporary = bool(preset["is_temporary"])
    session = None
    cancelled_temporary = False
    if is_temporary:
        session = await temporary_time.start(
            preset_id=preset_id,
            name=preset["name"],
            source="preset",
            target_time=value,
            duration_seconds=int(preset["restore_after_seconds"]),
            restore_on_punch=bool(preset["restore_on_punch"]),
            post_punch_delay_seconds=int(preset["post_punch_delay_seconds"]),
            actor=username,
        )
    else:
        cancelled_temporary = await temporary_time.set_permanent(value)
    with db() as conn:
        audit(
            conn,
            username,
            "apply_time_preset",
            "time_preset",
            preset_id,
            {
                "name": preset["name"],
                "value": preset["target_time"],
                "temporary": is_temporary,
                "restore_after_seconds": int(preset["restore_after_seconds"]),
                "restore_on_punch": bool(preset["restore_on_punch"]),
                "post_punch_delay_seconds": int(preset["post_punch_delay_seconds"]),
                "cancelled_temporary_session": cancelled_temporary,
                "session_id": session["session_id"] if session else None,
            },
        )
    return {
        "id": preset_id,
        "name": preset["name"],
        "value": value.isoformat(sep=" ", timespec="seconds"),
        "temporary": is_temporary,
        "session": session,
    }


@app.delete("/api/device/time-presets/{preset_id}", status_code=204)
def delete_time_preset(
    preset_id: int, username: str = Depends(current_user)
) -> Response:
    with db() as conn:
        preset = row_dict(
            conn.execute(
                "SELECT id,name,target_time FROM time_presets WHERE id=?", (preset_id,)
            ).fetchone()
        )
        if not preset:
            raise HTTPException(404, "Không tìm thấy nút đặt giờ")
        conn.execute("DELETE FROM time_presets WHERE id=?", (preset_id,))
        audit(
            conn,
            username,
            "delete_time_preset",
            "time_preset",
            preset_id,
            {"name": preset["name"], "value": preset["target_time"]},
        )
    return Response(status_code=204)


@app.get("/api/device/templates")
async def list_fingerprint_templates(
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    items = await asyncio.to_thread(device.get_templates)
    with db() as conn:
        employees = {
            int(row["device_uid"]): {"user_id": row["user_id"], "name": row["name"]}
            for row in conn.execute(
                "SELECT device_uid,user_id,name FROM employees WHERE active=1"
            ).fetchall()
        }
    for item in items:
        employee = employees.get(item["uid"], {})
        item["user_id"] = employee.get("user_id", str(item["uid"]))
        item["name"] = employee.get("name", "")
    return {
        "items": items,
        "total": len(items),
        "users": len({item["uid"] for item in items}),
    }


@app.get("/api/device/discover")
async def discover_zkteco_devices(
    cidr: str = "",
    username: str = Depends(current_user),
) -> dict[str, Any]:
    # Only the CIDR enters the scanner. Web identity remains local for audit.
    result = await asyncio.to_thread(device.discover, cidr)
    with db() as conn:
        audit(
            conn,
            username,
            "discover_device",
            "network",
            result["cidr"],
            {
                "scanned_hosts": result["scanned_hosts"],
                "open_port_hosts": result["open_port_hosts"],
                "devices_found": len(result["devices"]),
            },
        )
    return result


def _adopt_device_ip(candidate: dict[str, Any], username: str) -> dict[str, Any]:
    """Đổi sang IP máy chấm công vừa dò được và nhớ lại cho lần sau (nếu chạy iOS)."""
    ip = str(candidate["ip"])
    serial = str(candidate.get("serial_number") or "")
    previous_ip = device.set_ip(ip)
    try:
        persisted = persist_zk_ip(ip, serial or None)
    except OSError:
        persisted = False
    status: dict[str, Any] | None = None
    try:
        status = device.status()
    except DeviceError:
        status = None
    with db() as conn:
        audit(
            conn,
            username,
            "auto_connect_device",
            "device",
            ip,
            {
                "previous_ip": previous_ip,
                "serial_number": serial,
                "persisted": persisted,
            },
        )
    return {
        "ip": ip,
        "previous_ip": previous_ip,
        "serial_number": serial,
        "persisted": persisted,
        "platform": candidate.get("platform"),
        "device": status,
    }


@app.post("/api/device/auto-connect")
async def auto_connect_device(
    data: AutoConnectInput, username: str = Depends(current_user)
) -> dict[str, Any]:
    if data.ip.strip():
        candidate = await asyncio.to_thread(device.probe, data.ip.strip())
        adopted = await asyncio.to_thread(_adopt_device_ip, candidate, username)
        return {"adopted": adopted, "candidates": [candidate]}

    result = await asyncio.to_thread(device.discover, data.cidr)
    candidates = list(result["devices"])
    if not candidates:
        # Quét có thể bị mạng chặn (iSH trả ENETUNREACH cho cả dải); thử lại các
        # IP từng kết nối được đã lưu trong ios_config.json trước khi bỏ cuộc.
        known = read_ios_config().get("zk_known_ips")
        if isinstance(known, list):
            for known_ip in known:
                if not isinstance(known_ip, str) or not known_ip.strip():
                    continue
                if known_ip == settings.zk_ip:
                    continue
                try:
                    candidate = await asyncio.to_thread(device.probe, known_ip.strip())
                except DeviceError:
                    continue
                adopted = await asyncio.to_thread(_adopt_device_ip, candidate, username)
                return {"adopted": adopted, "candidates": [candidate], "scanned": result}
    if not candidates:
        message = (
            "Không tìm thấy máy ZKTeco nào trong mạng LAN. Kiểm tra máy đang bật "
            "và nằm cùng mạng với thiết bị này, rồi thử lại."
        )
        if result.get("hint"):
            message = f"{message} {result['hint']}"
        raise HTTPException(404, message)
    chosen = choose_device_candidate(
        candidates, str(read_ios_config().get("zk_serial") or "")
    )
    if chosen is None:
        return {"adopted": None, "candidates": candidates, "scanned": result}
    adopted = await asyncio.to_thread(_adopt_device_ip, chosen, username)
    return {"adopted": adopted, "candidates": [chosen], "scanned": result}


@app.post("/api/device/restart", status_code=204)
async def restart_device(data: ConfirmInput, username: str = Depends(current_user)) -> Response:
    if data.confirmation != "KHOI DONG LAI":
        raise HTTPException(400, "Cụm từ xác nhận không đúng")
    try:
        await asyncio.to_thread(device.restart)
    except DeviceError as exc:
        with db() as conn:
            audit(
                conn,
                username,
                "restart_failed",
                "device",
                settings.zk_ip,
                {"error": str(exc)},
            )
        raise
    with db() as conn:
        audit(conn, username, "restart", "device", settings.zk_ip)
    return Response(status_code=204)


@app.get("/api/audit")
def list_audit(
    page: int = Query(default=1, ge=1), limit: int = Query(default=50, ge=10, le=200),
    username: str = Depends(current_user),
) -> dict[str, Any]:
    del username
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        rows = conn.execute(
            "SELECT id,actor,action,entity_type,entity_id,details,created_at FROM audit_log ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, (page - 1) * limit),
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item["details"])
        items.append(item)
    return {"items": items, "total": total, "page": page, "limit": limit}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
