#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ ! -s "$HOME/.config/codex-listen/port" ]]; then
    echo '请先执行 ./install.sh 安装并记录本机端口。' >&2
    exit 1
fi
exec ./install.sh
