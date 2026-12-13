#!/bin/sh
# Cai dat + chay Chấm Công ZKTeco tren iPhone (iSH hoac Pyto).
#
# Dan lan dau:
#   sh -c "$(curl -fsSL https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh 2>/dev/null || wget -qO- https://raw.githubusercontent.com/trankhanhduy2929-beep/zkteco_ios/main/bootstrap.sh)"
#
# Tu lan sau chi can mo iSH la server tu chay nen (xem /etc/profile.d/chamcong.sh
# duoc cai ben duoi), khong phai dan lenh lai.
set -e

REPO="https://github.com/trankhanhduy2929-beep/zkteco_ios.git"
DIR="${CHAMCONG_DIR:-${HOME:-.}/zkteco_ios}"
PY="${PYTHON_BIN:-python3}"
START_SCRIPT="${HOME:-.}/chamcong-start.sh"
LOG_FILE="${TMPDIR:-/tmp}/chamcong.log"

# iSH: giu tien trinh chay nen khi chuyen sang Safari bang meo dinh vi cua iOS
# qua /dev/location (theo wiki iSH). Khong co lenh nay, iOS dong bang iSH o nen
# nen cac thao tac tu Safari (dat gio...) nam cho toi khi mo lai iSH.
if [ -e /dev/location ]; then
  cat /dev/location >/dev/null 2>&1 &
fi

echo "[chamcong] Kiem tra cong cu (git, python3)..."
command -v git >/dev/null 2>&1 || apk add --no-cache git || true
command -v "$PY" >/dev/null 2>&1 || apk add --no-cache python3 || true

if [ -d "$DIR/.git" ]; then
  echo "[chamcong] Da co code, dang cap nhat..."
  git -C "$DIR" pull --ff-only 2>/dev/null \
    || { git -C "$DIR" fetch --depth 1 origin main 2>/dev/null \
         && git -C "$DIR" reset --hard origin/main 2>/dev/null; } \
    || true
elif [ -f "$DIR/ios_server.py" ]; then
  echo "[chamcong] Da co code tai $DIR"
else
  echo "[chamcong] Dang tai code lan dau..."
  git clone "$REPO" "$DIR"
fi

cd "$DIR"
[ -f ios_config.json ] || cp ios_config.example.json ios_config.json

# Script chay nen: chi khoi dong khi server chua chay (kiem tra /api/health)
cat > "$START_SCRIPT" <<START_EOF
#!/bin/sh
# Tu dong tao boi bootstrap.sh - khoi dong Chấm Công ở chế độ nền
if wget -q -O /dev/null http://127.0.0.1:8765/api/health 2>/dev/null; then
  exit 0
fi
if curl -fs -o /dev/null http://127.0.0.1:8765/api/health 2>/dev/null; then
  exit 0
fi
if [ -e /dev/location ]; then
  cat /dev/location >/dev/null 2>&1 &
fi
cd "$DIR" || exit 0
if command -v nohup >/dev/null 2>&1; then
  nohup "$PY" ios_server.py >>"$LOG_FILE" 2>&1 &
else
  ( "$PY" ios_server.py >>"$LOG_FILE" 2>&1 & )
fi
echo "[chamcong] Da chay nen tai http://127.0.0.1:8765 (log: $LOG_FILE)"
START_EOF
chmod +x "$START_SCRIPT" 2>/dev/null || true

# Tu chay moi khi mo iSH: uu tien /etc/profile.d, khong ghi duoc thi dung ~/.profile
installed_autostart=0
if [ -d /etc/profile.d ] && [ -w /etc/profile.d ]; then
  cat > /etc/profile.d/chamcong.sh <<PROFILE_EOF
# Chấm Công ZKTeco: tu khoi dong nen khi mo iSH (do bootstrap.sh tao)
if [ -z "\$CHAMCONG_DISABLE" ] && [ -x "$START_SCRIPT" ]; then
  "$START_SCRIPT" >/dev/null 2>&1 || true
fi
PROFILE_EOF
  installed_autostart=1
fi
if [ "$installed_autostart" = "0" ] && [ -n "${HOME:-}" ]; then
  PROFILE_FILE="${HOME}/.profile"
  if grep -q "chamcong-start.sh" "$PROFILE_FILE" 2>/dev/null; then
    installed_autostart=1
  elif cat >> "$PROFILE_FILE" 2>/dev/null <<PROFILE_EOF

# Chấm Công ZKTeco: tu khoi dong nen khi mo iSH (do bootstrap.sh tao)
if [ -z "\$CHAMCONG_DISABLE" ] && [ -x "$START_SCRIPT" ]; then
  "$START_SCRIPT" >/dev/null 2>&1 || true
fi
PROFILE_EOF
  then
    installed_autostart=1
  fi
fi
if [ "$installed_autostart" = "1" ]; then
  echo "[chamcong] Da bat tu chay khi mo iSH (tat bang: export CHAMCONG_DISABLE=1)"
fi

if [ "${CHAMCONG_BG:-0}" = "1" ]; then
  "$START_SCRIPT"
  exit 0
fi

echo "[chamcong] Mo Safari vao http://127.0.0.1:8765 (IP may cham cong nam trong ios_config.json)"
echo "[chamcong] Lan sau chi can mo iSH la server tu chay; dung CHAMCONG_DISABLE=1 de tat."
exec "$PY" ios_server.py
