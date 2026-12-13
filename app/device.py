from __future__ import annotations

import ipaddress
import socket
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from time import monotonic, sleep
from typing import Any

from .config import settings


class DeviceError(RuntimeError):
    pass


def _validated_time(value: Any) -> datetime:
    if not isinstance(value, datetime):
        raise DeviceError("Lệnh đặt giờ chỉ nhận giá trị datetime")
    return value


def choose_device_candidate(
    candidates: list[dict[str, Any]], preferred_serial: str = ""
) -> dict[str, Any] | None:
    """Chọn ứng viên khi có nhiều máy: ưu tiên serial đã nhớ, chỉ tự chọn khi duy nhất."""
    if not candidates:
        return None
    if preferred_serial:
        matches = [
            item for item in candidates
            if str(item.get("serial_number") or "") == str(preferred_serial)
        ]
        if len(matches) == 1:
            return matches[0]
    return candidates[0] if len(candidates) == 1 else None


class ZKDevice:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache_lock = threading.Lock()
        self._live_state_lock = threading.Lock()
        self._metadata_cache: dict[str, Any] = {}
        self._metadata_cached_at = 0.0
        self._time_cache: datetime | None = None
        self._time_cached_at = 0.0
        self._cmd_conn: Any = None
        self._cmd_conn_at = 0.0
        self._live_connection = None
        self._live_online = False
        self._live_error = "Chưa khởi động"
        self._live_last_event: str | None = None

    @staticmethod
    def _zk_client(
        ip: str | None = None, timeout: int | None = None, omit_ping: bool | None = None
    ) -> Any:
        try:
            from zk import ZK
        except ImportError as exc:
            raise DeviceError("Chưa cài thư viện pyzk") from exc
        return ZK(
            ip or settings.zk_ip,
            port=settings.zk_port,
            timeout=timeout or settings.zk_timeout,
            password=settings.zk_password,
            force_udp=settings.zk_force_udp,
            ommit_ping=settings.zk_omit_ping if omit_ping is None else omit_ping,
        )

    # Dùng lại một kết nối đã mở cho các lệnh liên tiếp: mỗi lần nối mới tới
    # máy chấm công đều tốn một vòng ping hệ thống + bắt tay, trên iSH/iOS
    # chờ tới vài giây. Kết nối quá lâu không dùng sẽ được tạo lại.
    _COMMAND_CONN_IDLE_SECONDS = 120

    def _drop_command_connection_locked(self) -> None:
        conn = self._cmd_conn
        self._cmd_conn = None
        self._cmd_conn_at = 0.0
        if conn is not None:
            try:
                conn.disconnect()
            except Exception:
                pass

    @contextmanager
    def connection(self) -> Iterator[Any]:
        with self._lock:
            if (
                self._cmd_conn is not None
                and monotonic() - self._cmd_conn_at > self._COMMAND_CONN_IDLE_SECONDS
            ):
                self._drop_command_connection_locked()
            if self._cmd_conn is None:
                try:
                    self._cmd_conn = self._zk_client().connect()
                except Exception as exc:
                    raise DeviceError(f"Không thể thao tác với máy chấm công: {exc}") from exc
                self._cmd_conn_at = monotonic()
            conn = self._cmd_conn
            try:
                yield conn
            except Exception as exc:
                self._drop_command_connection_locked()
                raise DeviceError(f"Không thể thao tác với máy chấm công: {exc}") from exc
            self._cmd_conn_at = monotonic()

    def _cached_time(self, max_age_seconds: float) -> datetime | None:
        with self._cache_lock:
            if self._time_cache is None:
                return None
            elapsed = monotonic() - self._time_cached_at
            if elapsed > max_age_seconds:
                return None
            return self._time_cache + timedelta(seconds=elapsed)

    def _store_time_cache(self, value: datetime) -> None:
        with self._cache_lock:
            self._time_cache = value
            self._time_cached_at = monotonic()

    def _cached_metadata(self, max_age_seconds: float = 900) -> dict[str, Any] | None:
        with self._cache_lock:
            if not self._metadata_cache:
                return None
            if monotonic() - self._metadata_cached_at > max_age_seconds:
                return None
            return dict(self._metadata_cache)

    def _store_metadata_cache(self, value: dict[str, Any]) -> None:
        with self._cache_lock:
            self._metadata_cache = dict(value)
            self._metadata_cached_at = monotonic()

    def status(self) -> dict[str, Any]:
        metadata = self._cached_metadata()
        current_time = self._cached_time(5)
        if metadata is not None and current_time is not None:
            return {
                "online": True,
                "ip": settings.zk_ip,
                "time": current_time.isoformat(sep=" ", timespec="seconds"),
                **metadata,
            }
        with self._lock:
            metadata = self._cached_metadata()
            current_time = self._cached_time(5)
            if metadata is not None and current_time is not None:
                return {
                    "online": True,
                    "ip": settings.zk_ip,
                    "time": current_time.isoformat(sep=" ", timespec="seconds"),
                    **metadata,
                }
            with self.connection() as conn:
                if current_time is None:
                    current_time = conn.get_time()
                if metadata is None:
                    metadata = {
                        "firmware": conn.get_firmware_version(),
                        "platform": conn.get_platform(),
                        "device_name": conn.get_device_name(),
                        "serial_number": conn.get_serialnumber(),
                        "mac": conn.get_mac(),
                    }
                    self._store_metadata_cache(metadata)
        self._store_time_cache(current_time)
        return {
            "online": True,
            "ip": settings.zk_ip,
            "time": current_time.isoformat(sep=" ", timespec="seconds"),
            **metadata,
        }

    def probe(self, ip: str) -> dict[str, Any]:
        """Đọc thông tin thiết bị tại một IP mà không đổi cấu hình đang dùng."""
        target = str(ip).strip()
        if not target:
            raise DeviceError("Chưa có địa chỉ IP để kiểm tra")
        with self._lock:
            conn = None
            try:
                conn = self._zk_client(
                    ip=target, timeout=min(settings.zk_timeout, 5), omit_ping=True
                ).connect()
                return {
                    "ip": target,
                    "port": settings.zk_port,
                    "firmware": conn.get_firmware_version(),
                    "platform": conn.get_platform(),
                    "device_name": conn.get_device_name(),
                    "serial_number": conn.get_serialnumber(),
                    "mac": conn.get_mac(),
                    "time": conn.get_time().isoformat(sep=" ", timespec="seconds"),
                }
            except DeviceError:
                raise
            except Exception as exc:
                raise DeviceError(
                    f"Không đọc được máy ZKTeco tại {target}: {exc}"
                ) from exc
            finally:
                if conn is not None:
                    try:
                        conn.disconnect()
                    except Exception:
                        pass

    def set_ip(self, ip: str) -> str:
        """Đổi IP máy chấm công đang dùng, xoá cache cũ; trả IP trước đó."""
        target = str(ip).strip()
        if not target:
            raise DeviceError("Chưa có địa chỉ IP để kết nối")
        with self._lock:
            previous = settings.zk_ip
            if target == previous:
                return previous
            object.__setattr__(settings, "zk_ip", target)
            self._drop_command_connection_locked()
            with self._cache_lock:
                self._metadata_cache = {}
                self._metadata_cached_at = 0.0
                self._time_cache = None
                self._time_cached_at = 0.0
            with self._live_state_lock:
                self._live_online = False
                self._live_error = "Đang kết nối lại theo IP mới"
            return previous

    def get_time(self, max_age_seconds: float = 5) -> datetime:
        cached = self._cached_time(max_age_seconds)
        if cached is not None:
            return cached
        with self._lock:
            cached = self._cached_time(max_age_seconds)
            if cached is not None:
                return cached
            with self.connection() as conn:
                value = conn.get_time()
        self._store_time_cache(value)
        return value

    def get_users(self) -> list[Any]:
        with self.connection() as conn:
            items = conn.get_users()
            return items if isinstance(items, list) else list(items)

    def get_templates(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [
                {
                    "uid": int(item.uid),
                    "finger_id": int(item.fid),
                    "valid": int(item.valid),
                    "size": int(item.size),
                }
                for item in conn.get_templates()
            ]

    @staticmethod
    def local_ipv4() -> str:
        """IP của máy đang chạy server (dùng UDP, không gửi gói tin nào ra ngoài)."""
        for target in ("192.168.1.1", "10.255.255.255", "8.8.8.8"):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.settimeout(0.3)
                    sock.connect((target, 9))
                    value = sock.getsockname()[0]
                if value and not value.startswith("127."):
                    return str(value)
            except OSError:
                continue
        return ""

    def scan_networks(self, cidr: str = "") -> list[ipaddress.IPv4Network]:
        """Các dải cần quét: dải chỉ định, hoặc dải của máy này + dải của IP đang cấu hình."""
        if cidr.strip():
            raw = [cidr.strip()]
        else:
            raw = []
            local_ip = self.local_ipv4()
            if local_ip:
                raw.append(f"{local_ip}/24")
            raw.append(f"{settings.zk_ip}/24")
        networks: list[ipaddress.IPv4Network] = []
        seen: set[str] = set()
        for item in raw:
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise DeviceError("Dải mạng không hợp lệ; ví dụ 192.168.1.0/24") from exc
            if network.version != 4:
                raise DeviceError("Hiện chỉ hỗ trợ quét mạng IPv4")
            key = str(network)
            if key in seen:
                continue
            seen.add(key)
            networks.append(network)
        total = sum(len(list(network.hosts())) for network in networks)
        if total > 1024:
            raise DeviceError("Dải quét tối đa 1024 địa chỉ (/22); hãy thu hẹp CIDR")
        return networks

    def discover(self, cidr: str = "") -> dict[str, Any]:
        networks = self.scan_networks(cidr)
        hosts: list[str] = []
        for network in networks:
            hosts.extend(str(host) for host in network.hosts())
        started_at = monotonic()
        probe_errors: list[str] = []

        def port_open(ip: str) -> str | None:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.settimeout(1.0)
                    result_code = sock.connect_ex((ip, settings.zk_port))
                    if result_code == 0:
                        return ip
                    if result_code != 111 and len(probe_errors) < 1:
                        # 111 = Connection refused (máy reachable nhưng đóng cổng):
                        # không ghi nhận để tránh nhiễu chẩn đoán. Lỗi khác như
                        # Network unreachable/Permission hiện nguyên văn ra log.
                        probe_errors.append(f"errno {result_code}")
                    return None
            except OSError as exc:
                if len(probe_errors) < 1:
                    probe_errors.append(str(exc))
                return None

        # iSH trả lỗi "Network unreachable" rất nhanh khi bắn quá nhiều kết nối
        # cùng lúc; giữ số luồng vừa phải và thử lại một lượt khi không thấy gì.
        candidates: list[str] = []
        for attempt in range(2):
            probe_errors.clear()
            with ThreadPoolExecutor(max_workers=min(24, max(1, len(hosts)))) as pool:
                candidates = [ip for ip in pool.map(port_open, hosts) if ip]
            if candidates or attempt == 1:
                break
            sleep(0.5)

        devices: list[dict[str, Any]] = []
        for ip in candidates:
            conn = None
            try:
                conn = self._zk_client(ip=ip, timeout=3, omit_ping=True).connect()
                devices.append({
                    "ip": ip,
                    "port": settings.zk_port,
                    "serial_number": conn.get_serialnumber(),
                    "platform": conn.get_platform(),
                    "firmware": conn.get_firmware_version(),
                    "mac": conn.get_mac(),
                    "time": conn.get_time().isoformat(sep=" ", timespec="seconds"),
                })
            except Exception:
                # An open port is not enough to classify a host as ZKTeco.
                continue
            finally:
                if conn is not None:
                    try:
                        conn.disconnect()
                    except Exception:
                        pass
        elapsed = round(monotonic() - started_at, 2)
        local_ip = self.local_ipv4()
        hint = ""
        if not devices:
            unreachable = bool(probe_errors) and probe_errors[0] in {
                "errno 113", "errno 101", "errno 51"
            }
            if elapsed < 1.5 and len(hosts) > 8:
                hint = (
                    f"Toàn bộ {len(hosts)} IP bị từ chối ngay lập tức"
                    + (f" (lỗi {probe_errors[0]})" if probe_errors else "")
                    + f" — máy này không tới được dải {', '.join(str(n) for n in networks)}."
                    + (f" IP hiện tại của máy chạy server: {local_ip}." if local_ip else "")
                    + " Hãy kiểm tra iPhone và máy chấm công có cùng Wi-Fi/LAN không,"
                    " hoặc nhập IP máy chấm công trực tiếp."
                )
            elif unreachable:
                hint = (
                    f"Mạng không tới được thiết bị ({probe_errors[0]}); "
                    "kiểm tra Wi-Fi hiện tại của iPhone."
                )
        return {
            "cidr": ", ".join(str(network) for network in networks),
            "networks": [str(network) for network in networks],
            "local_ip": local_ip,
            "scanned_hosts": len(hosts),
            "open_port_hosts": len(candidates),
            "devices": devices,
            "elapsed_seconds": elapsed,
            "first_probe_error": probe_errors[0] if probe_errors else "",
            "hint": hint,
        }

    def live_status(self) -> dict[str, Any]:
        with self._live_state_lock:
            return {
                "online": self._live_online,
                "error": self._live_error,
                "last_event": self._live_last_event,
            }

    def stop_live_capture(self) -> None:
        with self._live_state_lock:
            conn = self._live_connection
        if conn is not None:
            try:
                conn.end_live_capture = True
            except Exception:
                pass

    def live_capture_loop(
        self, on_event: Callable[[Any], None], stop_event: threading.Event
    ) -> None:
        """Maintain a dedicated event connection without blocking normal device reads."""
        reconnect_delay = 1.0
        while not stop_event.is_set():
            conn = None
            capture = None
            connected = False
            try:
                conn = self._zk_client().connect()
                connected = True
                reconnect_delay = 1.0
                with self._live_state_lock:
                    self._live_connection = conn
                    self._live_online = True
                    self._live_error = ""
                capture = conn.live_capture(new_timeout=1)
                while not stop_event.is_set():
                    try:
                        event = next(capture)
                    except StopIteration:
                        break
                    if event is None:
                        continue
                    on_event(event)
                    with self._live_state_lock:
                        self._live_last_event = event.timestamp.isoformat(
                            sep=" ", timespec="seconds"
                        )
            except Exception as exc:
                with self._live_state_lock:
                    self._live_online = False
                    self._live_error = str(exc)
            finally:
                if conn is not None:
                    try:
                        conn.end_live_capture = True
                    except Exception:
                        pass
                    try:
                        conn.disconnect()
                    except Exception:
                        pass
                with self._live_state_lock:
                    self._live_connection = None
                    self._live_online = False
            if stop_event.is_set():
                break
            stop_event.wait(reconnect_delay)
            if not connected:
                reconnect_delay = min(reconnect_delay * 2, 15.0)

    def get_attendance(self) -> list[Any]:
        with self.connection() as conn:
            items = conn.get_attendance()
            return items if isinstance(items, list) else list(items)

    def set_time(self, value: datetime) -> None:
        value = _validated_time(value)
        with self.connection() as conn:
            conn.set_time(value)
        self._store_time_cache(value)

    def restart(self) -> None:
        with self.connection() as conn:
            conn.restart()
        with self._lock:
            self._drop_command_connection_locked()
        with self._cache_lock:
            self._metadata_cache = {}
            self._metadata_cached_at = 0.0
            self._time_cache = None
            self._time_cached_at = 0.0

device = ZKDevice()
