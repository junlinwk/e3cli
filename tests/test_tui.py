"""用假的 Moodle 在背景操作整個介面。"""

import unittest
from unittest import mock

from textual import events
from textual.widgets import Input, OptionList, Static, TextArea

from e3cli import config, tui
from e3cli.credential import get_active_profile, list_profiles
from tests.fake_moodle import Moodle, login


class TuiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.moodle = Moodle()
        self.addCleanup(self.moodle.close)
        self.dir = login(self.moodle)
        (self.dir / "作業.pdf").write_bytes(b"%PDF mine")
        self.opened = []
        for target, new in (("e3cli.tui.open_path", self.opened.append), ("e3cli.tui.webbrowser.open", self.opened.append),
                            ("e3cli.tui.DOWNLOADS", self.dir)):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

    async def settle(self, p):
        def busy():  # 檔案樹自己有常駐的背景工作，不算
            return any(w.is_running for w in p.app.workers if w.group == "e3")

        for _ in range(150):
            await p.pause(0.02)
            if not busy():
                await p.pause(0.02)
                if not busy():
                    return
        self.fail("背景工作沒有結束")

    async def press(self, p, *keys):
        for k in keys:
            await p.press(k)
            await self.settle(p)

    def text(self, app):
        return "\n".join(str(w.render()) for w in app.screen.query(Static) if w.display)

    def app(self, size=(110, 36)):
        return tui.E3App().run_test(size=size)

    async def test_overview_then_submit(self):
        async with self.app() as p:
            await self.settle(p)
            table = p.app.focused
            self.assertIsInstance(table, tui.Table)  # 一開啟游標就在清單上
            self.assertGreater(table.size.height, 1)
            self.assertEqual(str(table.get_row_at(0)[3]).rstrip(), "作業[b]一")
            await self.press(p, "enter", "s")
            compose = p.app.screen
            self.assertIsInstance(compose, tui.ComposeScreen)
            compose.query_one("#recent", OptionList).focus()
            await self.press(p, "enter")
            self.assertEqual([f.name for f in compose.files], ["作業.pdf"])
            compose.query_one(TextArea).text = "[b]說明"
            await self.press(p, "ctrl+s")
            self.assertIn("即將繳交", "\n".join(p.app.screen.plan.preview))
            await self.press(p, "enter")  # 預設停在「取消」
            self.assertIs(p.app.screen, compose)
            self.assertEqual((self.moodle.writes, self.moodle.uploaded), ([], []))
            await self.press(p, "ctrl+s", "y")
            self.assertIsInstance(p.app.screen, tui.AssignmentScreen)
            self.assertEqual([w[0] for w in self.moodle.writes], ["mod_assign_save_submission"])
            self.assertIn("已交", self.text(p.app))

    async def test_failed_send_offers_no_retry(self):
        self.moodle.warnings = [{"message": "不行"}]
        async with self.app() as p:
            await self.settle(p)
            await self.press(p, "s")
            p.app.screen.query_one(TextArea).text = "x"
            await self.press(p, "ctrl+s", "y")
            self.assertIsInstance(p.app.screen, tui.ConfirmScreen)
            self.assertIn("不行", self.text(p.app))
            n = len(self.moodle.writes)
            await self.press(p, "y", "y")
            self.assertEqual(len(self.moodle.writes), n)
            await self.press(p, "escape")
            self.assertEqual(p.app.screen.query_one(TextArea).text, "x")  # 寫好的內容還在

    async def test_materials(self):
        self.moodle.files.append({"type": "url", "filename": "Slido", "fileurl": "https://example.com/x", "timemodified": 1})
        async with self.app() as p:
            await self.settle(p)
            p.app.show(p.app.courses[0], tab=1)
            await self.settle(p)
            page = p.app.main.query_one(tui.MaterialPage)
            self.assertIsInstance(p.app.focused, tui.MaterialTree)
            await self.press(p, "space")  # 游標在章節上，整章勾選，不含外部連結
            self.assertEqual(len(page.marked), 3)
            await self.press(p, "d")
            self.assertEqual((page.marked, page.busy), (set(), False))
            self.assertEqual(len(list(page.job.root.rglob("*.pdf"))), 3)
            self.assertIn("3/3", self.text(p.app))
            n = len(self.moodle.log)
            await self.press(p, "down", "enter")  # 已下載的直接打開，不重抓
            self.assertEqual((self.opened[-1].name, len(self.moodle.log)), ("a.pdf", n))
            await self.press(p, "down", "down", "down", "enter")
            self.assertEqual(self.opened[-1], "https://example.com/x")

    async def test_sync_all_asks_first(self):
        async with self.app() as p:
            await self.settle(p)
            await self.press(p, "5", "D")
            self.assertIn("3 個新檔案", "\n".join(p.app.screen.plan.preview))
            self.assertEqual(self.moodle.log, [])
            await self.press(p, "y")
            self.assertEqual(len(list(config.DEFAULT_DOWNLOAD_DIR.rglob("*.pdf"))), 3)
            self.assertEqual(len(p.app.page().rows[0].todo), 0)

    async def test_every_page_fits_any_size(self):
        self.moodle.assignment["name"] = "很長的作業標題 " * 12
        for size in ((50, 36), (80, 24), (140, 40)):
            async with self.app(size) as p:
                await self.settle(p)
                for key in "2345671":
                    await self.press(p, key)
                    for table in p.app.main.query(tui.Table):
                        self.assertEqual(table.max_scroll_x, 0, (size, key))
                p.app.show(p.app.courses[0])
                await self.settle(p)
                await self.press(p, *["right_square_bracket"] * len(tui.CoursePage.PAGES))
                self.assertEqual(len(p.app.main.query("TabPane > *")), len(tui.CoursePage.PAGES))
                await self.press(p, "question_mark", "escape")
                self.assertIs(p.app.screen, p.app.main)

    async def test_overview_blocks_are_never_blank(self):
        for _ in range(8):  # 三塊資料回來的先後每次不同
            async with self.app() as p:
                await self.settle(p)
                for page in p.app.main.query(tui.ListPage):
                    self.assertTrue(page.shown, type(page).__name__)
                    self.assertGreater(page.query_one(tui.Table).size.height, 1, type(page).__name__)

    async def test_old_semester_course(self):
        async with self.app() as p:
            await self.settle(p)
            await self.press(p, "6", "down", "enter")
            self.assertEqual(p.app.page().course["id"], 2)

    async def test_expired_login(self):
        login(self.moodle, "expired")
        async with self.app() as p:
            await self.settle(p)
            screen = p.app.screen
            self.assertIsInstance(screen, tui.LoginScreen)
            for i, v in {"name": "nycu", "url": self.moodle.url, "user": "u", "password": "wrong"}.items():
                screen.query_one(f"#{i}", Input).value = v
            screen.query_one("#password").focus()
            await self.press(p, "enter")
            self.assertIn("帳密錯誤", self.text(p.app))
            screen.query_one("#password", Input).value = "right"
            await self.press(p, "enter")
            self.assertIs(p.app.screen, p.app.main)
            self.assertEqual(p.app.page().query(tui.Table).first().row_count, 1)
            self.assertEqual(get_active_profile(), "nycu")

    async def test_profiles(self):
        tui.core.login("one", self.moodle.url, "u", "right")
        tui.core.login("two", self.moodle.url, "u", "right")
        async with self.app() as p:
            await self.settle(p)
            await self.press(p, "7", "enter")  # 第一個是 one
            self.assertEqual(get_active_profile(), "one")
            self.assertIsInstance(p.app.page(), tui.OverviewPage)
            await self.press(p, "7", "x")
            self.assertIs(p.app.screen, p.app.main)  # 使用中的不能刪
            await self.press(p, "down", "x", "y")
            self.assertEqual([x["name"] for x in list_profiles()], ["one"])

    async def test_message(self):
        async with self.app() as p:
            await self.settle(p)
            p.app.show(p.app.courses[0], tab=5)
            await self.settle(p)
            await self.press(p, "enter")
            p.app.screen.query_one(TextArea).text = "嗨"
            await self.press(p, "ctrl+s")
            self.assertEqual(self.moodle.writes, [])
            await self.press(p, "y")
            self.assertEqual(self.moodle.writes[0][1]["messages[0][touserid]"], "9")

    async def test_cursor_lands_when_opened_in_background(self):
        async with self.app() as p:
            p.app.post_message(events.AppBlur())
            await self.settle(p)
            p.app.post_message(events.AppFocus())
            await self.settle(p)
            await p.pause(0.1)
            self.assertIsInstance(p.app.focused, tui.Table)
