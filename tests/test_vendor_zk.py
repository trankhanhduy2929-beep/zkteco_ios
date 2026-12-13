"""Kiểm thử bản pyzk đóng gói cho iOS: đọc đủ gói TCP bị chia nhỏ nhiều đoạn."""
from __future__ import annotations

import socket
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
for _mod in [name for name in list(sys.modules) if name == "zk" or name.startswith("zk.")]:
    del sys.modules[_mod]

from zk import ZK  # noqa: E402
from zk import const  # noqa: E402


def _read_exact(conn: socket.socket, size: int) -> bytes:
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = conn.recv(remaining)
        if not chunk:
            raise ConnectionError("client closed early")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _encode_time(value: datetime) -> int:
    return (
        (value.year % 100) * 12 * 31 + (value.month - 1) * 31 + value.day - 1
    ) * 86400 + (value.hour * 60 + value.minute) * 60 + value.second


def test_chunked_tcp_responses_are_reassembled() -> None:
    expected = datetime(2026, 12, 13, 8, 30, 15)
    time_bytes = struct.pack("<I", _encode_time(expected))
    errors: list[BaseException] = []

    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    def serve() -> None:
        try:
            listener.settimeout(10)
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(10)
                while True:
                    top = _read_exact(conn, 8)
                    _m1, _m2, length = struct.unpack("<HHI", top)
                    packet = _read_exact(conn, length)
                    command, _checksum, session, reply_id = struct.unpack("<4H", packet[:8])
                    data = time_bytes if command == const.CMD_GET_TIME else b""
                    response_packet = struct.pack(
                        "<4H", const.CMD_ACK_OK, 0, session, reply_id + 1
                    ) + data
                    wire = struct.pack(
                        "<HHI",
                        const.MACHINE_PREPARE_DATA_1,
                        const.MACHINE_PREPARE_DATA_2,
                        len(response_packet),
                    ) + response_packet
                    # Chia gói phản hồi thành nhiều đoạn nhỏ như qua lớp NAT của iSH.
                    conn.sendall(wire[:8])
                    time.sleep(0.05)
                    conn.sendall(wire[8:14])
                    time.sleep(0.05)
                    conn.sendall(wire[14:])
                    if command == const.CMD_EXIT:
                        break
        except BaseException as exc:  # noqa: BLE001 - cơ chế test thu thập lỗi
            errors.append(exc)
        finally:
            listener.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = ZK("127.0.0.1", port=port, timeout=5, password=0, force_udp=False, ommit_ping=True)
    conn = client.connect()
    try:
        result = conn.get_time()
    finally:
        conn.disconnect()
    thread.join(timeout=5)

    assert result == expected
    assert errors == []
