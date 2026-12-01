#!/bin/bash
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "${SCRIPT_DIR}/fnmusic-lib.sh"

ENHANCE_PID="${PKGVAR}/app.pid"
ENHANCE_SOCK="${SOCK_PATH:-/var/run/fnmusic_enhance.sock}"
ENHANCE_LOG="${LOG_DIR}/enhance.log"

start_enhance() {
    if lib_pid_alive "${ENHANCE_PID}"; then
        return 0
    fi
    local py
    py="$(lib_check_python)" || return 1
    LOG_FILE="${ENHANCE_LOG}" SOCK_PATH="${ENHANCE_SOCK}" \
        "${py}" "${RUN_DIR}/server/nginx_setup.py" >> "${ENHANCE_LOG}" 2>&1 \
        || lib_warn "增强接口 nginx 配置失败，详见 ${ENHANCE_LOG}"
    lib_spawn "${ENHANCE_PID}" "${ENHANCE_LOG}" --as-root \
        env LOG_FILE="${ENHANCE_LOG}" SOCK_PATH="${ENHANCE_SOCK}" \
        "${py}" "${RUN_DIR}/server/server.py"
    if ! lib_wait_pidfile "${ENHANCE_PID}"; then
        lib_fail "增强服务未能启动，详见 ${ENHANCE_LOG}"
        return 1
    fi
    local i
    for i in {1..10}; do
        if curl -fsS --max-time 2 --unix-socket "${ENHANCE_SOCK}" \
            http://localhost/health >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    lib_stop_pid "enhance" "${ENHANCE_PID}" 10
    lib_fail "增强服务探活失败，详见 ${ENHANCE_LOG}"
    return 1
}

case "${1:-}" in
    start) start_enhance ;;
    stop) lib_stop_pid "enhance" "${ENHANCE_PID}" 10 ;;
    status) lib_pid_alive "${ENHANCE_PID}" && [ -S "${ENHANCE_SOCK}" ] ;;
    *) exit 1 ;;
esac
