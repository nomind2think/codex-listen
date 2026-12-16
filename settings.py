"""读取 Codex Listen 的本机配置。示例文件也是唯一的内置默认值来源。"""

import json
import re
import tomllib
from pathlib import Path
from uuid import UUID

TEMPLATE = Path(__file__).with_name("config.example.toml").read_text(encoding="utf-8")
DEFAULTS = tomllib.loads(TEMPLATE)

CHOICES = {
    "server.host": ("127.0.0.1",),
    "voice.engine": ("edge", "local"),
    "voice.speaker": ("Xiaoxiao", "Yunxi", "Yunyang"),
    "voice.speed": (0.8, 1, 1.15, 1.25, 1.5, 1.75, 2),
    "smart.provider": ("codex",),
    "smart.reasoning_effort": ("none", "minimal", "low", "medium", "high", "xhigh"),
    "ui.theme": ("light", "dark"),
    "ui.default_view": ("chat", "listen"),
    "ui.send_key": ("Enter", "Ctrl+Enter"),
}


def load(port: int | None = None) -> dict:
    """启动参数优先。未声明端口时沿用旧版安装端口，避免切换到另一份密钥。"""
    folder = Path.home() / ".config/codex-listen"
    path = folder / "config.toml"
    result = tomllib.loads(TEMPLATE)
    custom = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for section, fields in custom.items():
        if section not in result or not isinstance(fields, dict):
            raise ValueError(f"未知配置段 [{section}]")
        for name, value in fields.items():
            field = f"{section}.{name}"
            if name not in result[section]:
                raise ValueError(f"未知配置项 {field}")
            default = result[section][name]
            if type(value) is not type(default) and not (
                field == "voice.speed" and type(value) is int
            ):
                raise ValueError(f"{field} 类型应与示例配置一致")
            if field in CHOICES and value not in CHOICES[field]:
                raise ValueError(f"{field} 可选值为 {CHOICES[field]}")
            if type(default) is int and value <= 0:
                raise ValueError(f"{field} 必须是正整数")
            result[section][name] = value

    saved = folder / "port"
    if port is not None:
        result["server"]["port"] = port
    elif "port" not in custom.get("server", {}) and saved.is_file():
        result["server"]["port"] = int(saved.read_text(encoding="ascii"))
    if not 1 <= result["server"]["port"] <= 65535:
        raise ValueError("server.port 必须在 1 到 65535 之间")
    scope = result["voice"]["scope"]
    if scope not in ("all", "selected"):
        try:
            UUID(scope)
        except ValueError:
            raise ValueError("voice.scope 应为 all、selected 或完整会话 ID") from None
    return result


def install(port: int) -> None:
    """首次安装写入模板。显式改端口只更新对应字段，保留用户的注释和其他设置。"""
    path = Path.home() / ".config/codex-listen/config.toml"
    original = path.read_text(encoding="utf-8") if path.exists() else TEMPLATE
    data = tomllib.loads(original)
    if path.exists() and data.get("server", {}).get("port", port) == port:
        return
    data["server"]["port"] = port
    changed = re.sub(
        r"(?m)^([ \t]*port[ \t]*=[ \t]*)[^#\n \t]+", rf"\g<1>{port}", original
    )
    if tomllib.loads(changed) != data:
        raise ValueError("请在 [server] 段单独一行填写 port 再安装")
    pending = path.with_suffix(".tmp")
    pending.write_text(changed, encoding="utf-8")
    pending.replace(path)


def for_browser(config: dict) -> str:
    """仅嵌入界面需要的选项。代理、凭据、会话标识和模型设置不进入公开页面。"""
    server = config["server"]
    voice = config["voice"].copy()
    if voice["scope"] not in ("all", "selected"):
        voice["scope"] = ""
    public = {
        "voice": voice,
        "ui": config["ui"],
        "auto_refresh": server["auto_refresh"],
        "reconnect_interval": server["reconnect_interval"],
    }
    return json.dumps(public).replace("<", r"\u003c")
