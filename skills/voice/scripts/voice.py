"""通过当前用户的本地套接字控制 Codex 回答朗读，只传会话标识和动作。"""

import argparse
import os
import socket
from pathlib import Path


def main() -> None:
    """会话由 Codex 注入，禁止在普通终端缺少会话时猜测控制目标。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["on", "off", "once", "skip", "status"])
    action = parser.parse_args().action
    thread = os.getenv("CODEX_THREAD_ID")
    if not thread:
        raise SystemExit("请在目标 Codex 会话中使用 $voice。")
    try:
        port = int(
            (Path.home() / ".config/codex-listen/port").read_text(encoding="ascii")
        )
        control = Path.home() / ".codex" / f"codex-listen-{port}.sock"
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(15)
            client.connect(str(control))
            client.sendall(f"{thread} {action}\n".encode())
            with client.makefile(encoding="utf-8") as response:
                result = response.readline().strip()
    except OSError as exc:
        raise SystemExit(f"无法联系本机 codex-listen 播放器（{type(exc).__name__}）。")
    if not result or result.startswith("失败"):
        raise SystemExit(result or "播放器没有返回控制结果。")
    print(result)


if __name__ == "__main__":
    main()
