#!/usr/bin/with-contenv bashio
set -e

export APP_HOST="0.0.0.0"
export APP_PORT="8765"
export APP_DATA_DIR="/data"
export APP_AUTH_DISABLED="true"
export ZK_IP="$(bashio::config 'zk_ip')"
export ZK_PORT="$(bashio::config 'zk_port')"
export ZK_PASSWORD="$(bashio::config 'zk_password')"
export ZK_TIMEOUT="$(bashio::config 'zk_timeout')"
export ZK_FORCE_UDP="$(bashio::config 'force_udp')"
export ZK_OMIT_PING="$(bashio::config 'omit_ping')"

bashio::log.info "Khởi động Chấm Công ZKTeco tại ${ZK_IP}:${ZK_PORT}"
cd /opt/cham-cong
exec /opt/venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8765 --proxy-headers
