"""从已停用的 fnmusicext 复制配置和账户数据，不修改旧应用。"""

import os
from pathlib import Path
import shutil
import subprocess
import sys


def check_stopped(legacy):
    result = subprocess.run(
        ["systemctl", "is-active", "--quiet", "fnmusic-ext.service"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if result.returncode == 0:
        raise RuntimeError("请先停止脚本安装的 fnmusic-ext.service，再启动合并版。")
    for name in ("proxy", "musicbox", "ui", "watchdog"):
        pid_file = legacy / (name + ".pid")
        if not pid_file.is_file():
            continue
        value = pid_file.read_text().strip()
        if not value.isdecimal() or int(value) <= 0:
            continue
        try:
            os.kill(int(value), 0)
        except ProcessLookupError:
            continue
        raise RuntimeError("请先在应用中心停用旧版「飞牛音乐扩展（网易云）」fnmusicext，再启动合并版。")


def migrate(legacy, destination):
    env_file = destination / "app/.env"
    source_env = legacy / "app/.env"
    if env_file.exists() or (destination / ".env.preserved").exists() or not source_env.exists():
        return

    for relative in ("musicbox-data", "app/musicbox-data", "playlist_cache",
                     "app/online_favorites", "app/play_history"):
        source = legacy / relative
        target = destination / relative
        if source.is_dir() and not target.exists():
            shutil.copytree(source, target)

    content = source_env.read_text(encoding="utf-8")
    for old_path in (legacy.resolve(), legacy):
        content = content.replace(str(old_path) + "/", str(destination) + "/")
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.touch(mode=0o600)
    env_file.write_text(content, encoding="utf-8")
    (destination / "legacy.migrated").touch()
    print("已复制旧扩展配置、网易云登录凭证、在线收藏和播放历史；旧数据保持原样。")


def main():
    action, target = sys.argv[1:]
    legacy = Path(os.environ.get("FNMUSIC_LEGACY_VAR", "/var/apps/fnmusicext/var"))
    check_stopped(legacy)
    if action == "migrate":
        migrate(legacy, Path(target))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
