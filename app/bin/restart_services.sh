#!/bin/bash
# ==============================================================================
# fnmusic-ext fpk：只重启「代理 + 音源服务」，不动管理页面(ui)进程
#
# 由管理页面保存配置后调用。ui 进程必须保持存活，否则发起重启的那个 HTTP 请求
# 会把自己的服务一并杀掉、响应永远回不来，用户只能看到页面卡死。
#
# 顺序与 stop.sh/start.sh 一致，保证任何时刻 /var/run/trim_music.socket
# 要么指向官方后端、要么指向本扩展，绝不留空档让飞牛音乐连不上。
# ==============================================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./fnmusic-lib.sh
. "${SCRIPT_DIR}/fnmusic-lib.sh"

main() {
    lib_log "=== restart_services 开始（保留 ui 进程）==="
    # 打重启标记：窗口内 status.sh 继续报 running，飞牛桌面不会把
    # 正在保存配置的用户的应用窗口收走（闪退）。无论成功失败都要收掉标记。
    lib_restart_marker_begin
    trap 'lib_restart_marker_end' EXIT INT TERM

    # 1. 停代理：它持有 /var/run/trim_music.socket
    export FNMUSIC_RESTORE_PROXY_OWNED=0
    if lib_probe_proxy; then
        export FNMUSIC_RESTORE_PROXY_OWNED=1
    fi
    lib_stop_pid "proxy" "${PROXY_PID}" 15
    # 2. 立即还原 socket —— 重启窗口内飞牛音乐必须可用
    if [ -f "${RUN_DIR}/restore.sh" ]; then
        lib_log "重启中：先还原 socket 给官方后端"
        bash "${RUN_DIR}/restore.sh" >> "${LOG_DIR}/restore.log" 2>&1 \
            || lib_warn "restore.sh 返回非零，交由随后的 start.sh 重新接管（它会做幂等探测）"
    fi
    # 3. 停音源服务（配置里的监听地址/降级开关可能变了）
    lib_stop_pid "musicbox" "${MUSICBOX_PID}" 10

    # 4. 重新拉起。start.sh 自身幂等：ui / 增强接口若已在运行会被跳过；
    #    在线音乐关闭时它不会启动音源服务、也不会接管 socket
    bash "${SCRIPT_DIR}/start.sh" >> "${LOG_DIR}/info.log" 2>&1
    local rc=$?
    if [ "${rc}" -eq 0 ]; then
        lib_log "=== restart_services 完成 ==="
        return 0
    fi
    if lib_online_enabled && ! lib_probe_proxy; then
        lib_fail "重启后在线音乐未能重新接管。飞牛音乐当前为官方直连状态（可正常使用），详见 ${LOG_DIR}"
    else
        lib_fail "重启后部分服务未能启动（start.sh rc=${rc}），详见 ${LOG_DIR}"
    fi
    return 1
}

main "$@"
