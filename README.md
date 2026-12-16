# Codex Listen

在浏览器里继续本机 Codex CLI 的主会话，查看流式回答，按需收听最终回复。页面、Markdown 渲染和会话控制都在本机运行。服务只监听 `127.0.0.1`，可以从 Windows 访问本机 WSL，也可以通过 SSH 转发访问远端。

## 在 WSL 安装

在 WSL 的 Linux 文件系统中克隆项目。首次安装默认使用 8767，已有安装可以直接按下方「更新」操作。

```bash
mkdir -p ~/projects/some
cd ~/projects/some
git clone https://github.com/nomind2think/codex-listen.git
cd codex-listen
./install.sh --port 8767
```

在 WSL 内需要有 Git、Python 3、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和支持本机 app-server 的 Codex CLI。先确认 WSL 中能用 `codex` 正常对话。安装脚本会让 uv 准备 Python 3.13 或更高版本及脚本声明的依赖，首次运行通常需要联网。

在 Windows 浏览器中打开安装命令打印的完整地址并收藏。链接带有能发起 Codex 任务的密钥，请勿分享。安装成功后播放器已在后台运行。

## 启动、停止和状态

在仓库目录执行以下命令，脚本自动选择可用的 systemd 用户服务或 nohup 后台进程。

| 命令 | 作用 |
| --- | --- |
| `./start.sh` | 启动播放器。已经运行时不会再启动一份 |
| `./status.sh` | 查看运行状态。未运行时退出码为 3 |
| `./stop.sh` | 停止播放器，保留 Codex 会话、固定 Key 和收听设置 |
| `./restart.sh` | 重启播放器。已打开的网页会自动重连 |
| `./update.sh` | 应用已拉取的代码，准备依赖并重启播放器 |

没有 systemd 的 WSL 可以关掉启动命令所在的终端。WSL 发行版仍需保持运行，完全退出后下次进入 WSL 请执行 `./start.sh`。如果之前在同一仓库用 `nohup uv run --offline --script listen.py all` 手动启动过，脚本可以直接识别这个进程。查看后台日志用 `tail -n 30 ~/codex-listen.log`。

支持 systemd 时，安装脚本会注册并启用 `codex-listen.service` 用户服务，查看日志用 `journalctl --user -u codex-listen.service -n 30`。两种方式都不会修改 Codex 登录信息、启动 SSH 隧道或更改系统的 linger 设置。

## 端口和本机配置

| 用途 | 地址 | 会话来源 |
| --- | --- | --- |
| 办公室 dev | `127.0.0.1:8766`，通过已有 SSH 隧道 | dev 上的 Codex |
| 笔记本 WSL | `127.0.0.1:8767`，Windows 直接访问 | WSL 中的 Codex |

两台机器运行同一份代码。并行使用时给 SSH 转发和 WSL 本地服务分配不同端口。离开办公室后，本机服务不依赖 dev。项目、历史会话、运行中的任务和认证信息各自在本机维护。

- 直接运行 `./install.sh` 时，首次默认用 `8767`，之后读取 `~/.config/codex-listen/port`。要更换端口，重新执行 `./install.sh --port 其他端口号`。每个用户安装一个服务。
- 固定密钥按端口存入 `~/.codex/codex-listen-端口号.chat.key`，权限为 `600`。换端口会保留原文件，换回原端口时可继续使用原书签。
- 安装时会把 `~/.codex/skills/voice` 链接到仓库中的 Skill，已有同名 Skill 会保留。旧版 Skill 若写死端口，请保持对应端口一致。
- systemd 服务可选读取 `~/.config/codex-listen/environment` 中的代理配置，nohup 进程继承当前终端的环境变量。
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

在安装目录执行以下命令。首次从旧版升级也用这组命令。

```bash
git pull --ff-only
./update.sh
./status.sh
```

更新沿用本机端口和密钥。前端版本变化时，已打开的网页会自动刷新。同版重连不会刷新。
