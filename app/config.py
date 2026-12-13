from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _as_bool(value: str) -> bool:
    return value.lower() in {"1", "true", "yes", "on"}


try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None  # type: ignore[assignment,misc]


def _ho_chi_minh_zone():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("Asia/Ho_Chi_Minh")
        except Exception:
            pass
    # Thiết bị thiếu dữ liệu tzdata (iSH/iOS): Việt Nam không đổi giờ theo mùa
    # từ 1975 nên GMT+7 cố định cho kết quả đúng với mọi mốc thời gian hiện đại.
    return timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")


HO_CHI_MINH_TZ = _ho_chi_minh_zone()


_load_dotenv()
DATA_DIR = Path(os.getenv("APP_DATA_DIR", str(ROOT_DIR / "data")))


@dataclass(frozen=True)
class Settings:
    app_host: str = os.getenv("APP_HOST", "127.0.0.1")
    app_port: int = int(os.getenv("APP_PORT", "8765"))
    zk_ip: str = os.getenv("ZK_IP", "192.168.1.100")
    zk_port: int = int(os.getenv("ZK_PORT", "4370"))
    zk_timeout: int = int(os.getenv("ZK_TIMEOUT", "8"))
    zk_password: int = int(os.getenv("ZK_PASSWORD", "0"))
    zk_force_udp: bool = _as_bool(os.getenv("ZK_FORCE_UDP", "false"))
    zk_omit_ping: bool = _as_bool(os.getenv("ZK_OMIT_PING", "false"))
    auth_disabled: bool = _as_bool(os.getenv("APP_AUTH_DISABLED", "false"))
    database_path: Path = DATA_DIR / "cham_cong.db"
    secret_path: Path = DATA_DIR / "secret.key"


settings = Settings()


def ios_config_path() -> Path:
    """Đường dẫn ios_config.json; Android/iOS có thể đổi bằng biến môi trường."""
    override = os.getenv("IOS_CONFIG_FILE")
    if override:
        return Path(override)
    return ROOT_DIR / "ios_config.json"


def read_ios_config() -> dict:
    """Đọc ios_config.json (chỉ tồn tại khi chạy độc lập trên thiết bị)."""
    path = ios_config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def persist_zk_ip(ip: str, serial: str | None = None) -> bool:
    """Ghi IP máy chấm công (và serial để nhận diện) vào ios_config.json.

    Chỉ ghi khi file đã tồn tại (bootstrap/iOS tự tạo lúc khởi động);
    bản Home Assistant không có file này nên trả False — IP chỉ đổi trong lần chạy.
    """
    path = ios_config_path()
    if not path.exists():
        return False
    data = read_ios_config()
    data["zk_ip"] = ip
    if serial:
        data["zk_serial"] = serial
    known = data.get("zk_known_ips")
    if not isinstance(known, list):
        known = []
    data["zk_known_ips"] = (
        [ip] + [item for item in known if isinstance(item, str) and item.strip() and item != ip]
    )[:10]
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return True
