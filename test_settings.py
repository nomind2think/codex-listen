"""验证本机配置优先级、升级保留和发给浏览器的信息边界。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import settings


class SettingsTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        folder = home / ".config/codex-listen"
        folder.mkdir(parents=True)
        self.path = folder / "config.toml"

    def test_upgrade_and_port_priority(self):
        """旧版端口迁移后，命令行覆盖配置；修改端口保留其他偏好和注释。"""
        self.path.with_name("port").write_text("18767\n")
        settings.install(settings.load()["server"]["port"])
        self.assertEqual(settings.load()["server"]["port"], 18767)
        self.path.write_text("[server]\nport = 8767 # WSL\n[voice]\nspeed = 2\n")
        self.assertEqual(settings.load()["server"]["port"], 8767)
        self.assertEqual(settings.load(8766)["server"]["port"], 8766)
        settings.install(8766)
        self.assertIn("8766 # WSL", self.path.read_text())
        self.assertEqual(settings.load()["voice"]["speed"], 2)

    def test_browser_excludes_private_values(self):
        self.path.write_text(
            '[server]\nproxy = "http://proxy.invalid"\n'
            '[smart]\nmodel = "private-model"\n'
            '[voice]\nscope = "00000000-0000-0000-0000-000000000001"\n'
            '[ui]\ntheme = "dark"\n'
        )
        public = settings.for_browser(settings.load())
        self.assertNotIn("proxy.invalid", public)
        self.assertNotIn("private-model", public)
        self.assertNotIn("00000000", public)
        self.assertEqual(json.loads(public)["ui"]["theme"], "dark")
        self.assertEqual(json.loads(public)["voice"]["speed"], 1.25)

    def test_configuration_errors_identify_field(self):
        for section, name, invalid in [
            ("server", "host", '"0.0.0.0"'),
            ("server", "port", "65536"),
            ("ui", "history_size", "0"),
            ("voice", "scope", '"selected"'),
            ("voice", "smart", '"false"'),
            ("voice", "speed", "3"),
            ("smart", "unknown", "1"),
        ]:
            with self.subTest(name=name):
                self.path.write_text(f"[{section}]\n{name} = {invalid}")
                with self.assertRaisesRegex(ValueError, f"{section}.{name}"):
                    settings.load()
