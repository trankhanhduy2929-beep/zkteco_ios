from __future__ import annotations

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
