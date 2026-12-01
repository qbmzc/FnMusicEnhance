#!/usr/bin/env bash
set -euo pipefail

# 由合并包生命周期以 root 调用，只复位音乐 socket。
TARGET_SOCK="${FNMUSIC_TARGET_SOCK:-/var/run/trim_music.socket}"
UPSTREAM_SOCK="${FNMUSIC_UPSTREAM_SOCK:-/var/run/trim_music_upstream.socket}"
log_info() { echo "[restore] $*"; }
log_warn() { echo "[restore] $*" >&2; }

probe_socket_identity() {
    # 在停代理之前探测：1=proxy 2=trim-music 0=unknown/absent
    local sock="$1"
    if [ ! -S "${sock}" ]; then
        echo "absent"
        return 0
    fi
    local health_resp probe_resp
    health_resp="$(curl -s --max-time 2 --unix-socket "${sock}" http://localhost/_ext/healthz 2>/dev/null || true)"
    if echo "${health_resp}" | grep -q '"upstream"'; then
        echo "proxy"
        return 0
    fi
    probe_resp="$(curl -s --max-time 2 --unix-socket "${sock}" "http://localhost/music/api/v1/search/track?keyword=test" 2>/dev/null || true)"
    if echo "${probe_resp}" | grep -q 'INVALID TOKEN\|"code":99999\|code:99999'; then
        echo "trim-music"
        return 0
    fi
    echo "unknown"
}

TARGET_IDENTITY="$(probe_socket_identity "${TARGET_SOCK}")"
if [ "${FNMUSIC_RESTORE_PROXY_OWNED:-0}" = "1" ] && [ "${TARGET_IDENTITY}" = "unknown" ]; then
    TARGET_IDENTITY="proxy"
fi
UPSTREAM_EXISTS=0
[ -S "${UPSTREAM_SOCK}" ] && UPSTREAM_EXISTS=1
log_info "原路径身份: ${TARGET_IDENTITY}；upstream 存在: ${UPSTREAM_EXISTS}"

# 4. Socket 复位逻辑（绝不误删官方活 socket）
log_info "复位 Unix Socket 状态..."
case "${TARGET_IDENTITY}" in
    proxy)
        log_info "原路径 (${TARGET_SOCK}) 为代理 socket，正在移除并恢复 upstream..."
        rm -f "${TARGET_SOCK}"
        if [ -S "${UPSTREAM_SOCK}" ]; then
            mv "${UPSTREAM_SOCK}" "${TARGET_SOCK}"
            chmod 666 "${TARGET_SOCK}"
            log_info "已将 upstream 恢复至原路径 (${TARGET_SOCK})。"
        else
            log_warn "未发现 upstream socket。若飞牛音乐无响应，请在应用中心重启飞牛音乐以重建官方 socket。"
        fi
        ;;
    trim-music)
        log_info "原路径 (${TARGET_SOCK}) 已由 trim-music 直连监听，保留原 socket，仅清理 upstream 残留..."
        if [ -e "${UPSTREAM_SOCK}" ] || [ -S "${UPSTREAM_SOCK}" ]; then
            rm -f "${UPSTREAM_SOCK}"
        fi
        chmod 666 "${TARGET_SOCK}" 2>/dev/null || true
        ;;
    absent)
        if [ -S "${UPSTREAM_SOCK}" ]; then
            log_info "原路径不存在，将 upstream 移回原路径..."
            mv "${UPSTREAM_SOCK}" "${TARGET_SOCK}"
            chmod 666 "${TARGET_SOCK}"
        else
            log_warn "原路径与 upstream 均不存在。请在应用中心重启飞牛音乐以重建官方 socket。"
        fi
        ;;
    unknown|*)
        # 保守策略：不确定时绝不删除 TARGET_SOCK，以免误伤官方活 socket
        if [ -S "${UPSTREAM_SOCK}" ] && [ ! -S "${TARGET_SOCK}" ]; then
            log_info "原路径无有效 socket，将 upstream 移回..."
            mv "${UPSTREAM_SOCK}" "${TARGET_SOCK}"
            chmod 666 "${TARGET_SOCK}"
        elif [ -S "${UPSTREAM_SOCK}" ] && [ -S "${TARGET_SOCK}" ]; then
            log_warn "原路径 socket 身份不明且 upstream 仍存在：保留原路径，不删除。"
            log_warn "若确认扩展残留，可重启飞牛音乐后再执行本脚本。"
        else
            log_warn "原路径 socket 身份不明（可能为官方服务暂未就绪）。保留现有文件，不做删除。"
            log_warn "若飞牛音乐无法连接，请在应用中心重启飞牛音乐。"
        fi
        ;;
esac

