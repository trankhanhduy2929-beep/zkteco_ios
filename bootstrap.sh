#!/bin/sh
# Cai dat + chay Chấm Công ZKTeco tren iPhone (iSH hoac Pyto) bang 1 dong lenh.
# Dan lai dung dong nay moi lan mo app: tu dong cap nhat code roi chay tiep.
set -e

REPO="https://github.com/trankhanhduy2929-beep/zkteco_ios.git"
DIR="${CHAMCONG_DIR:-${HOME:-.}/zkteco_ios}"
PY="${PYTHON_BIN:-python3}"

# iSH chay server nghe tren moi dia chi de Safari thay duoc
if command -v apk >/dev/null 2>&1; then
  IOS_HOST="${IOS_HOST:-0.0.0.0}"
  export IOS_HOST
fi

echo "[chamcong] Kiem tra cong cu (git, python3)..."
command -v git >/dev/null 2>&1 || apk add --no-cache git || true
command -v "$PY" >/dev/null 2>&1 || apk add --no-cache python3 || true
"$PY" -c "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Ho_Chi_Minh')" >/dev/null 2>&1 || apk add --no-cache tzdata || true
"$PY" -c "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Ho_Chi_Minh')" >/dev/null 2>&1 || "$PY" -m pip install -q tzdata || true

if [ -d "$DIR/.git" ]; then
  echo "[chamcong] Da co code, dang cap nhat..."
  git -C "$DIR" pull --ff-only || true
elif [ -f "$DIR/ios_server.py" ]; then
  echo "[chamcong] Da co code tai $DIR"
else
  echo "[chamcong] Dang tai code lan dau..."
  git clone "$REPO" "$DIR"
fi

cd "$DIR"
[ -f ios_config.json ] || cp ios_config.example.json ios_config.json
# iSH: giữ tiến trình chạy nền khi chuyển sang Safari bằng mẹo định vị của iOS
# qua /dev/location (theo wiki iSH). Không có lệnh này, iOS đóng băng iSH ở nền
# nên các thao tác từ Safari (đặt giờ...) nằm chờ tới khi mở lại iSH.
if [ -e /dev/location ]; then
  cat /dev/location >/dev/null 2>&1 &
  echo "[chamcong] Da bat giu chay nen iSH (dinh vi) - chuyen sang Safari van chay"
fi
echo "[chamcong] Mo Safari vao http://127.0.0.1:8765 (IP may cham cong nam trong ios_config.json)"
exec "$PY" ios_server.py
