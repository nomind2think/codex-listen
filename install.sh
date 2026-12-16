#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
root=$(pwd -P)
config="$HOME/.config/codex-listen"
unit="$HOME/.config/systemd/user/codex-listen.service"
skill="$HOME/.codex/skills/voice"
previous=
if [[ -f "$config/port" ]]; then previous=$(<"$config/port"); fi

case "$#:${1:-}" in
  0:) port=${previous:-8767} ;;
  2:--port) port=$2 ;;
  1:--help|1:-h) echo '用法：./install.sh [--port 8767]，省略时复用已安装端口。'; exit 0 ;;
  *) echo '用法：./install.sh [--port 8767]' >&2; exit 2 ;;
esac
if [[ ! $port =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    echo '端口必须是 1 到 65535 的整数。' >&2
    exit 2
fi
if [[ -f "$unit" && -z "$previous" && $# == 0 ]]; then
    echo '已有旧版服务，请用 --port 明确指定需要保留的原端口。' >&2
    exit 1
fi
for tool in codex python3 uv; do
    command -v "$tool" >/dev/null || { echo "请先在本机安装 $tool。" >&2; exit 1; }
done
if [[ ${CODEX_HOME:-"$HOME/.codex"} != "$HOME/.codex" ]]; then
    echo '当前仅支持默认的 ~/.codex 目录。' >&2
    exit 1
fi

# 先准备脚本声明的 Python 和依赖，后台启动时只用本机缓存。
uv run --script listen.py --help >/dev/null
mkdir -p "$config" "$HOME/.codex/skills"
key="$HOME/.codex/codex-listen-$port.chat.key"
# 旧版服务直接在启动参数中指定端口，迁移时仍可能占用自己的端口。
if [[ -z "$previous" && -f "$unit" && -f "$key" ]]; then previous=$port; fi
python3 - "$key" "$port" "$previous" <<'PY'
import re
import secrets
import socket
import sys
from pathlib import Path

key, port, previous = sys.argv[1:]
path = Path(key)
if port != previous:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", int(port)))
        except OSError as exc:
            sys.exit(f"端口 {port} 不可用，请通过 --port 指定其他端口。{exc}")
if path.exists():
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", path.read_text(encoding="ascii").strip()):
        sys.exit("已有密钥格式无效，已停止安装，原文件未改动。")
elif previous == port:
    sys.exit("已安装端口的密钥缺失，请先恢复原密钥。")
else:
    # 独占创建，避免并发安装时覆盖已经收藏的密钥。
    with path.open("x", encoding="ascii") as output:
        output.write(secrets.token_urlsafe(24) + "\n")
path.chmod(0o600)
PY
printf '%s\n' "$port" > "$config/port"
if [[ ! -e "$skill" && ! -L "$skill" ]]; then
    ln -s "$root/skills/voice" "$skill"
elif [[ ! "$skill" -ef "$root/skills/voice" ]]; then
    echo '保留了已有的 $voice，请确认其使用相同端口。' >&2
fi

if systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$(dirname "$unit")"
    uv_bin=$(command -v uv)
    cat > "$unit" <<UNIT
[Unit]
Description=Codex Listen

[Service]
Type=exec
WorkingDirectory=${root//%/%%}
EnvironmentFile=-%h/.config/codex-listen/environment
ExecStart="${uv_bin//%/%%}" run --offline --script listen.py all
Restart=on-failure
RestartSec=5s
UMask=0077
StandardOutput=null
StandardError=journal

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable codex-listen.service
    systemctl --user restart codex-listen.service
    # 重启后旧套接字文件可能还在，实际读取页面确认对话功能已就绪。
    python3 - "$port" <<'PY'
import http.client
import sys
import time

for _ in range(50):
    conn = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=1)
    try:
        conn.request("GET", "/")
        if b'id="views"' in conn.getresponse().read():
            break
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    time.sleep(0.2)
else:
    sys.exit("启动失败，请查看 journalctl --user -u codex-listen.service -n 30。")
PY
    systemctl --user is-active --quiet codex-listen.service
    echo "codex-listen 已启动，端口 $port。"
else
    echo '未检测到 systemd 用户服务。请在仓库目录执行以下命令并保持终端开启。'
    echo 'uv run --offline --script listen.py all'
fi
if [[ ! -S "$HOME/.codex/app-server-control/app-server-control.sock" ]]; then
    echo '尚未发现本机 Codex 控制套接字。请启动 codex app-server daemon start 并打开 Codex 会话。'
fi
if [[ -t 1 ]]; then
    printf '仅供本人使用，请勿分享完整链接。\nhttp://127.0.0.1:%s/#' "$port"
    cat "$key"
    echo
else
    echo "密钥保存在 $key，非交互输出已隐藏链接。"
fi
