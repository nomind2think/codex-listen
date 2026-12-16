"""管理本机 Codex Listen。优先交给用户服务，无 systemd 时管理独立后台进程。"""

from __future__ import annotations

import argparse
import fcntl
import http.client
import os
import shutil
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
PORT_FILE = HOME / ".config/codex-listen/port"
UNIT = "codex-listen.service"
LOG = HOME / "codex-listen.log"


def _player_pid(port: int) -> int | None:
    """由控制套接字识别实际播放器，兼容手动 nohup 启动且没有 PID 文件的实例。"""
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(2)
        try:
            client.connect(str(HOME / ".codex" / f"codex-listen-{port}.sock"))
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        cred = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        pid, uid, _ = struct.unpack("3i", cred)
        proc = Path("/proc") / str(pid)
        args = (proc / "cmdline").read_bytes().split(b"\0")
        if (
            uid != os.getuid()
            or len(args) < 2
            or (proc / "cwd" / os.fsdecode(args[1])).resolve() != ROOT / "listen.py"
        ):
            raise SystemExit("控制套接字属于其他程序或其他安装目录，已取消操作。")
        # 沿用只读的状态查询，让旧版播放器也能正常结束这次连接。
        client.sendall(b"- status\n")
        client.recv(1024)
        return pid


def _wait_ready(port: int, process: subprocess.Popen | None = None) -> None:
    """检查实际页面，避免把上次退出留下的套接字误判为启动成功。"""
    for _ in range(50):
        if process is not None and process.poll() is not None:
            break
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            if _player_pid(port):
                conn.request("GET", "/")
                if b'id="views"' in conn.getresponse().read():
                    return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        time.sleep(0.2)
    log = LOG if process is not None else f"journalctl --user -u {UNIT} -n 30"
    raise SystemExit(f"播放器未能在端口 {port} 启动，请查看 {log}。")


def _background(action: str, port: int) -> None:
    """仅管理当前仓库的实例。进程脱离终端后仍依赖 WSL 发行版保持运行。"""
    pid = _player_pid(port)
    if action == "status" or (action == "start" and pid):
        if not pid:
            print(f"codex-listen 未运行，端口 {port}。")
            raise SystemExit(3)
        print(f"codex-listen 正在运行，端口 {port}，PID {pid}。")
        return

    if (
        action != "stop"
        and not (HOME / ".codex" / f"codex-listen-{port}.chat.key").is_file()
    ):
        raise SystemExit("固定密钥缺失，请恢复原密钥。")
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if not (Path("/proc") / str(pid) / "cwd").is_symlink():
                break
            time.sleep(0.1)
        else:
            raise SystemExit(f"播放器 PID {pid} 尚未退出。")
    if action == "stop":
        print("codex-listen 已停止。")
        return

    with LOG.open("ab") as log:
        process = subprocess.Popen(
            ["nohup", "uv", "run", "--offline", "--script", "listen.py"],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _wait_ready(port, process)
    print(f"codex-listen 已在后台启动，端口 {port}，日志 {LOG}。")


def main() -> None:
    """按本机安装方式执行启停命令，保留 systemctl 的状态退出码。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "restart", "status"))
    action = parser.parse_args().action
    os.umask(0o077)
    # 先检查新配置，避免停止正常运行的播放器后才发现错误。
    if action in ("start", "restart") and PORT_FILE.with_name("config.toml").exists():
        check = subprocess.run(
            ["uv", "run", "--offline", "--script", "listen.py", "--check-config"],
            cwd=ROOT,
            check=False,
            stdout=subprocess.PIPE,
            text=True,
        )
        if check.returncode:
            raise SystemExit(check.returncode)
        if PORT_FILE.exists() and check.stdout.strip() != PORT_FILE.read_text().strip():
            raise SystemExit("端口已变更，请执行 ./update.sh 同步密钥与 $voice 端口。")
    if (
        (HOME / ".config/systemd/user" / UNIT).is_file()
        and shutil.which("systemctl")
        and subprocess.run(
            ["systemctl", "--user", "show-environment"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    ):
        result = subprocess.run(
            ["systemctl", "--user", action, UNIT, "--no-pager"], check=False
        )
        if result.returncode or action in ("status", "stop"):
            raise SystemExit(result.returncode)
        if PORT_FILE.exists():
            port = int(PORT_FILE.read_text())
            _wait_ready(port)
            print(f"codex-listen 已启动，端口 {port}。")
        return
    if not PORT_FILE.is_file():
        raise SystemExit("请先执行 ./install.sh 安装播放器。")
    with PORT_FILE.open() as config:
        # 同一时刻只允许一个命令检查并改变后台进程，避免重复启动。
        fcntl.flock(config, fcntl.LOCK_EX)
        _background(action, int(config.read()))


if __name__ == "__main__":
    main()
