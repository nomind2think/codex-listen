# Codex Listen

在浏览器里继续本机 Codex CLI 的主会话，查看流式回答，按需收听最终回复，也可以导入电子书连续听读。页面、Markdown 渲染和会话控制都在本机运行。服务只监听 `127.0.0.1`，可以从 Windows 访问本机 WSL，也可以通过 SSH 转发访问远端。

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
| `./test-speech.sh` | 查询 CPA 模型列表并测试 Edge 合成，无需启动或重启播放器 |

没有 systemd 的 WSL 可以关掉启动命令所在的终端。WSL 发行版仍需保持运行，完全退出后下次进入 WSL 请执行 `./start.sh`。如果之前在同一仓库用 `nohup uv run --offline --script listen.py all` 手动启动过，脚本可以直接识别这个进程。查看后台日志用 `tail -n 30 ~/codex-listen.log`。

支持 systemd 时，安装脚本会注册并启用 `codex-listen.service` 用户服务，查看日志用 `journalctl --user -u codex-listen.service -n 30`。两种方式都不会修改 Codex 登录信息、启动 SSH 隧道或更改系统的 linger 设置。

## 端口和本机配置

| 用途 | 地址 | 会话来源 |
| --- | --- | --- |
| 办公室 dev | `127.0.0.1:8766`，通过已有 SSH 隧道 | dev 上的 Codex |
| 笔记本 WSL | `127.0.0.1:8767`，Windows 直接访问 | WSL 中的 Codex |

两台机器运行同一份代码。并行使用时给 SSH 转发和 WSL 本地服务分配不同端口。离开办公室后，本机服务不依赖 dev。项目、历史会话、运行中的任务和认证信息各自在本机维护。

- 每个用户安装一个服务。端口依次取自显式传入的 `--port`、本机配置的 `server.port`、旧版安装记录和内置默认值 `8767`。安装脚本把生效端口写入 `~/.config/codex-listen/port`，供管理脚本使用。
- 固定密钥按端口存入 `~/.codex/codex-listen-端口号.chat.key`，权限为 `600`。换端口会保留原文件，换回原端口时可继续使用原书签。
- CPA 智能改写和 Edge 语音共用本机代理，优先使用 `server.proxy`，留空时依次读取 `HTTPS_PROXY` 和 `https_proxy`。都未配置时直连。该设置也适用于 HTTP 的 CPA 地址，此时代理能看到认证头和正文，请仅使用可信代理。代理连接失败时不会自动切换到直连。
- systemd 服务可读取 `~/.config/codex-listen/environment`，无 systemd 的 WSL 后台进程继承启动终端中已导出的变量。修改代理后运行 `./restart.sh`。
- 迁移已有的旧版服务时，先确认原端口和密钥文件，再在目标仓库执行 `./install.sh --port 8766`（以原端口为准）。此操作会改写用户服务的启动路径并重启播放器。

需要找回书签时，在对应机器的私有终端执行以下命令。

```bash
port=$(cat ~/.config/codex-listen/port)
printf 'http://127.0.0.1:%s/#' "$port"
cat "$HOME/.codex/codex-listen-$port.chat.key"
echo
```

## 设置默认值

首次安装或更新时会在本机生成 `~/.config/codex-listen/config.toml`。已有文件会保留，缺少的选项沿用 [config.example.toml](config.example.toml) 中的默认值。日常只需编辑本机文件。下面是一份精简配置。

```toml
[voice]
speaker = "Xiaoxiao"
speed = 1.25
smart = true
scope = "all"
auto_listen = false
remember_state = true

[ui]
theme = "light"
default_view = "chat"
```

首次打开时点击「开始收听」，之后同一浏览器会记住收听开关，直到主动停止。浏览器限制自动播放时需要再点一次。`scope = "all"` 收听当前和新开的主会话。只想听一个会话时，可以在网页选择，也可以将 `scope` 设为完整的主会话 ID。

浏览器记住的偏好优先于配置文件。打开「播放设置」可以查看哪些选项由浏览器记住，点「恢复默认并刷新」会清除当前站点保存的偏好和收听开关，保留当前会话和草稿。要始终使用配置文件的默认值，可将 `ui.remember_preferences` 和 `voice.remember_state` 都设为 `false`。

普通设置改完执行 `./restart.sh`。修改 `server.port` 后执行 `./update.sh`，也可以直接执行 `./install.sh --port 8767` 指定目标端口。脚本会先检查配置，遇到语法错误、未知字段或不支持的选项时会在停服前退出。只想校验配置并查看端口时执行以下命令。

```bash
uv run --offline --script listen.py --check-config
```

## 使用和排查

1. 在本机打开一个 Codex 主会话。页面会连接 `~/.codex/app-server-control/app-server-control.sock`。若未连接，检查 `codex app-server daemon version`。守护进程未运行时，可执行 `codex app-server daemon start`，再用 `codex --remote unix://` 打开连接同一服务的 CLI。
2. 选择会话后可以继续提问。工具审批留在 CLI。回答生成时网页显示公开进度，完成后才可朗读。
3. 点击「开始收听」。在对话页可以单独静音或恢复当前会话。发送消息时可选「这次朗读」或「这次不读」，下一轮恢复会话设置。Esc 停止收听。
4. 智能朗读读取本机 `~/.codex/config.toml` 的 `model`、`model_provider`、对应提供方的 `base_url` 和 `~/.codex/auth.json` 的 `OPENAI_API_KEY`。它将待朗读正文发到配置的 Responses 接口，会消耗模型额度。`smart.model` 可单独指定改写模型，`smart.fallback = false` 可在改写失败时跳过该条。选「直接朗读原文」可跳过改写。
5. 选 Edge 音色时，朗读文本发给微软合成。项目名和会话名默认不读，启用 `voice.announce_project` 或 `voice.announce_session` 后，对应名称会在改写完成后加入朗读文本。只用本机中文语音和直接朗读可以避免这两项外发。与公网 CPA 对话仍需联网。

智能朗读时，「收听」页自动显示当前朗读稿。在「对话」页点击回答下方的「朗读稿」可展开或收起，改写失败并回退时标为「原文朗读」。查看稿件不会播放语音或额外调用模型。当前标签页在内存中保留最近 100 条，刷新或关闭页面后清空。

### 测试 CPA 和 Edge

在出现问题的机器上进入仓库目录，执行以下命令。WSL 和 dev 需要分别测试。

```bash
./test-speech.sh
```

命令读取磁盘配置和当前终端的代理环境变量。先核对输出的代理地址、模型和超时是否与播放器启动日志一致。通过 systemd 的 `environment` 文件单独设置的代理不会自动导入终端。普通启动仅检查代理 TCP 端口，不调用下面的接口。

- CPA 使用改写凭据请求 `GET {base_url}/models`，HTTP 200 且列表包含当前模型才通过。此项不调用 `POST {base_url}/responses`，不消耗生成 Token，也无法验证改写耗时。部分服务可能不提供模型列表。
- Edge 用配置文件中的音色合成固定短句「语音测试」，收到非空音频并正常结束才通过。只显示字节数和耗时，不播放、不保存音频。

两项分别报告结果，任一未通过时命令退出码为 1。测试不读取对话或书籍。代理 TCP 连接失败时，先检查地址、端口和 WSL 到宿主机的网络。

### 排查智能朗读回退

在运行播放器的机器上查看最近 20 条改写失败记录。通过 SSH 隧道听 dev 时查 dev，本机 WSL 独立播放时查 WSL。两台机器的日志各自保存。

无 systemd 的 WSL 使用后台脚本时执行

```bash
grep '口语化失败' ~/codex-listen.log | tail -n 20
```

dev 或使用 systemd 用户服务的 WSL 执行

```bash
journalctl --user -u codex-listen.service -g '口语化失败' -n 20 --no-pager
```

手动在前台运行时查看启动终端。记录包含时间、播放器端口、耗时（`elapsed_ms`）和失败原因。收到 HTTP 响应时，状态码可帮助区分限流、服务端错误和请求成功但缺少正文等情况。`smart.timeout` 是单次改写的总超时，默认 120 秒。升级会保留已有配置。如果本机 `[smart]` 下仍为 `timeout = 25`，可将其改为 `timeout = 120` 后执行 `./restart.sh`。手动停止或跳过不记为失败。排查时只需提供相关失败行，请勿分享完整日志或书签。

## 听书

用原来的书签打开「听书」，点「导入电子书」，选择 EPUB 或 TXT。导入后可以看目录、点击正文定位、调整音色和倍速。点「播放」后逐段高亮、自动翻章，直到暂停或读完。刷新后保留上次的段落，点「继续播放」恢复。要把听书设为首页，可以设置 `ui.default_view = "books"`。

- 使用现代 Chrome 或 Edge，支持普通未加密的文字版 EPUB 和 UTF-8、GB18030 编码的 TXT。单个文件上限 100 MB，EPUB 实际读取的书目和正文解压后合计不超过 40 MB。EPUB 按书目阅读顺序提取文字，图片、脚本和排版不会导入。
- 书架、提取的文字和进度保存在当前浏览器，原始文件不会上传。同一浏览器中的不同地址和端口各有独立书架，清除网站数据会清空对应书架。点击「移除」只删除本地阅读副本和进度。
- 导入、阅读和本机语音都不发送书籍正文。选择 Edge 并点播放后，播放器会把当前段和预读的下一段发给微软合成。每段最多 240 个字符。换音色后需重新点播放。听书不使用 CPA 改写，不需要运行中的 Codex 会话。
- 书籍播放和 Codex 自动收听分别开启。两者同时使用时，Codex 回答会优先插播，队列播完后继续听书。本机语音从被打断的短句恢复。按 Esc 同时暂停听书并关闭自动收听。

## 更新

在已有安装记录（`~/.config/codex-listen/port`）的机器上，在仓库目录执行以下命令。只有旧版 systemd 服务且没有安装记录时，按上面的迁移步骤显式指定原端口。

```bash
git pull --ff-only
./update.sh
./status.sh
```

旧版的 `scope = "selected"` 已移除。如果你在本机配置中手动写过这个值，请先改为 `"all"` 或一个完整的主会话 ID。浏览器曾记住该范围时，在「播放设置」里重新选择收听范围即可。

未改端口时更新沿用原密钥。前端或网页默认值变化时，已打开的网页会自动刷新。同版重连不会刷新。关闭 `server.auto_refresh` 后，后续更新需要手动刷新页面。
