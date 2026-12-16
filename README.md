# Codex Listen

在浏览器里继续本机 Codex CLI 的主会话，查看流式回答，按需收听最终回复。页面、Markdown 渲染和会话控制都在本机运行。服务只监听 `127.0.0.1`，可以从 Windows 访问本机 WSL，也可以通过 SSH 转发访问远端。

## 在 WSL 安装

在能连接 dev 时，把代码克隆到 WSL 的 Linux 文件系统。以下命令假设 SSH 别名为 `dev`，仓库在远端用户的 `~/projects/some/codex-listen`。

```bash
mkdir -p ~/projects/some
cd ~/projects/some
git clone dev:projects/some/codex-listen
cd codex-listen
./install.sh --port 8767
```

如果已从旧地址克隆，在已有的 WSL 仓库里执行 `git remote set-url origin dev:projects/some/codex-listen` 即可继续拉取更新。

在 WSL 内需要有 Git、Python 3、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和支持本机 app-server 的 Codex CLI。先确认 WSL 中能用 `codex` 正常对话。安装脚本会让 uv 准备 Python 3.13 或更高版本及脚本声明的依赖，首次运行通常需要联网。

在 Windows 浏览器中打开安装命令打印的完整地址并收藏。链接带有能发起 Codex 任务的密钥，请勿分享。没有 systemd 用户服务时，另开一个 WSL 终端，在仓库目录运行以下命令并保持终端开启。

```bash
uv run --offline --script listen.py all
```

支持 systemd 时，脚本会注册并启用 `codex-listen.service` 用户服务。WSL 发行版需要保持运行。安装不会修改 Codex 登录信息、启动 SSH 隧道或更改系统的 linger 设置。

## 端口和本机配置

| 用途 | 地址 | 会话来源 |
| --- | --- | --- |
| 办公室 dev | `127.0.0.1:8766`，通过已有 SSH 隧道 | dev 上的 Codex |
| 笔记本 WSL | `127.0.0.1:8767`，Windows 直接访问 | WSL 中的 Codex |

两台机器运行同一份代码。并行使用时给 SSH 转发和 WSL 本地服务分配不同端口。离开办公室后，本机服务不依赖 dev。项目、历史会话、运行中的任务和认证信息各自在本机维护。

- 直接运行 `./install.sh` 时，首次默认用 `8767`，之后读取 `~/.config/codex-listen/port`。要更换端口，重新执行 `./install.sh --port 其他端口号`。每个用户安装一个服务。
- 固定密钥按端口存入 `~/.codex/codex-listen-端口号.chat.key`，权限为 `600`。换端口会保留原文件，换回原端口时可继续使用原书签。
- 安装时会把 `~/.codex/skills/voice` 链接到仓库中的 Skill，已有同名 Skill 会保留。旧版 Skill 若写死端口，请保持对应端口一致。
- 服务可选读取 `~/.config/codex-listen/environment` 中的代理配置。安装脚本不会从 dev 复制该文件。
- 迁移已有的旧版服务时，先确认原端口和密钥文件，再在目标仓库执行 `./install.sh --port 8766`（以原端口为准）。此操作会改写用户服务的启动路径并重启播放器。

需要找回书签时，在对应机器的私有终端执行以下命令。

```bash
port=$(cat ~/.config/codex-listen/port)
printf 'http://127.0.0.1:%s/#' "$port"
cat "$HOME/.codex/codex-listen-$port.chat.key"
echo
```

## 使用和排查

1. 在本机打开一个 Codex 主会话。页面会连接 `~/.codex/app-server-control/app-server-control.sock`。若未连接，检查 `codex app-server daemon version`。守护进程未运行时，可执行 `codex app-server daemon start`，再用 `codex --remote unix://` 打开连接同一服务的 CLI。
2. 选择会话后可以继续提问。工具审批留在 CLI。回答生成时网页显示公开进度，完成后才可朗读。
3. 点击「开始收听」。可以听全部主会话，也可以选「仅 $voice 开启的会话」，在 CLI 中用 `$voice` 或 `$voice 停止` 控制单个会话。网页可为一条消息选择「这次朗读」或「这次不读」。Esc 停止收听。
4. 智能朗读读取本机 `~/.codex/config.toml` 的 `model`、`model_provider`、对应提供方的 `base_url` 和 `~/.codex/auth.json` 的 `OPENAI_API_KEY`。它将待朗读正文发到 CPA 的 Responses 接口，会消耗模型额度。选「直接朗读原文」可跳过改写。选 Edge 音色时，朗读文本发给微软合成。只用本机中文语音和直接朗读可以避免这两项外发。与公网 CPA 对话仍需联网。

## 更新

在能连接 Git 源仓库时，在安装目录执行以下命令。

```bash
git pull --ff-only
./update.sh
```

脚本沿用本机端口和密钥，准备依赖并重启用户服务。前台运行时先停止原进程，再按提示启动。前端版本变化时，已打开的网页会自动刷新。同版重连不会刷新。

```bash
systemctl --user status codex-listen.service
journalctl --user -u codex-listen.service -n 30
```
