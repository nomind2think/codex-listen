"""在临时用户目录中验证无 systemd 时的后台启停，不连接实际 Codex。"""

import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import service


class BackgroundTest(unittest.TestCase):
    def test_background_lifecycle(self):
        """真实启动播放器，模拟 uv 使用当前测试环境，确保不联网下载依赖。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        config = home / ".config/codex-listen"
        config.mkdir(parents=True)
        (config / "port").write_text(str(port))
        (home / ".codex").mkdir()
        key = home / ".codex" / f"codex-listen-{port}.chat.key"
        key.write_text("t" * 32)
        launcher = home / "uv"
        launcher.write_text('#!/bin/sh\nexec "$TEST_PYTHON" listen.py all\n')
        launcher.chmod(0o700)

        def run(action, expected=0):
            result = subprocess.run(
                [str(service.ROOT / f"{action}.sh")],
                env={
                    "HOME": str(home),
                    "HTTPS_PROXY": "",
                    "https_proxy": "",
                    "PATH": f"{home}:{os.environ['PATH']}",
                    "TEST_PYTHON": sys.executable,
                },
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
            return result.stdout

        self.addCleanup(run, "stop")
        run("status", 3)
        run("start")
        before = run("status")
        self.assertEqual(run("start"), before)
        run("restart")
        self.assertNotEqual(run("status"), before)
        run("stop")
        run("status", 3)
        self.assertNotIn(key.read_text(), (home / "codex-listen.log").read_text())
