"""v3.0：增强接口与在线音乐在生命周期上互相独立。

背景：合并版最初的 start.sh 把两部分串在一起——音源服务起不来就停掉增强接口，
socket 接管失败就执行完整 stop.sh，把文件夹浏览 / 歌词 / 元数据编辑一起关掉；
setup.sh 里 pip 装不上依赖则整个安装失败。而增强接口只依赖 Python 标准库，
在 v2 里一直能单独运行。

这组测试锁定的约定：
  * 在线部分失败只回滚它自己（stop.sh online），增强接口保持运行；
  * start.sh 退出码：0 全部就绪 / 2 部分就绪 / 1 全部失败；
  * FNMUSIC_ONLINE_ENABLED=false 时不碰 socket、不建音源服务虚拟环境；
  * 虚拟环境建不起来只降级，不让安装失败。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PAYLOAD_BIN = REPO / "app" / "bin"
bash = shutil.which("bash") or "/bin/bash"

FAKE_ENHANCE = """#!/bin/bash
echo "$1" >> "${TEST_CALLS}/enhance.calls"
[ "$1" = "start" ] && exit "${TEST_ENHANCE_RC:-0}"
exit 0
"""

FAKE_STOP = """#!/bin/bash
echo "${1:-full}" >> "${TEST_CALLS}/stop.calls"
exit 0
"""


@pytest.fixture
def layout(tmp_path):
    appdest = tmp_path / "target"
    appdest.mkdir()
    pkgvar = tmp_path / "pkgvar"
    run_dir = pkgvar / "app"
    bindir = run_dir / "bin"
    bindir.mkdir(parents=True)
    (pkgvar / "logs").mkdir()
    calls = tmp_path / "calls"
    calls.mkdir()
    for name in ("fnmusic-lib.sh", "start.sh", "migrate_legacy.py"):
        shutil.copy(PAYLOAD_BIN / name, bindir / name)
    (bindir / "enhance.sh").write_text(FAKE_ENHANCE, encoding="utf-8")
    (bindir / "stop.sh").write_text(FAKE_STOP, encoding="utf-8")
    # migrate_legacy.py check 会调 systemctl；换成「服务不存在」的替身，测试不依赖宿主机
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    (fakebin / "systemctl").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    (fakebin / "systemctl").chmod(0o755)
    return {"appdest": appdest, "pkgvar": pkgvar, "run_dir": run_dir,
            "bindir": bindir, "calls": calls, "fakebin": fakebin, "tmp": tmp_path}


def _write_env(layout, online: bool) -> None:
    (layout["run_dir"] / ".env").write_text(
        f"FNMUSIC_ONLINE_ENABLED='{'true' if online else 'false'}'\n"
        "FNMUSIC_WATCHDOG_INTERVAL_S='0'\n",
        encoding="utf-8",
    )


def _run_start(layout, enhance_rc: int = 0) -> subprocess.CompletedProcess:
    env = {
        "PATH": f"{layout['fakebin']}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "TRIM_APPDEST": str(layout["appdest"]),
        "TRIM_PKGVAR": str(layout["pkgvar"]),
        "TRIM_USERNAME": "",
        "TEST_CALLS": str(layout["calls"]),
        "TEST_ENHANCE_RC": str(enhance_rc),
        # 飞牛音乐 socket 不存在：在线部分会在预检阶段失败
        "FNMUSIC_TARGET_SOCK": str(layout["tmp"] / "no_trim_music.socket"),
        "FNMUSIC_UPSTREAM_SOCK": str(layout["tmp"] / "no_upstream.socket"),
        "FNMUSIC_LEGACY_VAR": str(layout["tmp"] / "no_legacy"),
    }
    return subprocess.run([bash, str(layout["bindir"] / "start.sh")],
                          capture_output=True, text=True, env=env, timeout=120)


def _calls(layout, name: str) -> list[str]:
    path = layout["calls"] / f"{name}.calls"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def test_online_failure_keeps_enhance_running(layout):
    """飞牛音乐不在 → 在线部分失败，但增强接口不能被连带停掉。"""
    _write_env(layout, online=True)
    r = _run_start(layout)
    assert r.returncode == 2, r.stderr
    assert _calls(layout, "enhance") == ["start"], "增强接口只应被启动，绝不能被停掉"
    # 预检阶段就失败，什么都没启动，不该去动 socket
    assert _calls(layout, "stop") == []
    assert "未探测到飞牛音乐套接字" in r.stderr


def test_online_disabled_never_touches_online_parts(layout):
    _write_env(layout, online=False)
    r = _run_start(layout)
    assert r.returncode == 0, r.stderr
    assert _calls(layout, "enhance") == ["start"]
    assert _calls(layout, "stop") == []
    assert "飞牛音乐套接字" not in r.stderr, "关闭在线音乐时不该再探测飞牛音乐"
    assert not (layout["pkgvar"] / "musicbox.pid").exists()


def test_online_disabled_and_enhance_failed_is_total_failure(layout):
    _write_env(layout, online=False)
    r = _run_start(layout, enhance_rc=1)
    assert r.returncode == 1


def test_both_parts_failed_is_total_failure(layout):
    _write_env(layout, online=True)
    r = _run_start(layout, enhance_rc=1)
    assert r.returncode == 1


def test_online_disabled_cleans_up_own_leftover_processes(layout):
    """刚从开启切到关闭：本应用自己的代理还活着 → 只按 pidfile 回滚在线部分。"""
    _write_env(layout, online=False)
    (layout["pkgvar"] / "proxy.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    r = _run_start(layout)
    assert r.returncode == 0, r.stderr
    assert _calls(layout, "stop") == ["online"], "只能回滚在线部分，不能完整停机"


def test_cmd_main_treats_partial_start_as_success():
    src = (REPO / "cmd" / "main").read_text(encoding="utf-8")
    assert '[ "${rc}" -eq 2 ] && exit 0' in src


# ------------------------------------------------------------------ stop.sh online


def test_stop_online_leaves_enhance_and_stopped_flag_alone(layout):
    """stop.sh online 只回滚在线部分：不落主动停机标志（否则看门狗会退出），不停增强接口。"""
    shutil.copy(PAYLOAD_BIN / "stop.sh", layout["bindir"] / "stop.sh")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TRIM_APPDEST": str(layout["appdest"]),
        "TRIM_PKGVAR": str(layout["pkgvar"]),
        "TEST_CALLS": str(layout["calls"]),
        "FNMUSIC_TARGET_SOCK": str(layout["tmp"] / "no_trim_music.socket"),
        "FNMUSIC_UPSTREAM_SOCK": str(layout["tmp"] / "no_upstream.socket"),
    }
    r = subprocess.run([bash, str(layout["bindir"] / "stop.sh"), "online"],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    assert not (layout["pkgvar"] / "stopped.flag").exists()
    assert _calls(layout, "enhance") == []

    # 对照：完整停机会落标志并停增强接口
    r = subprocess.run([bash, str(layout["bindir"] / "stop.sh")],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    assert (layout["pkgvar"] / "stopped.flag").exists()
    assert _calls(layout, "enhance") == ["stop"]


# ------------------------------------------------------------------ setup.sh


def _setup_layout(tmp_path: Path, env_text: str = "") -> tuple[Path, Path]:
    appdest = tmp_path / "target"
    pkgvar = tmp_path / "pkgvar"
    for sub in ("bin", "proxy", "musicbox-service"):
        (appdest / sub).mkdir(parents=True)
    for name in ("fnmusic-lib.sh", "setup.sh", "migrate_legacy.py"):
        shutil.copy(PAYLOAD_BIN / name, appdest / "bin" / name)
    (appdest / "proxy" / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (appdest / "musicbox-service" / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (pkgvar / "logs").mkdir(parents=True)
    (pkgvar / "app").mkdir()
    if env_text:
        (pkgvar / "app" / ".env").write_text(env_text, encoding="utf-8")
    return appdest, pkgvar


def _run_setup(tmp_path, appdest, pkgvar, extra: dict) -> subprocess.CompletedProcess:
    # python3 替身：venv 一律失败（模拟无网络 / 缺 venv 模块），其余调用交给真 python
    fakebin = tmp_path / "fakepy"
    fakebin.mkdir(exist_ok=True)
    (fakebin / "python3").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then echo "venv 被测试替身拒绝" >&2; exit 1; fi\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    (fakebin / "python3").chmod(0o755)
    (fakebin / "systemctl").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    (fakebin / "systemctl").chmod(0o755)
    env = {
        "PATH": f"{fakebin}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "TRIM_APPDEST": str(appdest),
        "TRIM_PKGVAR": str(pkgvar),
        "TRIM_APPVER": "9.9.9",
        "TRIM_USERNAME": "",
        "FNMUSIC_LEGACY_VAR": str(tmp_path / "no_legacy"),
        **extra,
    }
    return subprocess.run([bash, str(appdest / "bin" / "setup.sh")],
                          capture_output=True, text=True, env=env, timeout=120)


def _env_value(pkgvar: Path, key: str) -> str | None:
    for line in (pkgvar / "app" / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip("'")
    return None


def test_setup_defaults_online_enabled(tmp_path):
    appdest, pkgvar = _setup_layout(tmp_path)
    r = _run_setup(tmp_path, appdest, pkgvar, {"FNMUSICEXT_REBUILD_VENV": "false"})
    assert r.returncode == 0, r.stderr
    assert _env_value(pkgvar, "FNMUSIC_ONLINE_ENABLED") == "true"


def test_setup_wizard_can_disable_online(tmp_path):
    appdest, pkgvar = _setup_layout(tmp_path)
    r = _run_setup(tmp_path, appdest, pkgvar, {
        "FNMUSICEXT_REBUILD_VENV": "false", "wizard_online_enabled": "false"})
    assert r.returncode == 0, r.stderr
    assert _env_value(pkgvar, "FNMUSIC_ONLINE_ENABLED") == "false"
    env_text = (pkgvar / "app" / ".env").read_text(encoding="utf-8")
    assert env_text.count("FNMUSIC_ONLINE_ENABLED=") == 1, "托管键不能在自定义区重复出现"


def test_setup_upgrade_preserves_online_switch(tmp_path):
    appdest, pkgvar = _setup_layout(tmp_path, "FNMUSIC_ONLINE_ENABLED='false'\n")
    r = _run_setup(tmp_path, appdest, pkgvar, {
        "FNMUSICEXT_REBUILD_VENV": "false", "FNMUSICEXT_PRESERVE_ENV": "true"})
    assert r.returncode == 0, r.stderr
    assert _env_value(pkgvar, "FNMUSIC_ONLINE_ENABLED") == "false", "升级不能把用户关掉的在线音乐又打开"


def test_setup_venv_failure_does_not_fail_install(tmp_path):
    """依赖装不上：在线音乐与管理页降级，但安装本身必须成功（增强接口不需要虚拟环境）。"""
    appdest, pkgvar = _setup_layout(tmp_path)
    r = _run_setup(tmp_path, appdest, pkgvar, {"FNMUSICEXT_REBUILD_VENV": "true"})
    assert r.returncode == 0, r.stderr
    assert "在线音乐与管理页暂不可用" in r.stderr
    assert "不受影响" in r.stderr


def test_setup_online_disabled_skips_musicbox_venv(tmp_path):
    appdest, pkgvar = _setup_layout(tmp_path)
    r = _run_setup(tmp_path, appdest, pkgvar, {
        "FNMUSICEXT_REBUILD_VENV": "true", "wizard_online_enabled": "false"})
    assert r.returncode == 0, r.stderr
    info = (pkgvar / "logs" / "info.log").read_text(encoding="utf-8")
    assert "待建虚拟环境: proxy（在线音乐=false）" in info
    assert ".venv-musicbox" not in info


def test_setup_missing_mode_only_builds_what_is_absent(tmp_path):
    """应用设置保存（REBUILD_VENV=missing）：已有的虚拟环境不重建。"""
    appdest, pkgvar = _setup_layout(tmp_path, "FNMUSIC_ONLINE_ENABLED='false'\n")
    uvicorn = pkgvar / "app" / ".venv-proxy" / "bin" / "uvicorn"
    uvicorn.parent.mkdir(parents=True)
    uvicorn.write_text("#!/bin/sh\n", encoding="utf-8")
    uvicorn.chmod(0o755)
    r = _run_setup(tmp_path, appdest, pkgvar, {"FNMUSICEXT_REBUILD_VENV": "missing"})
    assert r.returncode == 0, r.stderr
    info = (pkgvar / "logs" / "info.log").read_text(encoding="utf-8")
    assert "虚拟环境齐全，无需补建" in info

    # 打开在线音乐后再保存：只补建缺失的 musicbox
    r = _run_setup(tmp_path, appdest, pkgvar, {
        "FNMUSICEXT_REBUILD_VENV": "missing", "wizard_online_enabled": "true"})
    assert r.returncode == 0, r.stderr
    info = (pkgvar / "logs" / "info.log").read_text(encoding="utf-8")
    assert "待建虚拟环境: musicbox（在线音乐=true）" in info


def test_config_callback_builds_missing_venvs():
    src = (REPO / "cmd" / "config_callback").read_text(encoding="utf-8")
    assert "FNMUSICEXT_REBUILD_VENV=missing" in src


def test_total_failure_does_not_spawn_ui_or_watchdog(layout):
    """全部失败时应用中心会显示未运行，后台就不能再挂着新拉起的管理页 / 看门狗。"""
    (layout["run_dir"] / ".env").write_text(
        "FNMUSIC_ONLINE_ENABLED='false'\nFNMUSIC_WATCHDOG_INTERVAL_S='30'\n", encoding="utf-8")
    r = _run_start(layout, enhance_rc=1)
    assert r.returncode == 1
    info = (layout["pkgvar"] / "logs" / "info.log").read_text(encoding="utf-8")
    assert "启动看门狗" not in info
    assert "管理页面" not in info
    assert not (layout["pkgvar"] / "watchdog.pid").exists()
