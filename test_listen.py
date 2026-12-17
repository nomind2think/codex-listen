"""验证本机转发和在线朗读边界，不访问真实会话或语音服务。"""

import asyncio
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer

import listen


class PlayerOriginTest(unittest.IsolatedAsyncioTestCase):
    def test_installed_port_overrides_wsl_default(self):
        """新安装避开常用的 8766 隧道，之后从本机配置读取端口。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(listen.Path, "home", return_value=home):
            self.assertEqual(listen.settings.load()["server"]["port"], 8767)
            config = home / ".config/codex-listen"
            config.mkdir(parents=True)
            (config / "port").write_text("18767\n")
            self.assertEqual(listen.settings.load()["server"]["port"], 18767)

    def test_saved_token_survives_restart_and_rejects_empty_file(self):
        """固定对话密钥保持原链接有效，空文件不能用于鉴权。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = home / "codex-listen-8766.chat.key"
        original = "t" * 32
        path.write_text(original + "\n")
        self.assertEqual(listen._link_token(path), original)
        path.write_text("\n")
        with self.assertRaises(ValueError):
            listen._link_token(path)

    async def test_wsl_loopback_origins_follow_selected_port(self):
        """同一条 WSL 隧道可从两个本机地址访问，其他来源不能读会话。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (home / ".codex").mkdir()
        with (
            patch.object(listen.Path, "home", return_value=home),
            patch("sys.argv", ["listen.py", "--port", "8766"]),
            patch.dict(os.environ, HTTPS_PROXY="", https_proxy=""),
            patch.object(listen, "serve") as serve,
            redirect_stdout(io.StringIO()) as output,
        ):
            await listen.main()

        self.assertEqual(serve.call_args.args[1:3], ("127.0.0.1", 8766))
        self.assertCountEqual(
            serve.call_args.kwargs["origins"],
            ["http://127.0.0.1:8766", "http://localhost:8766"],
        )
        self.assertIn("http://127.0.0.1:8766/#", output.getvalue())
        self.assertFalse((home / ".codex/codex-listen-8766.sock").exists())


class VoiceTest(unittest.TestCase):
    def test_restart_keeps_thread_switches_only(self):
        """重启恢复各会话的长期选择，不保留单轮例外、标题或朗读内容。"""
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "voice.json"
        voice = listen._Voice(path)
        voice.set_enabled("a", True)
        voice.turns["a"] = {"now": False}
        voice.set_enabled("b", False)
        self.assertEqual(json.loads(path.read_text()), {"a": True, "b": False})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        restarted = listen._Voice(path)
        self.assertTrue(restarted.policy("a", "now"))
        self.assertFalse(restarted.policy("b", "next"))
        self.assertIsNone(restarted.policy("new", "first"))

    def test_turn_overrides_only_its_thread_and_turn(self):
        """单轮例外不能被首个页面消耗，也不能跨轮或跨会话生效。"""
        voice = listen._Voice()
        voice.set_enabled("a", True)
        voice.set_enabled("b", False)
        voice.turns = {"a": {"now": False}, "b": {"now": True}}
        for _ in range(2):
            self.assertFalse(voice.policy("a", "now"))
            self.assertTrue(voice.policy("b", "now"))
        self.assertTrue(voice.policy("a", "later"))
        self.assertFalse(voice.policy("b", "later"))
        self.assertIsNone(voice.policy("c", "now"))

    def test_mute_stops_playback_and_cancels_pending_once(self):
        """网页静音时停止该会话的播放，其他会话的单次朗读不受影响。"""
        voice = listen._Voice()
        voice.turns = {"a": {"now": True}, "b": {"now": True}}
        with patch.object(listen, "broadcast") as notify:
            voice.set_enabled("a", False)
            notify.assert_called_once_with(voice.pages, json.dumps({"stopThread": "a"}))
        self.assertFalse(voice.policy("a", "now"))
        self.assertTrue(voice.policy("b", "now"))


class SessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_choices_only_include_direct_main_threads(self):
        """临时会话即使允许直接输入，也不能加入需要读取历史的播放列表。"""
        threads = {
            "older": (1, None, True),
            "newer": (2, None, True),
            "child": (3, "newer", True),
            "other": (4, None, False),
            "temporary": (5, None, True),
        }

        async def read(client, method, *, threadId, includeTurns):
            self.assertEqual(method, "thread/read")
            self.assertFalse(includeTurns)
            updated, parent, direct = threads[threadId]
            return {
                "thread": {
                    "updatedAt": updated,
                    "parentThreadId": parent,
                    "canAcceptDirectInput": direct,
                    "ephemeral": threadId == "temporary",
                    "cwd": "/projects/demo",
                    "name": "会话标题" if threadId == "older" else None,
                    "preview": "测试\n标题",
                }
            }

        with patch.object(listen, "_read", read):
            choices = await listen._choices(AsyncMock(), set(threads))
        self.assertEqual(list(choices), ["newer", "older"])
        self.assertEqual(choices["newer"], "demo · 测试 标题  [newer]")
        self.assertEqual(choices["older"], "demo · 会话标题  [older]")

    async def test_unlisted_session_does_not_read_any_answers(self):
        """无效选择不能读取指定会话，也不自动切到列表中的其他会话。"""
        browser = AsyncMock()
        browser.close_code = None
        browser.recv.side_effect = ConnectionError
        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_loaded_ids", return_value={"main", "child"}),
            patch.object(listen, "_choices", return_value={"main": "主会话"}),
            patch.object(listen, "_latest") as latest,
            self.assertRaises(ConnectionError),
        ):
            await listen._stream(browser, "child", {}, listen._Voice(), "v1")
        latest.assert_not_awaited()
        self.assertIsNone(json.loads(browser.send.await_args.args[0])["thread"])

    async def test_refresh_keeps_key_until_session_disappears(self):
        """刷新时保留当前回答的凭据，会话消失后立即撤销。"""
        browser = AsyncMock()
        browser.close_code = None
        playable = {}
        snapshots = []

        async def refresh():
            snapshots.append(playable.copy())
            if len(snapshots) == 3:
                browser.close_code = 1000
            return "refresh"

        browser.recv.side_effect = refresh
        with (
            patch.object(listen, "_codex"),
            patch.object(
                listen, "_loaded_ids", side_effect=[{"main"}, {"main"}, set()]
            ),
            patch.object(
                listen,
                "_choices",
                side_effect=[{"main": "标题"}, {"main": "新标题"}, {}],
            ),
            patch.object(
                listen,
                "_latest",
                side_effect=[("completed", "a", "正文"), ("inProgress", "a", "正文")],
            ),
        ):
            await listen._stream(browser, "main", playable, listen._Voice(), "v1")
        versions = [
            data["version"]
            for call in browser.send.await_args_list
            if "choices" in (data := json.loads(call.args[0]))
        ]
        self.assertEqual(versions, ["v1"] * 3)
        self.assertEqual(
            list(snapshots[0].values()), [listen._Answer("main", "a", False)]
        )
        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[2], {})


def _turn(key: str, completed: int) -> dict:
    return {
        "id": key,
        "status": "completed",
        "completedAt": completed,
        "items": [{"type": "agentMessage", "phase": "final_answer", "text": key}],
    }


class AllSessionsTest(unittest.IsolatedAsyncioTestCase):
    async def test_merge_by_completion_time_and_ignore_old_answers(self):
        """初始快照和恢复会话不补播，跨会话按完成时间排序，连续回答不漏读。"""
        seen = {}
        choices = {"a": "甲", "b": "乙"}
        turns = {"a": [_turn("a0", 1)], "b": [_turn("b0", 2)]}

        async def read(client, method, *, threadId, limit, cursor):
            start = cursor or 0
            rows = turns[threadId]
            end = start + limit
            return {
                "data": rows[start:end],
                "nextCursor": end if len(rows) > end else None,
            }

        with patch.object(listen, "_read", read):
            client = AsyncMock()
            snapshot = await listen._collect(client, choices, seen, 10, True)
            self.assertEqual([row[2] for row in snapshot], ["b0"])
            turns["a"][:0] = [_turn("a2", 14), _turn("a1", 12)]
            turns["b"].insert(0, _turn("b1", 11))
            choices.update(c="丙", d="丁")
            turns["c"] = [_turn("c1", 13), _turn("c0", 3)]
            turns["d"] = [_turn("d0", 4)]
            updates = await listen._collect(client, choices, seen, 10, False)
            self.assertEqual([row[2] for row in updates], ["b1", "a1", "c1", "a2"])
            self.assertEqual(
                await listen._collect(client, choices, seen, 10, False), []
            )
            # 恢复的历史记录里已找不到上次的最新轮次。
            turns["a"] = [_turn("a0", 1)]
            self.assertEqual(
                await listen._collect(client, choices, seen, 15, False), []
            )

    async def test_queued_answer_speaks_only_original_text(self):
        """同一会话又有回答时，仍只合成排队的原回答正文。"""
        browser = AsyncMock()
        browser.recv.return_value = "Xiaoxiao pending"
        pages = [
            {"data": [_turn("新回答", 3), _turn("第二条", 2)], "nextCursor": "next"},
            {"data": [_turn("原回答", 1)], "nextCursor": None},
        ]

        async def audio():
            yield {"type": "audio", "data": b"mp3"}

        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_read", side_effect=pages),
            patch.object(listen.edge_tts, "Communicate") as tts,
        ):
            tts.return_value.stream.return_value = audio()
            await listen._speak(
                browser, {"pending": listen._Answer("main", "原回答", True)}
            )
            self.assertEqual(tts.call_args.args[0], "原回答")
            browser.send.assert_awaited_once_with(b"mp3")


class EdgeSpeechTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_selected_final_text_is_spoken(self):
        """当前轮未完成，重播只使用上一轮的最终正文，不把代码和链接送去合成。"""
        message = {
            "type": "agentMessage",
            "phase": "final_answer",
            "text": "**结果**\n```sql\nSELECT 1\n```\n[详情](https://example.org)",
        }
        turns = [
            {"id": "new", "status": "inProgress", "items": [message]},
            {"id": "old", "status": "completed", "items": [message]},
        ]
        browser = AsyncMock()
        browser.recv.return_value = "Xiaoxiao valid"
        playable = {
            "valid": listen._Answer("thread", "old", False),
            "stale": listen._Answer("thread", "expired", False),
        }

        async def audio():
            yield {"type": "audio", "data": b"mp3"}

        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_read", return_value={"data": turns}),
            patch.object(listen.edge_tts, "Communicate") as tts,
        ):
            tts.return_value.stream.return_value = audio()
            await listen._speak(browser, playable)
            self.assertEqual(tts.call_args.args[0], "结果 代码请在终端查看。 详情")
            self.assertEqual(tts.call_args.kwargs["voice"], "zh-CN-XiaoxiaoNeural")
            browser.send.assert_awaited_once_with(b"mp3")

            for key in ("old", "stale"):
                browser.recv.return_value = f"Xiaoxiao {key}"
                await listen._speak(browser, playable)
            self.assertEqual(browser.close.await_count, 2)
            tts.assert_called_once()


class ResponsesTest(unittest.IsolatedAsyncioTestCase):
    """用回环 HTTP 服务验证 CPA 请求，不读取开发机的实际凭据。"""

    async def asyncSetUp(self):
        # 回环测试不能继承开发机的代理，否则模拟凭据和文案会离开本机。
        self.enterContext(patch.dict(os.environ, HTTPS_PROXY="", https_proxy=""))

        async def respond(request):
            self.authorization = request.headers.get("Authorization")
            self.payload = await request.json()
            return web.json_response(self.result, status=self.status)

        app = web.Application()
        app.router.add_post("/v1/responses", respond)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.status = 200
        self.result = {}

        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(listen.Path, "home", return_value=home))
        config = home / ".codex"
        config.mkdir()
        (config / "config.toml").write_text(
            'model = "test-model"\nmodel_provider = "test"\n'
            f'[model_providers.test]\nbase_url = "{server.make_url("/v1/")}"\n'
        )
        (config / "auth.json").write_text('{"OPENAI_API_KEY":"test-key"}')

    async def test_startup_checks_only_tcp_and_hides_credentials(self):
        """自动启动不发 HTTP 请求，代理认证信息不进入日志。"""
        with (
            patch.dict(
                listen.CONFIG["server"],
                proxy="http://user:secret@localhost:7890/private?token=1",
            ),
            patch.object(
                listen.asyncio,
                "open_connection",
                return_value=(None, MagicMock(wait_closed=AsyncMock())),
            ) as connect,
            patch.object(listen, "ClientSession") as session,
            redirect_stderr(io.StringIO()) as log,
        ):
            await listen._startup_diagnostics()
        connect.assert_awaited_once_with("localhost", 7890)
        session.assert_not_called()
        output = log.getvalue()
        for part in (
            "http://localhost:7890",
            "TCP 已连接",
            "model=test-model",
            "effort=low",
            "timeout=120s",
        ):
            self.assertIn(part, output)
        for part in ("secret", "user", "private", "token="):
            self.assertNotIn(part, output)

    async def test_manual_check_uses_models_and_fixed_edge_audio(self):
        """只通过代理读取模型列表并合成固定短句，不向生成接口发送内容。"""
        requests = []

        async def proxy(request):
            requests.append(
                (request.method, request.raw_path, request.headers.get("Authorization"))
            )
            return web.json_response({"data": [{"id": "test-model"}]})

        async def audio():
            yield {"type": "audio", "data": b"mp3"}
            yield {"type": "audio", "data": b"more"}

        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", proxy)
        async with TestServer(app) as server:
            url = str(server.make_url("/"))
            with (
                patch.dict(listen.CONFIG["server"], proxy=url),
                patch.object(listen.edge_tts, "Communicate") as tts,
                patch.object(listen, "_rewrite") as rewrite,
                redirect_stderr(io.StringIO()) as log,
            ):
                tts.return_value.stream.side_effect = audio
                self.assertTrue(await listen._test_speech())
                rewrite.assert_not_called()
                tts.assert_called_once()
                self.assertEqual(tts.call_args.args[0], "语音测试")
                self.assertEqual(tts.call_args.kwargs["proxy"], url)
        self.assertEqual(len(requests), 1)
        method, target, auth = requests[0]
        self.assertEqual((method, auth), ("GET", "Bearer test-key"))
        self.assertRegex(target, r"^http://127[.]0[.]0[.]1:\d+/v1/models$")
        self.assertIn("HTTP 200", log.getvalue())
        self.assertIn("7 字节", log.getvalue())
        self.assertNotIn("test-key", log.getvalue())

    async def test_manual_check_rejects_missing_model_and_empty_audio(self):
        async def models(request):
            return web.json_response({"data": [{"id": "other-model"}]})

        app = web.Application()
        app.router.add_get("/v1/models", models)
        with (
            patch.object(listen, "_edge_audio", return_value=0),
            redirect_stderr(io.StringIO()) as log,
        ):
            async with TestServer(app) as server:
                with patch.dict(
                    listen.CONFIG["server"], proxy=str(server.make_url("/"))
                ):
                    self.assertFalse(await listen._test_speech())
            self.assertFalse(await listen._test_speech())
        self.assertIn("HTTP 404", log.getvalue())
        self.assertIn("未列出当前模型", log.getvalue())
        self.assertIn("未收到音频", log.getvalue())

    async def test_direct_startup_does_not_probe(self):
        with (
            patch.object(listen.asyncio, "open_connection") as connect,
            patch.object(listen, "ClientSession") as session,
            redirect_stderr(io.StringIO()) as log,
        ):
            await listen._startup_diagnostics()
        self.assertIn("直连", log.getvalue())
        self.assertIn("model=test-model", log.getvalue())
        connect.assert_not_awaited()
        session.assert_not_called()

    async def test_proxy_failure_does_not_retry_directly(self):
        with (
            patch.dict(listen.CONFIG["server"], proxy="http://localhost:7890"),
            patch.object(
                listen.asyncio, "open_connection", side_effect=ConnectionRefusedError
            ),
            patch.object(listen, "ClientSession") as session,
            redirect_stderr(io.StringIO()) as log,
        ):
            await listen._startup_diagnostics()
        self.assertIn("ConnectionRefusedError", log.getvalue())
        session.assert_not_called()

    async def test_standalone_request_reads_only_assistant_text(self):
        """只提交本条正文和口语化指令，跳过推理项，按顺序拼接输出文本。"""
        self.result = {
            "status": "completed",
            "output": [
                {"type": "reasoning"},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": "**已完成**。"},
                        {"type": "output_text", "text": "尚未部署。"},
                    ],
                },
            ],
        }
        self.assertEqual(await listen._rewrite("测试正文"), ("已完成。 尚未部署。", ""))
        self.assertEqual(self.authorization, "Bearer test-key")
        self.assertEqual(
            self.payload,
            {
                "model": "test-model",
                "instructions": listen.PROMPT,
                "input": "测试正文",
                "reasoning": {"effort": "low"},
                "store": False,
                "stream": False,
            },
        )

    async def test_http_rewrite_uses_edge_proxy(self):
        """即使 CPA 是 HTTP 地址，也应通过播放器指定的代理提交改写。"""
        received = []

        async def proxy(request):
            received.append((request.raw_path, (await request.json())["input"]))
            return web.json_response({"status": "completed", "output": []})

        app = web.Application()
        app.router.add_post("/v1/responses", proxy)
        self.result = {"status": "completed", "output": []}
        async with TestServer(app) as server:
            url = str(server.make_url("/"))
            with patch.dict(os.environ, HTTPS_PROXY=url):
                await listen._rewrite("环境变量")
            with patch.dict(listen.CONFIG["server"], proxy=url):
                await listen._rewrite("本机配置")
        self.assertEqual([text for _, text in received], ["环境变量", "本机配置"])
        for path, _ in received:
            self.assertRegex(path, r"^http://127[.]0[.]0[.]1:\d+/v1/responses$")

    async def test_configured_model_and_reasoning(self):
        self.result = {"status": "completed", "output": []}
        with patch.dict(
            listen.CONFIG["smart"], model="spoken", reasoning_effort="medium"
        ):
            await listen._rewrite("模拟正文")
        self.assertEqual(self.payload["model"], "spoken")
        self.assertEqual(self.payload["reasoning"], {"effort": "medium"})

    async def test_incomplete_or_http_error_uses_original_text(self):
        """响应截断或网关报错时，不把部分结果、错误正文或密钥当作口语稿。"""
        self.result = {
            "status": "incomplete",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "截断文本"}],
                }
            ],
        }

        browser = AsyncMock()
        browser.wait_closed.side_effect = asyncio.Event().wait
        for status, result, expected in [
            (200, self.result, "返回未完成"),
            (200, {"status": "completed", "output": []}, "没有可朗读的正文"),
            (503, {"error": "网关错误"}, "HTTP 503"),
            (429, {"error": "网关错误"}, "HTTP 429"),
        ]:
            self.status, self.result = status, result
            with self.subTest(expected=expected), redirect_stderr(io.StringIO()) as log:
                script, reason = await listen._prepare_script(browser, "私有文本")
                self.assertEqual(script, "")
                self.assertIn(expected, reason)
                line = log.getvalue()
                self.assertIn(reason, line)
                self.assertIn(f"HTTP {status}", line)
                self.assertIn("elapsed_ms=", line)
                self.assertIn("port=", line)
                self.assertEqual(len(line.splitlines()), 1)
                for private in [
                    "私有文本",
                    "网关错误",
                    "截断文本",
                    "test-key",
                    "127.0.0.1",
                ]:
                    self.assertNotIn(private, line)


class SmartSpeechTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_smart_play_rewrites_and_replay_reuses_script(self):
        """试音和普通播放不触发改写，同一回答的本机与在线重播共用口语稿。"""
        playable = {"key": listen._Answer("thread", "a", False)}
        browser = AsyncMock()
        browser.close_code = None
        browser.wait_closed.side_effect = asyncio.Event().wait

        async def audio():
            yield {"type": "audio", "data": b"mp3"}

        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_latest", return_value=("completed", "a", "原回答")),
            patch.object(listen, "_rewrite", return_value=("口语稿", "")) as rewrite,
            patch.object(listen.edge_tts, "Communicate") as tts,
        ):
            tts.return_value.stream.side_effect = audio
            for command in ("Xiaoxiao test", "Xiaoxiao key"):
                browser.recv.return_value = command
                await listen._speak(browser, playable)
            rewrite.assert_not_awaited()
            browser.recv.return_value = "local key smart"
            await listen._speak(browser, playable)
            transcript = {
                "threadId": "thread",
                "turnId": "a",
                "fallback": False,
                "text": "口语稿",
            }
            self.assertEqual(json.loads(browser.send.await_args.args[0]), transcript)
            self.assertEqual(tts.call_count, 2)
            browser.recv.return_value = "Xiaoxiao key smart"
            browser.send.reset_mock()
            await listen._speak(browser, playable)
            status, audio_chunk = browser.send.await_args_list
            self.assertEqual(json.loads(status.args[0]), transcript)
            self.assertEqual(audio_chunk.args[0], b"mp3")
            self.assertEqual(tts.call_args.args[0], transcript["text"])
            browser.recv.return_value = "Xiaoxiao key"
            await listen._speak(browser, playable)
            self.assertEqual(tts.call_args.args[0], "原回答")
            rewrite.assert_awaited_once_with("原回答")

    async def test_timeout_falls_back_without_caching_failure(self):
        """默认改写超时后，网页和日志显示相同的时限，本次改读原文。"""
        browser = AsyncMock()
        browser.close_code = None
        browser.wait_closed.side_effect = asyncio.Event().wait
        browser.recv.return_value = "local key smart"
        answer = listen._Answer("thread", "a", False)
        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_latest", return_value=("completed", "a", "原回答")),
            patch.object(listen, "_rewrite", side_effect=TimeoutError),
            redirect_stderr(io.StringIO()) as log,
        ):
            await listen._speak(browser, {"key": answer})
        self.assertEqual(
            json.loads(browser.send.await_args.args[0]),
            {
                "threadId": "thread",
                "turnId": "a",
                "fallback": True,
                "text": "原回答",
                "reason": "CPA 改写超时（120 秒）",
            },
        )
        self.assertIn("CPA 改写超时（120 秒）", log.getvalue())
        self.assertFalse(answer.script)

    async def test_failed_rewrite_can_skip_instead_of_sending_original(self):
        browser = AsyncMock()
        browser.close_code = None
        browser.recv.return_value = "Xiaoxiao key smart"
        with (
            patch.dict(listen.CONFIG["smart"], fallback=False),
            patch.object(listen, "_codex"),
            patch.object(listen, "_latest", return_value=("completed", "a", "原回答")),
            patch.object(listen, "_prepare_script", return_value=("", "HTTP 503")),
            patch.object(listen.edge_tts, "Communicate") as tts,
        ):
            await listen._speak(browser, {"key": listen._Answer("thread", "a", False)})
        browser.close.assert_awaited_once_with(1011, "Rewrite failed")
        tts.assert_not_called()

    async def test_disconnect_cancels_rewrite_before_edge(self):
        """改写期间跳过回答时终止任务，不再发送给语音服务。"""
        browser = AsyncMock()
        browser.recv.return_value = "Xiaoxiao key smart"
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def rewrite(text):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def disconnect():
            await started.wait()
            browser.close_code = 1000

        browser.wait_closed.side_effect = disconnect
        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_latest", return_value=("completed", "a", "原回答")),
            patch.object(listen, "_rewrite", rewrite),
            patch.object(listen.edge_tts, "Communicate") as tts,
        ):
            await listen._speak(browser, {"key": listen._Answer("thread", "a", False)})
        self.assertTrue(stopped.is_set())
        tts.assert_not_called()
        browser.send.assert_not_awaited()
