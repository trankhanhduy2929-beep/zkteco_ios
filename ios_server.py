"""Chạy toàn bộ app Chấm Công ngay trên iPhone (Pyto / a-Shell), không cần máy chủ.

Cách dùng nhanh nhất: copy cả thư mục dự án này vào Pyto trên iPhone, mở ios_server.py
và bấm Run. Server nghe ở http://127.0.0.1:8765, sau đó mở Safari vào địa chỉ đó
(hoặc script tự mở). Khi chuyển sang Safari, Pyto dùng module `background`
(âm thanh nền) để tiến trình không bị iOS treo.

Vì sao file này tồn tại: iOS chỉ cài được gói Python thuần (pure-Python) qua pip,
trong khi FastAPI cần pydantic-core biên dịch bằng Rust nên cài không được.
Thay vì viết lại app, file này dựng các stub tối thiểu cho fastapi/pydantic
(khi không có thư viện thật) rồi gọi trực tiếp các hàm xử lý đã có trong
app/main.py. Nhờ vậy toàn bộ logic (đồng bộ, bảng công, đặt giờ, preset...)
giống hệt bản Home Assistant, và bản Home Assistant không bị thay đổi gì.

Không có fastapi/pydantic ở dạng thư viện thật thì mọi thứ dưới đây chỉ dùng
thư viện chuẩn của Python + module `zk` đi kèm trong thư mục vendor/
(thuần Python, chép từ gói pyzk trên PyPI).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import re
import sys
import threading
import time
import traceback
import types
import urllib.parse
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_vendor = ROOT / "vendor"
if (_vendor / "zk").is_dir() and str(_vendor) not in sys.path:
    sys.path.insert(0, str(_vendor))

HOST = os.getenv("IOS_HOST", "127.0.0.1")
PORT = int(os.getenv("IOS_PORT", "8765"))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# --------------------------------------------------------------------------
# Stub tối thiểu cho fastapi / pydantic (chỉ dùng khi thư viện thật vắng mặt)
# --------------------------------------------------------------------------
class TemplateResult:
    """Kết quả giả lập Jinja2Templates.TemplateResponse ở chế độ stub."""

    def __init__(self, name: str, context: dict):
        self.name = name
        self.context = context


class _StubResponse:
    def __init__(self, content=None, status_code=200, media_type=None, headers=None):
        self.content = content
        self.body = content if isinstance(content, (bytes, str)) else None
        self.status_code = status_code
        self.media_type = media_type
        self.headers = dict(headers or {})
        self.cookies: list[str] = []

    def set_cookie(self, key, value="", max_age=None, httponly=False,
                   samesite=None, secure=False, path="/", **_kw):
        parts = [f"{key}={value}"]
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        parts.append(f"Path={path}")
        if secure:
            parts.append("Secure")
        if httponly:
            parts.append("HttpOnly")
        if samesite:
            parts.append(f"SameSite={samesite.capitalize()}")
        self.cookies.append("; ".join(parts))
        return self

    def delete_cookie(self, key, path="/", **_kw):
        self.cookies.append(
            f"{key}=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=0; Path={path}"
        )
        return self


class _StubRedirect(_StubResponse):
    def __init__(self, url=None, status_code=307, headers=None, **_kw):
        super().__init__(content=None, status_code=status_code)
        self.url = url
        if url:
            self.headers["Location"] = url


class _StubHTTPException(Exception):
    def __init__(self, status_code=None, detail=None, **_kw):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _install_stubs() -> None:
    fastapi = types.ModuleType("fastapi")

    class _FastAPI:
        def __init__(self, **_kw):
            pass

        def add_middleware(self, *_a, **_k):
            pass

        def mount(self, *_a, **_k):
            pass

        def middleware(self, *_a, **_k):
            return lambda fn: fn

        def exception_handler(self, *_a, **_k):
            return lambda fn: fn

        def on_event(self, *_a, **_k):
            return lambda fn: fn

        def _route(self, *_a, **_k):
            return lambda fn: fn

        get = post = put = delete = _route

    def _depends(dep=None):
        return dep

    def _query(default=None, **_kw):
        return default

    def _form(default=None, **_kw):
        return default

    class _Request:
        pass

    fastapi.FastAPI = _FastAPI
    fastapi.HTTPException = _StubHTTPException
    fastapi.Depends = _depends
    fastapi.Query = _query
    fastapi.Form = _form
    fastapi.Request = _Request

    middleware_pkg = types.ModuleType("fastapi.middleware")
    gzip_mod = types.ModuleType("fastapi.middleware.gzip")

    class _GZipMiddleware:
        def __init__(self, *_a, **_k):
            pass

    gzip_mod.GZipMiddleware = _GZipMiddleware
    middleware_pkg.gzip = gzip_mod

    responses = types.ModuleType("fastapi.responses")
    responses.Response = _StubResponse
    responses.HTMLResponse = _StubResponse
    responses.RedirectResponse = _StubRedirect
    responses.StreamingResponse = _StubResponse

    staticfiles = types.ModuleType("fastapi.staticfiles")

    class _StaticFiles:
        def __init__(self, *_a, **_k):
            pass

    staticfiles.StaticFiles = _StaticFiles

    templating = types.ModuleType("fastapi.templating")

    class _Jinja2Templates:
        def __init__(self, directory=None, **_k):
            self.directory = directory

        def TemplateResponse(self, request, name, context=None, **_k):
            return TemplateResult(name, dict(context or {}))

    templating.Jinja2Templates = _Jinja2Templates

    pydantic = types.ModuleType("pydantic")

    class _BaseModel:
        def __init__(self, **kwargs):
            for key, value in kwargs.items():
                setattr(self, key, value)

    def _field(default=None, **_kw):
        return default

    pydantic.BaseModel = _BaseModel
    pydantic.Field = _field

    sys.modules.update({
        "fastapi": fastapi,
        "fastapi.middleware": middleware_pkg,
        "fastapi.middleware.gzip": gzip_mod,
        "fastapi.responses": responses,
        "fastapi.staticfiles": staticfiles,
        "fastapi.templating": templating,
        "pydantic": pydantic,
    })


_force_stub = os.getenv("CHAMCONG_IOS_STUB") == "1"
if _force_stub:
    _install_stubs()
else:
    try:
        import fastapi  # noqa: F401
        import jinja2  # noqa: F401
        import pydantic  # noqa: F401
        import fastapi.templating  # noqa: F401
    except Exception:
        _install_stubs()

import app.main as main_module  # noqa: E402
from app import auth as auth_module  # noqa: E402
from app.config import ROOT_DIR, persist_zk_ip, read_ios_config, settings  # noqa: E402
from app.database import audit, db  # noqa: E402
from app.device import DeviceError, choose_device_candidate, device  # noqa: E402

# Cấu hình máy ZKTeco trên iPhone: file ios_config.json cạnh ios_server.py,
# ví dụ {"zk_ip": "192.168.1.100", "zk_port": 4370, "zk_password": 0, "zk_timeout": 8}
# File tự sinh lần đầu từ cấu hình hiện tại; IP/serial dò được sẽ ghi lại vào đây
# để lần sau mở app tự kết nối, không phải cấu hình lại.
_cfg_file = ROOT / "ios_config.json"
_cfg = read_ios_config()
if not _cfg_file.exists():
    try:
        _cfg_file.write_text(
            json.dumps(
                {
                    "zk_ip": settings.zk_ip,
                    "zk_port": settings.zk_port,
                    "zk_password": settings.zk_password,
                    "zk_timeout": settings.zk_timeout,
                    "zk_force_udp": settings.zk_force_udp,
                    "zk_omit_ping": settings.zk_omit_ping,
                    "zk_serial": "",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"[ios] Không tạo được ios_config.json: {exc}")
for _key in ("zk_ip", "zk_port", "zk_password", "zk_timeout",
             "zk_force_udp", "zk_omit_ping"):
    if _key in _cfg:
        object.__setattr__(settings, _key, _cfg[_key])
_preferred_serial = str(_cfg.get("zk_serial") or "")
# Bản chạy trong iPhone mặc định bỏ qua tạo tài khoản/đăng nhập ("bấm là vô luôn")
# khi file ios_config không đặt "skip_auth": false. Chỉ nên dùng trên iPhone cá
# nhân truy cập localhost; muốn bật lại đăng nhập hãy đặt skip_auth=false.
_env_skip = os.getenv("IOS_SKIP_AUTH")
_skip_auth = (
    _env_skip.strip().lower() in {"1", "true", "yes", "on"}
    if _env_skip is not None
    else _cfg.get("skip_auth", True) is not False
)
if _skip_auth:
    print("[ios] Bỏ qua đăng nhập (skip_auth) cho bản chạy trên iPhone này")
# Mỗi lần nối mới, pyzk chạy lệnh ping hệ thống chờ tới 5 giây (trên iSH còn chậm
# hơn do giả lập) rồi mới bắt tay — bỏ qua trên iOS, bước bắt tay ngay sau đã
# xác minh thiết bị. Đồng thời chờ phản hồi tối đa 4 giây là dư cho mạng LAN.
if not settings.zk_omit_ping:
    print("[ios] Bật zk_omit_ping (bỏ bước ping lúc kết nối máy chấm công)")
object.__setattr__(settings, "zk_omit_ping", True)
try:
    _timeout_value = int(settings.zk_timeout)
except (TypeError, ValueError):
    _timeout_value = 8
if _timeout_value > 4:
    print(f"[ios] Giảm zk_timeout {settings.zk_timeout}s -> 4s cho mạng LAN")
    object.__setattr__(settings, "zk_timeout", 4)
object.__setattr__(settings, "auth_disabled", False)

_loop = asyncio.new_event_loop()
_loop_thread: threading.Thread | None = None


def _start_loop() -> None:
    global _loop_thread

    def _runner() -> None:
        asyncio.set_event_loop(_loop)
        _loop.run_until_complete(main_module.startup())
        _loop.run_forever()

    _loop_thread = threading.Thread(target=_runner, name="ios-event-loop", daemon=True)
    _loop_thread.start()


def _try_known_ips() -> bool:
    """Thử các IP từng kết nối được (lưu trong ios_config.json) trước khi quét LAN."""
    known = read_ios_config().get("zk_known_ips")
    if not isinstance(known, list):
        return False
    for known_ip in known:
        if not isinstance(known_ip, str) or not known_ip.strip():
            continue
        target = known_ip.strip()
        if target == settings.zk_ip:
            continue
        try:
            candidate = device.probe(target)
        except Exception:  # noqa: BLE001
            continue
        serial = str(candidate.get("serial_number") or "")
        previous = device.set_ip(target)
        try:
            persist_zk_ip(target, serial or None)
        except OSError:
            pass
        print(f"[ios] Kết nối được IP đã nhớ {target} (trước: {previous})")
        return True
    return False


def _auto_detect_loop() -> None:
    """IP đã nhớ chết thì tự quét LAN tìm máy ZKTeco, kết nối và ghi nhớ lại."""
    while True:
        try:
            device.status()
            print(f"[ios] Đã kết nối máy ZKTeco tại {settings.zk_ip}")
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[ios] Chưa nối được {settings.zk_ip} ({exc}); đang dò lại trong LAN...")
        try:
            if _try_known_ips():
                return
            result = device.discover("")
            candidate = choose_device_candidate(result["devices"], _preferred_serial)
            if candidate:
                serial = str(candidate.get("serial_number") or "")
                previous = device.set_ip(str(candidate["ip"]))
                try:
                    persisted = persist_zk_ip(str(candidate["ip"]), serial or None)
                except OSError:
                    persisted = False
                with db() as conn:
                    audit(
                        conn,
                        "system",
                        "auto_connect_device",
                        "device",
                        str(candidate["ip"]),
                        {
                            "previous_ip": previous,
                            "serial_number": serial,
                            "persisted": persisted,
                            "source": "startup_scan",
                        },
                    )
                print(
                    f"[ios] Tự dò thấy máy ZKTeco tại {candidate['ip']} "
                    f"(trước: {previous}); đã nhớ cho lần sau: {persisted}"
                )
                return
            print(
                f"[ios] Đã quét {result['scanned_hosts']} IP trong {result['cidr']} "
                f"({result.get('elapsed_seconds', '?')} giây), "
                f"{result['open_port_hosts']} IP mở cổng 4370, "
                f"thấy {len(result['devices'])} máy ZKTeco"
                + (
                    f"; lỗi socket mẫu: {result['first_probe_error']}"
                    if result.get("first_probe_error") and not result["open_port_hosts"]
                    else ""
                )
            )
            if result["devices"]:
                print(
                    "[ios] IPs tìm thấy: "
                    + ", ".join(str(item["ip"]) for item in result["devices"])
                    + " — mở giao diện web, bấm Kết nối ở đúng máy; "
                    "app sẽ nhớ serial cho lần sau."
                )
            elif result.get("hint"):
                print(f"[ios] Gợi ý: {result['hint']}")
            if result.get("local_ip"):
                print(f"[ios] IP của iPhone/iSH trong mạng: {result['local_ip']}")
            print("[ios] 60 giây sau dò lại...")
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(60)


def _suspension_watchdog() -> None:
    """Báo ra console khi tiến trình từng bị iOS đóng băng lúc ở nền.

    Chỉ để chẩn đoán: khoảng cách giữa hai nhịp kiểm tra 5 giây mà vọt lên
    hơn 12 giây nghĩa là toàn bộ tiến trình bị treo trong lúc đó (iSH ở nền),
    nên các yêu cầu từ Safari mới bị trễ.
    """
    last_wall = time.time()
    while True:
        time.sleep(5)
        now = time.time()
        gap = now - last_wall
        last_wall = now
        if gap > 12:
            print(
                f"[ios] Lưu ý: tiến trình vừa bị iOS đóng băng khoảng {gap:.0f} giây "
                "khi ở nền rồi chạy lại"
            )


def _start_suspension_watchdog() -> None:
    threading.Thread(
        target=_suspension_watchdog, name="suspension-watchdog", daemon=True
    ).start()


def _start_auto_detect() -> None:
    threading.Thread(
        target=_auto_detect_loop, name="zk-auto-detect", daemon=True
    ).start()


def _call(fn, /, *args, timeout: float = 120, **kwargs):
    """Gọi hàm xử lý của app/main.py; hàm async chạy trên event-loop riêng."""
    if asyncio.iscoroutinefunction(fn):
        future = asyncio.run_coroutine_threadsafe(fn(*args, **kwargs), _loop)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise
    return fn(*args, **kwargs)


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class CaseInsensitiveDict(dict):
    def get(self, key, default=None):
        return super().get(str(key).lower(), default)


class FakeRequest:
    def __init__(self, headers: dict, cookies: dict, query: dict, path: str):
        self.headers = CaseInsensitiveDict(
            {str(k).lower(): v for k, v in headers.items()}
        )
        self.cookies = cookies
        self.query_params = query
        self.url = types.SimpleNamespace(path=path, scheme="http")


def _fake_request(handler: BaseHTTPRequestHandler, query: dict, path: str) -> FakeRequest:
    cookies = {}
    raw_cookie = handler.headers.get("Cookie", "")
    for part in raw_cookie.split(";"):
        part = part.strip()
        if "=" in part:
            name, value = part.split("=", 1)
            cookies[name.strip()] = value.strip()
    return FakeRequest(dict(handler.headers.items()), cookies, query, path)


def _require_user(handler, query, path) -> str:
    if _skip_auth:
        return "admin"
    try:
        return auth_module.current_user(_fake_request(handler, query, path))
    except Exception as exc:  # stub hoặc FastAPI HTTPException
        status = getattr(exc, "status_code", 401) or 401
        detail = getattr(exc, "detail", None) or "Phiên đăng nhập đã hết hạn"
        raise ApiError(status, str(detail)) from exc


def _to_int(value, field: str, default=None, minimum=None, maximum=None):
    if value is None or value == "":
        return default
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        raise ApiError(422, f"{field} phải là số nguyên") from None
    if minimum is not None and ivalue < minimum:
        raise ApiError(422, f"{field} không hợp lệ")
    if maximum is not None and ivalue > maximum:
        raise ApiError(422, f"{field} không hợp lệ")
    return ivalue


def _to_date(value, field: str):
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ApiError(422, f"{field} phải có định dạng YYYY-MM-DD") from None


def _to_datetime(value, field: str):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(422, f"{field} không hợp lệ") from None


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _int_field(body: dict, name: str, default, minimum, maximum):
    value = body.get(name, default)
    ivalue = _to_int(value, name, default=default, minimum=minimum, maximum=maximum)
    return default if ivalue is None else ivalue


def _time_input(body: dict):
    return main_module.TimeInput(
        value=_to_datetime(body.get("value"), "value"),
        temporary=_to_bool(body.get("temporary", False)),
        restore_after_seconds=_int_field(body, "restore_after_seconds", 10, 3, 300),
        restore_on_punch=_to_bool(body.get("restore_on_punch", False)),
        post_punch_delay_seconds=_int_field(body, "post_punch_delay_seconds", 3, 1, 30),
    )


def _preset_input(body: dict):
    name = str(body.get("name", ""))
    if len(name) > 80:
        raise ApiError(422, "name không hợp lệ")
    value = _to_datetime(body.get("value"), "value")
    if value is None:
        raise ApiError(422, "value không hợp lệ")
    return main_module.TimePresetInput(
        name=name,
        value=value,
        temporary=_to_bool(body.get("temporary", False)),
        restore_after_seconds=_int_field(body, "restore_after_seconds", 10, 3, 300),
        restore_on_punch=_to_bool(body.get("restore_on_punch", False)),
        post_punch_delay_seconds=_int_field(body, "post_punch_delay_seconds", 3, 1, 30),
    )


def _render_template(result: TemplateResult, query: dict) -> bytes:
    text = (ROOT_DIR / "app" / "templates" / result.name).read_text(encoding="utf-8")
    context = dict(result.context)
    context.setdefault("base_path", "/")
    context.setdefault("auth_disabled", False)
    context.setdefault("device_ip", settings.zk_ip)

    def _login_branch(match):
        rate_text, other_text = match.group(1), match.group(2)
        error = query.get("login_error")
        if error == "rate":
            return rate_text
        return other_text if error else ""

    text = re.sub(
        r"\{% if request\.query_params\.get\('login_error'\) == 'rate' %\}(.*?)\{% elif request\.query_params\.get\('login_error'\) %\}(.*?)\{% endif %\}",
        _login_branch,
        text,
        flags=re.S,
    )
    text = re.sub(
        r"\{% if request\.query_params\.get\('setup_error'\) %\}(.*?)\{% endif %\}",
        lambda m: m.group(1) if query.get("setup_error") else "",
        text,
        flags=re.S,
    )
    text = re.sub(
        r"\{% if not auth_disabled %\}(.*?)\{% endif %\}",
        lambda m: "" if context.get("auth_disabled") else m.group(1),
        text,
        flags=re.S,
    )
    text = re.sub(
        r"\{\{\s*(\w+)\s*\}\}",
        lambda m: str(context.get(m.group(1), "")),
        text,
    )
    return text.encode("utf-8")


def _result_payload(result):
    """Chuẩn hoá kết quả hàm xử lý -> (status, headers(list), body bytes, content_type)."""
    if isinstance(result, TemplateResult):
        body = _render_template(result, _result_payload.query)  # type: ignore[attr-defined]
        return 200, [], body, "text/html; charset=utf-8"
    if result is None:
        return 204, [], b"", "application/json"
    if isinstance(result, (dict, list)):
        return 200, [], json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json"
    status = getattr(result, "status_code", 200) or 200
    headers = []
    raw_headers = getattr(result, "headers", None)
    if raw_headers:
        try:
            headers.extend(list(raw_headers.items()))
        except Exception:
            pass
    for cookie in getattr(result, "cookies", []) or []:
        headers.append(("Set-Cookie", cookie))
    body = getattr(result, "body", None)
    if body is None:
        body = getattr(result, "content", None)
    if body is None:
        data = b""
    elif isinstance(body, (bytes, bytearray)):
        data = bytes(body)
    elif isinstance(body, str):
        data = body.encode("utf-8")
    else:
        chunks = []
        for chunk in body:  # StreamingResponse (CSV)
            chunks.append(chunk.encode("utf-8") if isinstance(chunk, str) else bytes(chunk))
        data = b"".join(chunks)
    media = getattr(result, "media_type", None)
    return status, headers, data, media or "text/html; charset=utf-8"


_result_payload.query = {}  # type: ignore[attr-defined]

_STATIC_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".html": "text/html; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".json": "application/json",
    ".svg": "image/svg+xml",
}


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):  # noqa: D102
        exc_type = sys.exc_info()[0]
        if exc_type is not None and issubclass(
            exc_type, (ConnectionResetError, BrokenPipeError)
        ):
            return  # Safari đóng long-poll cũ là chuyện bình thường, không in traceback
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # giữ console Pyto gọn
        if "/api/attendance/live" in getattr(self, "path", ""):
            return  # long-poll lặp mỗi 10 giây, bỏ qua để console sạch và đỡ tốn CPU iSH
        print(f"[ios] {self.command} {self.path} -> {fmt % args if args else fmt}")

    # -- tiện ích gửi phản hồi -------------------------------------------------
    def _send(self, status, body: bytes, content_type="application/json", extra=None):
        try:
            self.send_response(status)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; object-src 'none'; "
                "base-uri 'self'; form-action 'self'",
            )
            path = urlsplit(self.path).path
            if path.startswith("/static/"):
                # File tĩnh có gắn ?v=<version> nên cache được trên iPhone,
                # đỡ tải lại app.js/styles.css ở mỗi lần mở (iSH đọc đĩa rất chậm).
                self.send_header("Cache-Control", "public, max-age=3600")
            elif path == "/" or path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
            if extra:
                for key, value in extra:
                    if key.lower() == "set-cookie":
                        self.send_header(key, value)
                    elif key.lower() in {"content-length", "content-type"}:
                        continue
                    else:
                        self.send_header(key, value)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _send_result(self, result, status_override=None):
        status, headers, body, media = _result_payload(result)
        self._send(status_override or status, body, media, headers)

    # -- đọc body ---------------------------------------------------------------
    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _json_body(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(422, "Dữ liệu JSON không hợp lệ") from None
        return data if isinstance(data, dict) else {}

    def _form_body(self) -> dict:
        raw = self._read_body().decode("utf-8", "replace")
        parsed = parse_qs(raw, keep_blank_values=True)
        return {key: values[0] for key, values in parsed.items()}

    # -- tĩnh ---------------------------------------------------------------------
    def _serve_static(self, url_path: str) -> bool:
        if url_path == "/favicon.ico":
            candidate = ROOT_DIR / "app" / "static" / "apple-touch-icon.png"
        elif url_path.startswith("/static/"):
            rel = url_path[len("/static/"):]
            candidate = ROOT_DIR / "app" / "static" / rel
        else:
            return False
        base = (ROOT_DIR / "app" / "static").resolve()
        target = candidate.resolve()
        if base not in target.parents and target != base:
            return False
        if not target.is_file():
            return False
        data = target.read_bytes()
        self._send(200, data, _STATIC_TYPES.get(target.suffix.lower(), "application/octet-stream"))
        return True

    # -- điều phối ------------------------------------------------------------------
    def _handle(self):
        split = urlsplit(self.path)
        path = split.path.rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(split.query, keep_blank_values=True).items()}
        _result_payload.query = query
        method = self.command
        try:
            if self._serve_static(split.path):
                return
            if path == "/api/health" and method in ("GET", "HEAD"):
                return self._send_json(200, {"status": "ok"})

            if path == "/" and method in ("GET", "HEAD"):
                if _skip_auth:
                    return self._send_result(
                        TemplateResult(
                            "index.html",
                            {
                                "base_path": "/",
                                "device_ip": settings.zk_ip,
                                "auth_disabled": True,
                            },
                        )
                    )
                result = main_module.home(_fake_request(self, query, "/"))
                return self._send_result(result)

            if path == "/setup" and method == "POST":
                form = self._form_body()
                result = main_module.setup_admin(
                    _fake_request(self, query, "/"),
                    username=form.get("username", ""),
                    password=form.get("password", ""),
                    confirm_password=form.get("confirm_password", ""),
                )
                return self._send_result(result)

            if path == "/login" and method == "POST":
                form = self._form_body()
                result = main_module.login(
                    _fake_request(self, query, "/"),
                    username=form.get("username", ""),
                    password=form.get("password", ""),
                )
                return self._send_result(result)

            user = _require_user(self, query, split.path)
            m = main_module

            if path == "/api/me" and method == "GET":
                return self._send_result(_call(m.get_me, username=user))
            if path == "/api/logout" and method == "POST":
                self._read_body()
                return self._send_result(_call(m.logout, _fake_request(self, query, split.path), username=user))
            if path == "/api/dashboard" and method == "GET":
                return self._send_result(_call(m.dashboard, username=user))
            if path == "/api/device/status" and method == "GET":
                return self._send_result(_call(m.device_status, timeout=30, username=user))
            if path == "/api/sync" and method == "POST":
                self._read_body()
                return self._send_result(_call(m.sync_device, timeout=600, username=user))
            if path == "/api/employees" and method == "GET":
                return self._send_result(_call(m.list_employees, q=query.get("q", ""), username=user))
            if path == "/api/attendance/range" and method == "GET":
                return self._send_result(_call(m.attendance_data_range, username=user))
            if path == "/api/attendance/live" and method == "GET":
                after_id = _to_int(query.get("after_id"), "after_id", default=None, minimum=0)
                wait = query.get("wait", "0")
                try:
                    wait_seconds = float(wait)
                except ValueError:
                    raise ApiError(422, "wait phải là số") from None
                if not 0 <= wait_seconds <= 20:
                    raise ApiError(422, "wait không hợp lệ")
                result = _call(m.live_attendance_updates, timeout=60,
                               after_id=after_id, wait_seconds=wait_seconds, username=user)
                return self._send_result(result)
            if path == "/api/attendance" and method == "GET":
                return self._send_result(_call(
                    m.list_attendance,
                    start=_to_date(query.get("start"), "start"),
                    end=_to_date(query.get("end"), "end"),
                    q=query.get("q", ""),
                    page=_to_int(query.get("page"), "page", default=1, minimum=1),
                    limit=_to_int(query.get("limit"), "limit", default=50, minimum=10, maximum=200),
                    username=user,
                ))
            if path == "/api/timesheet" and method == "GET":
                return self._send_result(_call(
                    m.list_timesheet,
                    start=_to_date(query.get("start"), "start"),
                    end=_to_date(query.get("end"), "end"),
                    q=query.get("q", ""),
                    page=_to_int(query.get("page"), "page", default=1, minimum=1),
                    limit=_to_int(query.get("limit"), "limit", default=100, minimum=1),
                    username=user,
                ))
            emp_match = re.fullmatch(r"/api/employees/(\d+)/timesheet", path)
            if emp_match and method == "GET":
                month = query.get("month", "")
                if not re.fullmatch(r"\d{4}-\d{2}", month):
                    raise ApiError(422, "Tháng phải có định dạng YYYY-MM")
                return self._send_result(_call(
                    m.employee_month_timesheet,
                    int(emp_match.group(1)), month=month, username=user,
                ))
            corr_match = re.fullmatch(r"/api/attendance/(\d+)/correction", path)
            if corr_match and method == "POST":
                body = self._json_body()
                reason = str(body.get("reason", ""))
                if len(reason) > 500:
                    raise ApiError(422, "reason không hợp lệ")
                data = m.CorrectionInput(
                    corrected_time=_to_datetime(body.get("corrected_time"), "corrected_time"),
                    corrected_punch=_to_int(body.get("corrected_punch"), "corrected_punch",
                                            default=None, minimum=0, maximum=255),
                    reason=reason,
                )
                if data.corrected_time is None:
                    raise ApiError(422, "corrected_time không hợp lệ")
                return self._send_result(_call(m.correct_attendance, int(corr_match.group(1)), data=data, username=user))
            if corr_match and method == "DELETE":
                self._read_body()
                return self._send_result(_call(m.remove_correction, int(corr_match.group(1)), username=user))
            if path == "/api/reports/attendance.csv" and method == "GET":
                period = query.get("period", "month")
                if period not in {"day", "month", "year"}:
                    raise ApiError(422, "Phạm vi xuất phải là day, month hoặc year")
                return self._send_result(_call(
                    m.export_attendance_report, period=period,
                    value=query.get("value", ""), username=user,
                ))
            if path == "/api/device/time" and method == "GET":
                return self._send_result(_call(m.get_device_time, timeout=15, username=user))
            if path == "/api/device/time" and method == "POST":
                return self._send_result(_call(m.set_device_time, _time_input(self._json_body()), username=user))
            if path == "/api/device/time/ho-chi-minh" and method == "POST":
                self._read_body()
                return self._send_result(_call(m.sync_ho_chi_minh_time, timeout=30, username=user))
            if path == "/api/device/time/temporary" and method == "GET":
                return self._send_result(_call(m.temporary_time_status, username=user))
            if path == "/api/device/time/temporary/restore" and method == "POST":
                self._read_body()
                return self._send_result(_call(m.restore_temporary_time, timeout=30, username=user))
            if path == "/api/device/time-presets" and method == "GET":
                return self._send_result(_call(m.list_time_presets, username=user))
            if path == "/api/device/time-presets" and method == "POST":
                result = _call(m.create_time_preset, _preset_input(self._json_body()), username=user)
                return self._send_result(result, status_override=201)
            preset_match = re.fullmatch(r"/api/device/time-presets/(\d+)(?:/(apply))?", path)
            if preset_match and method == "PUT" and not preset_match.group(2):
                result = _call(m.update_time_preset, int(preset_match.group(1)),
                               _preset_input(self._json_body()), username=user)
                return self._send_result(result)
            if preset_match and method == "POST" and preset_match.group(2):
                self._read_body()
                return self._send_result(_call(m.apply_time_preset, int(preset_match.group(1)), timeout=30, username=user))
            if preset_match and method == "DELETE" and not preset_match.group(2):
                self._read_body()
                return self._send_result(_call(m.delete_time_preset, int(preset_match.group(1)), username=user))
            if path == "/api/device/auto-connect" and method == "POST":
                body = self._json_body()
                cidr = str(body.get("cidr", ""))
                ip = str(body.get("ip", ""))
                if len(cidr) > 64 or len(ip) > 64:
                    raise ApiError(422, "cidr/ip không hợp lệ")
                data = m.AutoConnectInput(cidr=cidr, ip=ip)
                return self._send_result(_call(m.auto_connect_device, data, timeout=600, username=user))
            if path == "/api/device/templates" and method == "GET":
                return self._send_result(_call(m.list_fingerprint_templates, timeout=120, username=user))
            if path == "/api/device/discover" and method == "GET":
                return self._send_result(_call(m.discover_zkteco_devices, timeout=600,
                                                cidr=query.get("cidr", ""), username=user))
            if path == "/api/device/restart" and method == "POST":
                body = self._json_body()
                data = m.ConfirmInput(confirmation=str(body.get("confirmation", "")))
                return self._send_result(_call(m.restart_device, data, timeout=30, username=user))
            if path == "/api/audit" and method == "GET":
                return self._send_result(_call(
                    m.list_audit,
                    page=_to_int(query.get("page"), "page", default=1, minimum=1),
                    limit=_to_int(query.get("limit"), "limit", default=50, minimum=10, maximum=200),
                    username=user,
                ))

            raise ApiError(404, "Không tìm thấy địa chỉ này.")
        except ApiError as exc:
            self._send_json(exc.status, {"detail": exc.detail})
        except DeviceError as exc:
            self._send_json(503, {"detail": str(exc)})
        except Exception as exc:  # stub/FastAPI HTTPException và lỗi bất ngờ
            if isinstance(exc, (TimeoutError, concurrent.futures.TimeoutError)):
                self._send_json(503, {"detail": "Máy chấm công đang bận hoặc không phản hồi kịp. Hãy thử lại sau vài giây."})
                return
            status = getattr(exc, "status_code", None)
            if status:
                detail = getattr(exc, "detail", None) or str(exc)
                self._send_json(int(status), {"detail": detail if isinstance(detail, str) else str(detail)})
            else:
                traceback.print_exc()
                self._send_json(500, {"detail": f"Lỗi nội bộ: {exc}"})

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = _handle


def _pyto_keepalive():
    """Pyto: giữ tiến trình sống khi chuyển sang Safari bằng BackgroundTask."""
    try:
        import background  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        task = background.BackgroundTask()
        task.start()
        print("[ios] Đã bật BackgroundTask của Pyto (chuyển Safari vẫn chạy).")
        return task
    except Exception as exc:  # noqa: BLE001
        print(f"[ios] Không bật được BackgroundTask: {exc}")
        return None


def main() -> None:
    keepalive = _pyto_keepalive()
    _start_loop()
    _start_auto_detect()
    _start_suspension_watchdog()
    server = Server((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"[ios] Chấm Công đang chạy tại {url}")
    print(f"[ios] Máy ZKTeco: {settings.zk_ip}:{settings.zk_port} (đổi trong ios_config.json)")
    print("[ios] Mở Safari vào địa chỉ trên. Bấm Ctrl+C / dừng script để thoát.")
    if keepalive is not None:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n[ios] Đang dừng...")
    finally:
        try:
            _call(main_module.shutdown, timeout=15)
        except Exception:
            pass
        server.shutdown()
        server.server_close()
        if keepalive is not None:
            try:
                keepalive.stop()
            except Exception:
                pass


if __name__ == "__main__":
    main()
