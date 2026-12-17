"""网页对话接口的权限、轮次绑定与历史展示测试，不连接实际的工作会话。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import listen


class ChatTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_thread_before_first_message(self):
        """未落盘的会话允许首次输入，其他读取错误仍需上报。"""
        client = AsyncMock()
        message = (
            "thread main is not materialized yet; thread/turns/list is unavailable "
            "before first user message"
        )
        client.recv.side_effect = [
            json.dumps({"id": 1, "error": {"message": error}})
            for error in (message, "unavailable")
        ]
        result = await listen._read(client, "thread/turns/list", threadId="main")
        self.assertEqual(result, {"data": [], "nextCursor": None})
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            await listen._read(client, "thread/turns/list", threadId="main")

    async def test_live_answer_only_for_selected_turn_and_public_message(self):
        """接续公开回答的已有前缀，只追加同轮同一消息的增量，不创建播放凭据。"""
        browser = AsyncMock()

        def event(method, **params):
            data = {"turnId": "now", "threadId": "main", **params}
            return json.dumps({"method": method, "params": data})

        item = {"id": "msg", "type": "agentMessage", "phase": "final_answer"}
        delta = "item/agentMessage/delta"
        with (
            patch.object(listen, "_codex") as connect,
            patch.object(listen, "_read") as read,
        ):
            client = connect.return_value.__aenter__.return_value
            client.__aiter__.return_value = [
                event("item/started", item={"type": "reasoning"}),
                event("item/started", item={**item, "text": "已"}),
                event(delta, itemId="msg", turnId="past", delta="历史"),
                event(delta, itemId="msg", threadId="other", delta="别的会话"),
                event(delta, itemId="other", delta="别的消息"),
                event(delta, itemId="msg", delta="完成"),
                event("turn/completed", turn={"id": "now"}),
                event(delta, itemId="msg", delta="过期"),
            ]
            await listen._live_answer(browser, "main", "now")
            read.assert_awaited_once_with(
                client, "thread/resume", threadId="main", excludeTurns=True
            )
        self.assertEqual(
            [json.loads(call.args[0]) for call in browser.send.await_args_list],
            [
                {"live": "now", "text": "已", "phase": "final_answer"},
                {"live": "now", "delta": "完成"},
            ],
        )

    async def test_chat_key_is_required_for_all_views(self):
        """同一个对话书签可用全部功能，遗留的播放密钥不能访问任何连接。"""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = home / ".codex"
        config.mkdir()
        read_key, write_key = "r" * 32, "w" * 32
        (config / "codex-listen-8766.key").write_text(read_key)
        (config / "codex-listen-8766.chat.key").write_text(write_key)
        with (
            patch("sys.argv", ["listen.py", "--port", "8766", "all"]),
            patch.object(listen.Path, "home", return_value=home),
            patch.object(listen, "_speech_proxy", return_value=None),
            patch.object(listen, "serve") as serve,
            patch.object(listen, "_chat") as chat,
            patch.object(listen, "_stream") as stream,
            patch.object(listen, "_speak") as speak,
            patch.object(listen, "_book_speech") as book,
            redirect_stdout(io.StringIO()) as out,
        ):
            await listen.main()
            route = serve.call_args.kwargs["process_request"]
            conn = MagicMock()
            for path in ("/", "/chat"):
                route(conn, listen.Request(path, headers={}))
            root, bookmark = conn.respond.call_args_list
            self.assertEqual(root, bookmark)
            self.assertEqual(root.args[0], 200)
            self.assertIn('id="views"', root.args[1])
            self.assertIn('id="booksView"', root.args[1])
            self.assertNotIn("{{book_parser}}", root.args[1])
            self.assertNotIn(write_key, root.args[1])
            handler = serve.call_args.args[0]
            for url in ["/stream", "/speech", "/chat/ws", "/chat/stream", "/book"]:
                browser = AsyncMock()
                browser.request.path = url
                browser.recv.return_value = read_key
                await handler(browser)
                browser.close.assert_awaited_once_with(1008, "Invalid link")
            chat.assert_not_awaited()
            stream.assert_not_awaited()
            speak.assert_not_awaited()
            book.assert_not_awaited()
            browser.request.path = "/chat/ws"
            browser.recv.return_value = write_key
            await handler(browser)
            chat.assert_awaited_once()
            browser.request.path = "/speech"
            await handler(browser)
            speak.assert_awaited_once()
            browser.request.path = "/book"
            await handler(browser)
            book.assert_awaited_once_with(browser)
            browser.request.path = "/stream"
            browser.recv.side_effect = [write_key, "all"]
            await handler(browser)
            stream.assert_awaited_once()
            version = stream.await_args.args[-1]
            self.assertRegex(version, r"^[0-9a-f]{64}$")
            self.assertIn(f"const pageVersion = '{version}'", root.args[1])
            self.assertNotIn(write_key, out.getvalue())
            self.assertNotIn(read_key, out.getvalue())

    async def test_book_sends_one_original_paragraph_without_codex(self):
        """书籍只接受指定音色和限长原文，不能触发会话访问或智能改写。"""
        with (
            patch.object(listen, "_edge_audio") as audio,
            patch.object(listen, "_codex") as codex,
            patch.object(listen, "_rewrite") as rewrite,
        ):
            for invalid in [
                b"binary",
                "local test",
                "Xiaoxiao  ",
                "Yunxi " + "书" * 241,
            ]:
                browser = AsyncMock()
                browser.recv.return_value = invalid
                await listen._book_speech(browser)
                browser.close.assert_awaited_once_with(1008, "Invalid book paragraph")
            audio.assert_not_awaited()
            browser = AsyncMock()
            text = "原文保留 English 和标点。"
            browser.recv.return_value = "Xiaoxiao " + text
            await listen._book_speech(browser)
            audio.assert_awaited_once_with(browser, "Xiaoxiao", text)
            codex.assert_not_called()
            rewrite.assert_not_awaited()

    async def test_send_only_passes_text_and_binds_returned_turn(self):
        """网页不能覆盖任务工作目录、模型、审批或目标会话，朗读标记只属于本轮。"""
        voice = listen._Voice()
        client = AsyncMock()
        request = {
            "read": "skip",
            "after": "last",
            "text": "帮我分析",
            "threadId": "other",
            "cwd": "/",
            "approvalPolicy": "never",
            "model": "other",
        }
        with (
            patch.object(listen, "_loaded_ids", return_value={"main"}),
            patch.object(listen, "_choices", return_value={"main": "标题"}),
            patch.object(
                listen,
                "_read",
                side_effect=[
                    {"data": [{"id": "last", "status": "completed"}]},
                    {"turn": {"id": "new"}},
                ],
            ) as read,
        ):
            self.assertEqual(
                await listen._send_chat(client, "main", request, voice), ""
            )
            read.assert_awaited_with(
                client,
                "turn/start",
                threadId="main",
                input=[{"type": "text", "text": "帮我分析"}],
            )
        self.assertIs(voice.policy("main", "new"), False)
        self.assertIsNone(voice.policy("main", "later"))
        self.assertIsNone(voice.policy("other", "new"))

    async def test_busy_stale_and_closed_thread_cannot_start_turn(self):
        request = {"after": "old", "text": "继续", "read": "auto"}
        with (
            patch.object(
                listen, "_loaded_ids", side_effect=[{"main"}, {"main"}, set()]
            ),
            patch.object(listen, "_choices", return_value={"main": "标题"}),
            patch.object(
                listen,
                "_read",
                side_effect=[
                    {"data": [{"id": "old", "status": "inProgress"}]},
                    {"data": [{"id": "new", "status": "completed"}]},
                ],
            ) as read,
        ):
            for reason in ["正在执行", "已经更新", "已关闭"]:
                result = await listen._send_chat(
                    AsyncMock(), "main", request, listen._Voice()
                )
                self.assertIn(reason, result)
            self.assertEqual(
                [c.args[1] for c in read.await_args_list], ["thread/turns/list"] * 2
            )

    async def test_history_does_not_expose_tools_and_revokes_speech(self):
        """历史保留代码原文，重播使用清理后的文字，断开时撤销本连接的重播凭据。"""
        browser = AsyncMock()
        browser.close_code = None
        browser.recv.side_effect = ["main", json.dumps({"action": "turn/start"})]
        playable = {}
        items = [
            {"type": "userMessage", "content": [{"type": "text", "text": "示例"}]},
            {"type": "commandExecution", "text": "不应显示"},
            {"type": "agentMessage", "phase": "commentary", "text": "不应显示"},
            {
                "type": "agentMessage",
                "phase": "final_answer",
                "text": "示例\n```js\nconsole.log(1)\n```",
            },
        ]
        row = {"id": "first", "status": "completed", "items": items}
        with (
            patch.object(listen, "_codex"),
            patch.object(listen, "_loaded_ids", return_value={"main"}),
            patch.object(listen, "_choices", return_value={"main": "标题"}),
            patch.object(
                listen, "_read", return_value={"data": [row], "nextCursor": None}
            ),
        ):
            await listen._chat(browser, playable, listen._Voice())
        result = json.loads(browser.send.await_args.args[0])
        self.assertNotIn("不应显示", str(result))
        turn = result["turns"][0]
        self.assertEqual(turn["user"], "示例")
        self.assertIn("console.log", turn["answer"])
        self.assertNotIn("console.log", turn["plain"])
        self.assertTrue(turn["speech"])
        self.assertEqual(playable, {})
        browser.close.assert_awaited_once_with(1008, "Invalid action")
