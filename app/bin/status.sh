#!/bin/bash
# ==============================================================================
# fnmusic-ext fpk：状态检查
#
# 官方约定：exit 0 = 正在运行，exit 3 = 未运行，其它非零 = 异常。
#
# v3.0 起两部分互相独立，status 回答的是「这个应用是否仍处于启用状态」：
#   * 增强接口进程存活 → 已启用（在线部分的故障只在说明里列出，由看门狗自愈、
#     管理页展示，不把整个应用报成未启用）；
#   * 在线音乐开启时：代理存活且 socket 确实由本扩展接管（healthz 可应答），
#     或接管刚丢失、看门狗正在宽限期内自愈 → 也算已启用；
#   * 两者都不成立 → 未运行（exit 3），让应用中心如实展示、用户去处理。
# ==============================================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./fnmusic-lib.sh
. "${SCRIPT_DIR}/fnmusic-lib.sh"

main() {
    # 重启窗口（管理页保存配置触发的 stop→start）不算停机：
    # 飞牛桌面看到「未运行」会立刻回收应用窗口，用户表现为「保存即闪退」。
    if lib_restart_in_progress; then
        echo "running: 配置重启进行中（最多 ${RESTART_MARKER_MAX_AGE}s），窗口保持可用" >&2
        exit 0
    fi

    local enhance="down"
    lib_pid_alive "${PKGVAR}/app.pid" && enhance="ok"

    # 在线部分：off（已关闭）/ ok / healing（接管丢失但看门狗在宽限期内）/ down
    local online="off" online_note=""
    if lib_online_enabled; then
        online="down"
        if ! lib_pid_alive "${PROXY_PID}"; then
            rm -f "${PROXY_PID}" 2>/dev/null
            online_note="代理进程不存在"
        elif lib_probe_proxy; then
            online="ok"
            # 接管正常：清掉丢失标记，下次再丢要从 0 重新计时
            lib_takeover_lost_clear
        else
            # ------------------------------------------------------------------
            # 接管丢失 ≠ 应用已停用。
            #
            # 进程活着 + 看门狗在管 = 应用**仍处于启用状态**，只是正在自愈；
            # 这时报 exit 3 会让飞牛把应用置为「未启用」，而我们几十秒后明明已经
            # 自己恢复了——状态却不会自动翻回来，用户只能手动点一次「启用」。
            # 超过宽限期还恢复不了，说明看门狗确实救不回来，才如实报 down。
            # ------------------------------------------------------------------
            if lib_pid_alive "${WATCHDOG_PID}"; then
                local lost_s
                lost_s="$(lib_takeover_lost_age)"
                if [ "${lost_s}" -lt "${TAKEOVER_GRACE_S}" ]; then
                    online="healing"
                    online_note="socket 接管丢失 ${lost_s}s，看门狗正在自动恢复（代理进程存活；宽限 ${TAKEOVER_GRACE_S}s）"
                else
                    online_note="接管丢失已持续 ${lost_s}s（超过 ${TAKEOVER_GRACE_S}s 宽限），看门狗未能恢复，需人工介入"
                fi
            else
                online_note="代理进程存在但未接管 ${TARGET_SOCK}，且看门狗未在运行（不会自动恢复）"
            fi
        fi
    fi

    if [ "${enhance}" != "ok" ] && [ "${online}" != "ok" ] && [ "${online}" != "healing" ]; then
        local why="增强服务进程不存在"
        [ -n "${online_note}" ] && why="${why}；在线音乐：${online_note}"
        echo "not running: ${why}" >&2
        exit 3
    fi

    # 部分降级：如实说明，但不把整个应用报成未启用
    [ "${enhance}" != "ok" ] && echo "running: 增强服务进程不存在（在线音乐仍在运行，看门狗会自动拉起）" >&2
    [ -n "${online_note}" ] && echo "running: 在线音乐：${online_note}" >&2

    # 音源服务 / 登录 / 管理页状态仅作信息展示，不参与 running 判定
    local mb_state="off" login="unknown"
    if [ "${online}" != "off" ]; then
        mb_state="down"
        if lib_pid_alive "${MUSICBOX_PID}"; then
            if curl -s --max-time 3 -f "${MUSICBOX_URL}/healthz" >/dev/null 2>&1; then
                mb_state="ok"
            else
                mb_state="degraded"
            fi
        fi
        if [ "${mb_state}" != "down" ]; then
            login="$(curl -s --max-time 3 "${MUSICBOX_URL}/api/v1/auth/detail" 2>/dev/null \
                | jq -r 'if .data.logged_in == true then "logged_in" else "logged_out" end' 2>/dev/null || echo unknown)"
        fi
    fi

    local ui_state="down"
    if lib_pid_alive "${UI_PID}" && [ -S "${UI_SOCK}" ]; then
        ui_state="ok"
    fi

    echo "running: enhance=${enhance} online=${online} musicbox=${mb_state} ui=${ui_state} netease=${login}"
    exit 0
}

main "$@"
