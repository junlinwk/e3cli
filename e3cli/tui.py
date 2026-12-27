"""互動介面。資料和寫入計畫都來自 core；這裡只管畫面。

動線：左邊選頁面或課程 → 中間看清單 → Enter 看細節。← 或 Esc 一律是回上一層。
"""

from __future__ import annotations

import shlex
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from rich.cells import cell_len
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    DirectoryTree,
    Footer,
    Input,
    Label,
    OptionList,
    ProgressBar,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
    Tree,
)
from textual.widgets.option_list import Option

from e3cli import __version__, core
from e3cli.api.client import MoodleAPIError
from e3cli.credential import activate_profile, clear_credentials, get_active_profile, has_credentials, list_profiles
from e3cli.i18n import L

RED, ORANGE, YELLOW, GREEN, BLUE, DIM = "#ff6b6b", "#ffa94d", "#ffe066", "#69db7c", "#74c0fc", "#868e96"
THEME = Theme(name="e3cli", primary="#4dabf7", secondary="#63e6be", accent="#ffd43b", warning=ORANGE, error=RED,
              success=GREEN, foreground="#e9ecef", background="#11151c", surface="#181d26", panel="#222936", dark=True)
DOWNLOADS = Path.home() / "Downloads"
# 雙擊就會執行的檔案只在 Finder 裡指出來，不直接打開
OPENABLE = set("pdf ppt pptx doc docx xls xlsx odt odp ods txt md csv png jpg jpeg gif webp heic mp4 mov mp3 m4a wav".split())

COURSE, DUE, LEFT = L("課程", "Course"), L("截止", "Due"), L("剩", "in ")
TITLES = (L("標題", "Title"), L("作業", "Assignment"), L("測驗", "Quiz"), L("項目", "Item"), L("課名", "Course name"))


# ================================================================ 小工具
def T(text="", style=""):
    """一段有樣式的文字。不能直接用 Text(字, 樣式)：那是整段的底色，用 + 接起來會染到後面。"""
    return Text.assemble((str(text), style))


def due_text(due, done=False):
    """截止時間加剩餘時間；越近越紅。"""
    if not due:
        return T(L("無期限", "—"), DIM)
    if done:
        return T(due[5:], DIM)
    hours = (datetime.strptime(due, "%Y-%m-%d %H:%M") - datetime.now()).total_seconds() / 3600
    if hours < 0:
        return T(due[5:] + L(" 已過", " past"), DIM)
    if hours < 1:
        rest = L(f"剩{int(hours * 60)}分", f"in {int(hours * 60)}m")
    elif hours < 48:
        rest = L(f"剩{int(hours)}小時", f"in {int(hours)}h")
    else:
        rest = L(f"剩{int(hours // 24)}天", f"in {int(hours // 24)}d")
    return T(f"{due[5:]} {rest}", RED if hours < 24 else ORANGE if hours < 72 else YELLOW if hours < 168 else "")


def assignment_state(a):
    grade = " " + a["grade"].replace(".00", "").replace(" ", "") if a["grade"] else ""
    if a["submitted"]:
        return T(L("✓ 已交", "✓ Done") + grade, GREEN)
    if a["not_open_yet"]:
        return T(L(f"◷ {a['opens'][5:10]} 開放", f"◷ opens {a['opens'][5:10]}"), BLUE)
    if a["status"] == "draft":
        return T(L("✎ 草稿", "✎ Draft"), YELLOW)
    if a["closed"]:
        return T(L("✗ 沒交", "✗ Missed") + grade, DIM)
    if a["late"]:
        return T(L("↻ 可遲交", "↻ Late") + grade, ORANGE)
    return T(L("● 未交", "● To do"), f"bold {RED}")


def urgent(a):
    return core.is_pending(a) and not a["late"] and not a["not_open_yet"]


def open_path(path):
    path = Path(path)
    ok = path.is_dir() or path.suffix.lower().lstrip(".") in OPENABLE
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)] if ok else ["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path if ok else path.parent)], stderr=subprocess.DEVNULL)


def plain(text, **kw):
    """別人寫的文字一律當純文字，不解讀成樣式標記。"""
    return Static(text if isinstance(text, Text) else T(str(text)), **kw)


# ================================================================ 清單
class Table(DataTable):
    """整列選取的表格；← 回左邊選單或上一層，→ 等於 Enter。"""
    BINDINGS = [Binding("right", "select_cursor", show=False), Binding("left", "app.back", show=False),
                Binding("j", "cursor_down", show=False), Binding("k", "cursor_up", show=False)]

    def __init__(self, **kw):
        super().__init__(cursor_type="row", zebra_stripes=True, **kw)

    def hop(self, step):
        """總覽有好幾張表，走到邊界就接到相鄰那張。"""
        tables = [t for t in self.screen.query(Table) if t.display and t.row_count]
        i = tables.index(self) + step
        if 0 <= i < len(tables):
            tables[i].focus()
            tables[i].move_cursor(row=0 if step > 0 else tables[i].row_count - 1)

    def action_cursor_down(self):
        if self.cursor_row >= self.row_count - 1:
            self.hop(1)
        else:
            super().action_cursor_down()

    def action_cursor_up(self):
        if self.cursor_row <= 0:
            self.hop(-1)
        else:
            super().action_cursor_up()


class ListPage(Vertical, can_focus=True):
    """一頁清單的共同行為：背景載入、快取、篩選、重新整理、空畫面。子類別只寫資料和欄位。"""
    BINDINGS = [Binding("slash", "filter", L("搜尋", "Search")), Binding("r", "reload", L("重新整理", "Reload")), Binding("left", "app.back", show=False)]
    columns = ()
    empty = L("沒有資料", "Nothing here")
    key = ""

    def __init__(self, course=None, **kw):
        super().__init__(**kw)
        self.course, self.rows, self.shown = course, [], []
        self.skip = self.columns.index(COURSE) if course and COURSE in self.columns else None  # 課程頁裡不用再寫課名
        self.columns = tuple(c for i, c in enumerate(self.columns) if i != self.skip)

    def compose(self) -> ComposeResult:
        yield Input(placeholder=L("輸入文字篩選，Enter 回清單，Esc 清除", "Type to filter; Enter: back to list, Esc: clear"), classes="filter")
        yield Table()
        yield plain("", classes="empty")

    def on_mount(self):
        self.load()

    def on_resize(self):
        if self.rows and not self.loading:
            self.draw()

    def widths(self, rows):
        """欄寬剛好放進畫面。放不下時先縮課名、再縮標題，狀態和截止時間永遠完整；多的空間給標題。"""
        want = [max(cell_len(str(x)) for x in col) for col in zip(self.columns, *[[c.plain for c in r] for r in rows])]
        room = self.size.width - 1 - 2 * len(want)
        flex = [(self.columns.index(n), least) for n, least in ((COURSE, 8), *((name, 10) for name in TITLES)) if n in self.columns]
        for i, least in flex:
            want[i] = max(min(want[i], least), want[i] - max(0, sum(want) - room))
        while sum(want) > room and max(want) > 6:  # 還是放不下（極窄的視窗）就從最寬的開始縮
            want[want.index(max(want))] -= 1
        if flex:
            want[flex[-1][0]] += max(0, room - sum(want))
        return want

    def load(self, fresh=False):
        self.loading = True
        self.app.fetch(self.key, self.fetch, self.fill, owner=self, fresh=fresh)

    def fetch(self):
        raise NotImplementedError

    def pick(self, data):
        """從共用資料挑出這頁要的列。"""
        return [r for r in data if not self.course or r.get("course_id") == self.course["id"]]

    def cells(self, row):
        raise NotImplementedError

    def open(self, row):
        pass

    def fill(self, data):
        self.loading = False
        self.rows = self.pick(data)
        self.draw()
        self.app.landed()

    def failed(self, message):
        self.loading = False
        self.query_one(Table).display = False
        e = self.query_one(".empty", Static)
        e.display = True
        e.update(T(L(f"載入失敗：{message}\n\n按 r 再試一次", f"Failed to load: {message}\n\nPress r to retry"), RED))
        self.app.landed()

    def draw(self):
        table, word = self.query_one(Table), self.query_one(".filter", Input).value.strip().lower()
        at = table.cursor_row
        self.shown, lines = [], []
        for row in self.rows:
            cells = [c if isinstance(c, Text) else T("" if c is None else str(c))
                     for i, c in enumerate(self.cells(row)) if i != self.skip]
            if word and word not in " ".join(c.plain for c in cells).lower():
                continue
            self.shown.append(row)
            if self.size.width < 60 and DUE in self.columns:  # 太窄就只留「剩多久」，把位置讓給標題
                i = self.columns.index(DUE)
                cells[i] = cells[i][max(0, cells[i].plain.find(LEFT)):]
            lines.append(cells)
        table.clear(columns=True)
        if lines:
            widths = self.widths(lines)
            for name, w in zip(self.columns, widths):
                table.add_column(name, width=w)
            for cells in lines:
                for c, w in zip(cells, widths):
                    c.truncate(w, overflow="ellipsis")
                table.add_row(*cells)
        table.display = bool(self.shown)
        e = self.query_one(".empty", Static)
        e.display = not self.shown
        e.update(T(L("沒有符合的項目", "No matches") if word else self.empty, DIM))
        if self.shown:
            table.move_cursor(row=max(0, min(at, len(self.shown) - 1)))
            if self.has_focus:
                table.focus()
        elif table.has_focus:
            self.focus()

    @on(Input.Changed, ".filter")
    def _typed(self):
        if not self.loading:
            self.draw()

    @on(Input.Submitted, ".filter")
    def _entered(self):
        self.focus_list()

    @on(DataTable.RowSelected)
    def _selected(self, event):
        event.stop()
        if 0 <= event.cursor_row < len(self.shown):
            self.open(self.shown[event.cursor_row])

    def current(self):
        i = self.query_one(Table).cursor_row
        return self.shown[i] if 0 <= i < len(self.shown) else None

    def focus_list(self):
        table = self.query_one(Table)
        (table if table.display and self.shown else self).focus()

    def action_filter(self):
        box = self.query_one(".filter", Input)
        box.add_class("on")
        box.focus()

    def clear_filter(self):
        box = self.query_one(".filter", Input)
        if not box.has_class("on"):
            return False
        box.value = ""
        box.remove_class("on")
        self.focus_list()
        return True

    def action_reload(self):
        self.query_one(Table).display = True
        self.query_one(".empty").display = False
        self.load(fresh=True)


class AssignmentPage(ListPage):
    BINDINGS = [Binding("f", "toggle", L("未交／全部", "To do / All")), Binding("s", "submit", L("繳交", "Submit"))]
    columns = (L("狀態", "Status"), DUE, COURSE, TITLES[1])

    def __init__(self, course=None, **kw):
        super().__init__(course, **kw)
        self.only_pending = course is None

    @property
    def key(self):
        # 當期課程共用一份；舊學期的課要另外抓
        return f"assignments/{self.course['id']}" if self.course and not self.course["current"] else "assignments"

    def fetch(self):
        old = self.course and not self.course["current"]
        return self.app.e3.assignments(self.course["id"] if old else None)

    def pick(self, data):
        self.empty = (L("作業都交完了 🎉  按 f 看全部作業", "All done 🎉  Press f to see every assignment") if self.only_pending
                      else L("這裡還沒有作業", "No assignments yet"))
        return [a for a in super().pick(data) if not self.only_pending or core.is_pending(a)]

    def cells(self, a):
        return assignment_state(a), due_text(a["due"], a["submitted"]), a["course"], a["title"]

    def open(self, a):
        self.app.push_screen(AssignmentScreen(a))

    def action_toggle(self):
        self.only_pending = not self.only_pending
        self.load()

    def action_submit(self):
        if self.current():
            self.app.push_screen(AssignmentScreen(self.current(), then_submit=True))


class AnnouncementPage(ListPage):
    columns = (L("時間", "Time"), COURSE, TITLES[0], L("發布者", "By"))
    empty = L("沒有公告", "No announcements")

    @property
    def key(self):
        return f"announcements/{self.course['id']}" if self.course else "announcements"

    def fetch(self):
        return self.app.e3.announcements(self.course["id"] if self.course else None)

    def cells(self, d):
        return T((d["time"] or "")[5:], DIM), d["course"], d["title"], T(d["by"], DIM)

    def open(self, d):
        self.app.push_screen(ReadScreen(d["title"], f"{d['course']} · {d['by']} · {d['time']}", d["text"], d["files"]))


class QuizPage(ListPage):
    columns = (L("狀態", "Status"), DUE, COURSE, TITLES[2], L("作答", "Tries"))
    empty = L("沒有測驗", "No quizzes")

    @property
    def key(self):
        return f"quizzes/{self.course['id']}" if self.course else "quizzes"

    def fetch(self):
        return self.app.e3.quizzes(self.course["id"] if self.course else None)

    def cells(self, q):
        if q["attempts"]:
            state = T("✓ " + (f"{q['grade']:g}/{q['max']:g}" if q["grade"] is not None else L("已作答", "Done")), GREEN)
        elif q["not_open_yet"]:
            state = T(L("◷ 未開放", "◷ Not open"), BLUE)
        else:
            state = T(L("✗ 已結束", "✗ Closed"), DIM) if q["closed"] else T(L("● 未作答", "● To do"), f"bold {RED}")
        return state, due_text(q["due"], bool(q["attempts"])), q["course"], q["title"], f"{q['attempts']}/{q['attempt_limit'] or '∞'}"

    def open(self, q):
        sub = f"{q['course']} · {DUE} {q['due'] or '—'}" + (f" · {q['minutes']} min" if q["minutes"] else "")
        self.app.push_screen(ReadScreen(q["title"], sub, q["text"] or L("作答請按 w 到網頁。", "Press w to take it on the website."), [], q["url"]))


class GradePage(ListPage):
    columns = (L("成績", "Grade"), L("滿分", "Max"), "%", TITLES[3])
    empty = L("還沒有成績", "No grades yet")

    @property
    def key(self):
        return f"grades/{self.course['id']}"

    def fetch(self):
        return self.app.e3.grades(self.course["id"])

    def pick(self, data):
        return data

    def cells(self, g):
        return (T(g["grade"] or "—", f"bold {GREEN}" if g["has_grade"] else DIM), T(f"{g['max'] or 0:g}", DIM),
                T((g["percentage"] or "") if g["has_grade"] else "", DIM), T(g["name"], "bold" if g["type"] == "course" else ""))

    def open(self, g):
        if g["feedback"]:
            self.app.push_screen(ReadScreen(g["name"], L("老師評語", "Feedback"), g["feedback"], []))


class MemberPage(ListPage):
    BINDINGS = [Binding("m,enter", "message", L("傳訊息", "Message"), key_display="Enter")]
    columns = (L("身分", "Role"), L("姓名", "Name"), "Email")

    @property
    def key(self):
        return f"members/{self.course['id']}"

    def fetch(self):
        return self.app.e3.members(self.course["id"])

    def pick(self, data):
        return data

    def cells(self, u):
        names = {"teacher": L("老師", "Teacher"), "student": L("學生", "Student")}
        return T(names.get(u["role"], u["role"]), DIM if u["role"] == "student" else BLUE), u["name"], u["email"] or ""

    def open(self, u):
        e3 = self.app.e3
        self.app.push_screen(ComposeScreen(L("傳訊息", "Message"), u["name"], lambda c: e3.plan_message(u["id"], c.text, u["name"]),
                                           ask_files=False))

    def action_message(self):
        if self.current():
            self.open(self.current())


class CourseListPage(ListPage):
    """所有學期的課。"""
    columns = (L("學期", "Semester"), L("課號", "Code"), TITLES[4])
    key = "courses"

    def fetch(self):
        return self.app.e3.courses()

    def pick(self, data):
        return data

    def cells(self, c):
        return T(("★ " if c["current"] else "  ") + (c["semester_name"] or L("其他", "Other")), GREEN if c["current"] else ""), T(c["code"], DIM), c["name"]

    def open(self, c):
        self.app.show(c)


class ProfilePage(ListPage):
    BINDINGS = [Binding("n", "new", L("新增帳號", "Add profile")), Binding("e", "edit", L("重新登入", "Log in again")),
                Binding("x", "delete", L("刪除", "Delete"))]
    columns = ("", L("名稱", "Name"), L("帳號", "User"), L("學校", "School"))
    key = "profiles"

    def fetch(self):
        return list_profiles()

    def pick(self, data):
        return data

    def cells(self, p):
        return T("●" if p["active"] else " ", GREEN), T(p["name"], "bold" if p["active"] else ""), p["username"], T(
            p["moodle_url"].split("://")[-1], DIM)

    def open(self, p):
        if p["active"]:
            return self.app.say(L("已經在用這個帳號", "Already using this profile"))
        if activate_profile(p["name"]):
            self.app.restart()

    def action_new(self):
        self.app.push_screen(LoginScreen(new=True), lambda ok: ok and self.app.restart())

    def action_edit(self):
        p = self.current()
        if p:
            self.app.push_screen(LoginScreen(p), lambda ok: ok and self.app.restart())

    def action_delete(self):
        p = self.current()
        if not p:
            return
        if p["active"]:
            return self.app.warn(L("使用中的帳號不能刪，先切換到別的", "Switch to another profile before deleting this one"))

        def run():
            clear_credentials(p["name"])
            return {"ok": True}

        plan = core.Plan([L(f"即將從這台電腦刪除帳號「{p['name']}」（{p['username']}）", f"About to remove profile '{p['name']}' ({p['username']}) from this computer"),
                          L("只刪除本機存的登入資料，不影響學校的帳號和已下載的檔案。", "Only the saved login is removed; your school account and files stay.")], run)
        self.app.confirm(lambda: plan, lambda _: self.load(fresh=True), L("已刪除", "Deleted"), danger=True)


# ================================================================ 下載
class Downloads:
    """有進度條的下載，教材頁和同步頁共用。子類別要有 .progress 區塊和 one_done()。"""
    busy = False

    def progress_bar(self):
        with Horizontal(classes="progress"):
            yield ProgressBar(show_eta=False)
            yield plain("", classes="progress-text")

    def begin(self, jobs, after=None):
        """依序跑完這些 CourseDownload。"""
        self.busy, self.bytes, self.finished, self.failures = True, 0, 0, 0
        self.total, self.jobs = sum(len(j.todo) for j in jobs), jobs
        self.query_one(".progress").add_class("on")
        self.query_one(ProgressBar).update(total=sum(j.size for j in jobs) or 1, progress=0)

        def work():
            for job in jobs:
                for f, dest, result in job.run(on_bytes=self.got):
                    self.app.call_from_thread(self._one, f, dest, result)

        def end(_):
            self.stop_bar(L(f"下載完成，{self.total - self.failures} 個檔案", f"Downloaded {self.total - self.failures} files") if not self.failures
                          else L(f"{self.failures} 個失敗，再下載一次會補抓", f"{self.failures} failed; download again to retry"), bool(self.failures))
            if after and not self.failures:
                after()

        self.app.task(work, end, owner=self, fail=lambda m: self.stop_bar(
            L("已取消，抓好的都保留", "Cancelled; finished files are kept") if any(j.stop.is_set() for j in jobs) else m, True))

    def got(self, n):
        self.bytes += n  # 下載執行緒在加，畫面用計時器慢慢讀，不必每一塊都重畫

    def tick(self):
        if self.busy:
            self.query_one(ProgressBar).update(progress=self.bytes)
            self.query_one(".progress-text", Static).update(T(
                f"{self.finished}/{self.total}  {core.human(self.bytes)}  " + L("按 c 取消", "c: cancel")))

    def _one(self, f, dest, result):
        if not self.is_mounted:
            return
        self.finished += 1
        if isinstance(result, Exception):
            self.failures += 1
            self.app.warn(f"{f['name']}: {core.explain(result)}")
        self.one_done(f, dest, result)

    def stop_bar(self, message, bad):
        self.busy = False
        self.query_one(".progress").remove_class("on")
        (self.app.warn if bad else self.app.say)(message)
        self.settled()

    def action_cancel(self):
        if self.busy:
            for job in self.jobs:
                job.stop.set()


class MaterialPage(Downloads, Vertical):
    BINDINGS = [Binding("a", "mark_all", L("全選", "Mark new")), Binding("d", "download", L("下載", "Download")),
                Binding("c", "cancel", show=False), Binding("o", "folder", L("開資料夾", "Open folder")), Binding("r", "reload", show=False)]

    def __init__(self, course, **kw):
        super().__init__(**kw)
        self.course, self.files, self.marked, self.job, self.nodes = course, [], set(), None, {}

    def compose(self) -> ComposeResult:
        yield plain("", classes="hint")
        yield MaterialTree(L("教材", "Materials"))
        yield from self.progress_bar()

    def on_mount(self):
        tree = self.query_one(Tree)
        tree.show_root = False
        tree.guide_depth = 3
        self.set_interval(0.2, self.tick)
        self.load()

    def load(self, fresh=False):
        self.loading = True
        e3, c = self.app.e3, self.course

        def get():
            files = e3.materials(c["id"])
            return files, e3.download(c, files, force=True)

        self.app.fetch(f"materials/{c['id']}", get, self.fill, owner=self, fresh=fresh)

    def fill(self, data):
        self.loading = False
        self.files, self.job = data
        self.draw()
        self.app.landed()

    def failed(self, message):
        self.loading = False
        self.query_one(".hint", Static).update(T(L(f"載入失敗：{message}，按 r 再試一次", f"Failed to load: {message}. Press r to retry"), RED))

    def draw(self):
        tree = self.query_one(Tree)
        line = max(0, tree.cursor_line)
        tree.clear()
        self.nodes, sections = {}, {}
        for f in self.files:
            if f["section_no"] not in sections:
                sections[f["section_no"]] = tree.root.add(T(f["section"], "bold"), expand=True)
            self.nodes[self.id(f)] = sections[f["section_no"]].add_leaf(self.label(f), data=f)
        self.call_after_refresh(lambda: setattr(tree, "cursor_line", min(line, tree.last_line)))
        self.hint()

    @staticmethod
    def id(f):
        return core.CourseDownload.key(f)

    def label(self, f):
        if f["link"]:
            return T("↗ ", BLUE) + T(f["module"] or f["name"]) + T(L("  外部連結", "  external link"), DIM)
        if self.id(f) in self.marked:
            mark = T("◉ ", f"bold {YELLOW}")
        else:
            mark = T("✓ ", GREEN) if self.job.local_path(f) else T("○ ", DIM)
        return mark + T(f["name"]) + T(f"  {core.human(f['size'])}", DIM)

    def hint(self):
        real = [f for f in self.files if not f["link"]]
        done = sum(1 for f in real if self.job.local_path(f))
        size = core.human(sum(f["size"] for f in real))
        t = T(L(f"{done}/{len(real)} 已下載 · 共 {size} · 存到 ", f"{done}/{len(real)} downloaded · {size} · in ")) + T(
            str(self.job.root).replace(str(Path.home()), "~"), BLUE)
        if not self.files:
            t = T(L("這門課沒有教材檔案", "No files in this course"), DIM)
        if self.marked:
            t += T(L(f" · 已勾選 {len(self.marked)} 個", f" · {len(self.marked)} marked"), YELLOW)
        self.query_one(".hint", Static).update(t)

    def redraw(self, ids):
        for i in ids:
            node = self.nodes.get(i)
            if node:
                node.set_label(self.label(node.data))
        self.hint()

    def action_mark(self):
        node = self.query_one(Tree).cursor_node
        if node is None or not self.job:
            return
        ids = {self.id(n.data) for n in ([node] if node.data else node.children) if not n.data["link"]}
        self.marked = self.marked - ids if ids <= self.marked else self.marked | ids
        self.redraw(ids)

    def action_mark_all(self):
        if not self.job:
            return
        ids = {self.id(f) for f in self.files if not f["link"] and not self.job.local_path(f)}
        old, self.marked = self.marked, set() if ids and ids <= self.marked else ids
        self.redraw(old | ids)

    @on(Tree.NodeSelected)
    def _open(self, event):
        f = event.node.data
        if not f:
            return
        if f["link"]:
            if not f["url"].startswith(("http://", "https://")):
                return self.app.warn(L("不支援這種連結", "Unsupported link"))
            return webbrowser.open(f["url"])
        path = self.job.local_path(f)
        if path:
            open_path(path)
        else:
            self.start([f], lambda: self.job.local_path(f) and open_path(self.job.local_path(f)))

    def action_download(self):
        if self.job:
            self.start([f for f in self.files if self.id(f) in self.marked] or self.files)

    def start(self, files, after=None):
        if self.busy:
            return self.app.warn(L("還在下載，按 c 可以取消", "Still downloading; press c to cancel"))
        job = self.app.e3.download(self.course, files, force=True)
        if not job.todo:
            self.marked.clear()
            self.draw()
            return self.app.say(L("選到的檔案都已經下載好了", "Those files are already downloaded"))
        self.begin([job], after)

    def one_done(self, f, dest, result):
        if not isinstance(result, Exception):
            self.job.have[self.id(f)] = dest
            self.marked.discard(self.id(f))
        self.redraw([self.id(f)])

    def settled(self):
        self.app.cache.pop("sync", None)
        self.hint()

    def action_folder(self):
        if self.job:
            self.job.root.mkdir(parents=True, exist_ok=True)
            open_path(self.job.root)

    def action_reload(self):
        if not self.busy:
            self.load(fresh=True)

    def focus_list(self):
        self.query_one(Tree).focus()


class MaterialTree(Tree):
    # space 留給勾選；收合用 Enter 或點箭頭
    BINDINGS = [Binding("space", "app.mark_material", L("勾選", "Mark")), Binding("left", "app.back", show=False)]


class SyncPage(Downloads, ListPage):
    """每門課有多少新教材；先看大小再決定要不要抓，不會一次灌進幾 GB 的錄影。"""
    BINDINGS = [Binding("d", "download", L("下載這門", "Download course")), Binding("D", "download_all", L("全部下載", "Download all"), key_display="⇧D"),
                Binding("c", "cancel", show=False)]
    columns = (L("新檔案", "New"), L("大小", "Size"), L("已下載", "Have"), TITLES[4])
    key = "sync"
    empty = L("沒有課程", "No courses")

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield from self.progress_bar()

    def on_mount(self):
        self.set_interval(0.2, self.tick)
        super().on_mount()

    def fetch(self):
        e3 = self.app.e3
        return e3._each(e3.download, e3.courses(False))

    def pick(self, data):
        return sorted(data, key=lambda j: -len(j.todo))

    def cells(self, j):
        n = len(j.todo)
        return T(str(n) if n else "✓", f"bold {YELLOW}" if n else GREEN), T(core.human(j.size) if n else "", ""), T(str(len(j.have)), DIM), j.course["name"]

    def open(self, j):
        self.app.show(j.course, tab=1)

    def run_jobs(self, jobs):
        jobs = [j for j in jobs if j.todo]
        if self.busy:
            return self.app.warn(L("還在下載，按 c 可以取消", "Still downloading; press c to cancel"))
        if not jobs:
            return self.app.say(L("沒有新教材", "Nothing new"))
        self.begin(jobs)

    def action_download(self):
        if self.current():
            self.run_jobs([self.current()])

    def action_download_all(self):
        jobs = [j for j in self.rows if j.todo]
        if not jobs or self.busy:
            return self.run_jobs(jobs)
        n, size = sum(len(j.todo) for j in jobs), core.human(sum(j.size for j in jobs))
        plan = core.Plan([L(f"即將下載 {len(jobs)} 門課的 {n} 個新檔案，共 {size}", f"About to download {n} new files from {len(jobs)} courses, {size}"),
                          *[f"  {j.course['name']}: {len(j.todo)} ({core.human(j.size)})" for j in jobs]], lambda: {"ok": True})
        self.app.confirm(lambda: plan, lambda _: self.run_jobs(jobs), L("開始下載", "Downloading"))

    def one_done(self, f, dest, result):
        pass

    def settled(self):
        for j in self.jobs:
            self.app.cache.pop(f"materials/{j.course['id']}", None)
        self.load(fresh=True)

    def action_reload(self):
        if not self.busy:
            super().action_reload()


# ================================================================ 課程
class IntroPage(VerticalScroll):
    def __init__(self, course, **kw):
        super().__init__(**kw)
        self.course = course

    def compose(self) -> ComposeResult:
        c = self.course
        out = T(c["name"] + "\n", f"bold {BLUE}") + T(f"{c['code']}  {c['semester_name']}\n\n", DIM)
        if c["progress"] is not None:
            full = round(max(0, min(100, c["progress"])) / 100 * 30)
            out += T(L("完成度  ", "Progress  ")) + T("━" * full, GREEN) + T("━" * (30 - full), "#343a46") + T(f" {c['progress']:.0f}%\n\n")
        yield plain(out + T(c["summary"] or L("（老師沒有寫課程簡介）", "(No description)")))

    def focus_list(self):
        self.focus()


class CoursePage(Vertical):
    BINDINGS = [Binding("left_square_bracket", "turn(-1)", show=False),
                Binding("right_square_bracket", "turn(1)", L("換頁籤", "Next tab"), key_display="[ ]")]
    PAGES = ((L("作業", "Assignments"), AssignmentPage), (L("教材", "Materials"), MaterialPage), (L("公告", "News"), AnnouncementPage),
             (L("成績", "Grades"), GradePage), (L("測驗", "Quizzes"), QuizPage), (L("成員", "Members"), MemberPage), (L("簡介", "About"), IntroPage))

    def __init__(self, course, tab=0, **kw):
        super().__init__(**kw)
        self.course, self.first = course, tab

    def compose(self) -> ComposeResult:
        with TabbedContent(initial=f"tab{self.first}"):
            for i, (name, _) in enumerate(self.PAGES):
                yield TabPane(name, id=f"tab{i}")

    @on(TabbedContent.TabActivated)
    async def _show(self, event):
        # 第一次打開頁籤才去抓資料
        event.stop()
        pane = event.pane
        if not pane.children:
            await pane.mount(self.PAGES[int(pane.id[3:])][1](self.course))
        self.app.want_focus = True
        self.app.landed()

    def page(self):
        pane = self.query_one(TabbedContent).active_pane
        return pane.children[0] if pane and pane.children else None

    async def action_turn(self, step):
        tabs = self.query_one(TabbedContent)
        tabs.active = f"tab{(int(tabs.active[3:]) + step) % len(self.PAGES)}"

    def focus_list(self):
        page = self.page()
        if page:
            page.focus_list()

    def clear_filter(self):
        page = self.page()
        return isinstance(page, ListPage) and page.clear_filter()


# ================================================================ 總覽
class Upcoming(AssignmentPage):
    def pick(self, data):
        rows = [a for a in super().pick(data) if not self.only_pending or not a["late"]]
        self.empty = L("沒有即將到期的作業 🎉", "Nothing due 🎉")
        return rows


class OpenQuizzes(QuizPage):
    empty = L("沒有要作答的測驗", "No quizzes to take")

    def pick(self, data):
        return [q for q in super().pick(data) if not q["attempts"] and not q["closed"]]


class LatestAnnouncements(AnnouncementPage):
    def pick(self, data):
        return super().pick(data)[:8]


class OverviewPage(VerticalScroll):
    BINDINGS = [Binding("r", "reload", L("重新整理", "Reload"))]

    def compose(self) -> ComposeResult:
        yield plain(L("接下來要交的", "Due next"), classes="section")
        yield Upcoming(classes="block")
        yield plain(L("還沒作答的測驗", "Quizzes to take"), classes="section")
        yield OpenQuizzes(classes="block")
        yield plain(L("最新公告", "Latest announcements"), classes="section")
        yield LatestAnnouncements(classes="block")

    def on_mount(self):
        self.can_focus = False

    def action_reload(self):
        for p in self.query(ListPage):
            p.action_reload()

    def focus_list(self):
        self.query(ListPage).first().focus_list()

    def clear_filter(self):
        return any([p.clear_filter() for p in self.query(ListPage)])


# ================================================================ 細節畫面
class Detail(Screen):
    """細節畫面的共同外框：標題、捲動內容、底部按鍵提示。"""
    BINDINGS = [Binding("escape,left,q", "app.back", L("返回", "Back"), key_display="Esc"), Binding("r", "reload", L("重新整理", "Reload"))]

    def __init__(self, title, sub=""):
        super().__init__()
        self.title_text, self.sub_text = title, sub

    def compose(self) -> ComposeResult:
        with Vertical(classes="titlebar"):
            yield plain(self.title_text, classes="title")
            yield plain(self.sub_text, classes="subtitle")
        yield VerticalScroll(id="body")
        yield Footer()

    def body(self, *widgets):
        box = self.query_one("#body")
        box.loading = False

        async def swap():
            await box.remove_children()
            await box.mount(*widgets)
            target = next((w for w in box.query("FileList, Button") if w.focusable), box)
            target.focus(scroll_visible=False)

        self.call_later(swap)

    def load(self, key, fn, done, fresh=False):
        self.query_one("#body").loading = True
        self.app.fetch(key, fn, done, owner=self, fresh=fresh)

    def failed(self, message):
        self.body(plain(T(L(f"載入失敗：{message}\n\n按 r 再試一次", f"Failed to load: {message}\n\nPress r to retry"), RED)))

    def action_reload(self):
        pass


class FileList(OptionList):
    """附件清單：Enter 下載並打開。"""
    BINDINGS = [Binding("left", "app.back", show=False), Binding("right", "select", show=False)]

    def __init__(self, files, folder=None):
        self.files, self.folder = files, folder  # folder 是函式，因為要連線查課名
        super().__init__(*[Option(T("↓ ", BLUE) + T(f["name"]) + T(f"  {core.human(f['size'])}", DIM)) for f in files], classes="files")

    @on(OptionList.OptionSelected)
    def _get(self, event):
        event.stop()
        f, e3 = self.files[event.option_index], self.app.e3
        self.app.say(L(f"下載中：{f['name']}", f"Downloading: {f['name']}"))

        def done(path):
            self.app.say(L(f"已存到 {path}", f"Saved to {path}"))
            open_path(path)

        self.app.task(lambda: e3.fetch(f, self.folder() if self.folder else DOWNLOADS), done)


class ReadScreen(Detail):
    BINDINGS = [Binding("w", "web", L("開網頁", "Website"))]

    def __init__(self, title, sub, text, files, url=None):
        super().__init__(title, sub)
        self.text, self.files, self.url = text, files, url

    def on_mount(self):
        self.body(plain(self.text or L("（沒有內文）", "(No text)"), classes="text"),
                  *([plain(L("附件", "Attachments"), classes="section"), FileList(self.files)] if self.files else []))

    def check_action(self, action, parameters):
        return action not in ("web", "reload") or (action == "web" and self.url is not None)

    def action_web(self):
        webbrowser.open(self.url)


class AssignmentScreen(Detail):
    BINDINGS = [Binding("s", "submit", L("繳交", "Submit")), Binding("w", "web", L("開網頁", "Website"))]

    def __init__(self, a, then_submit=False):
        super().__init__(a["title"], a["course"])
        self.a, self.then_submit = a, then_submit

    def on_mount(self):
        self.get()

    def get(self, fresh=False):
        e3, aid = self.app.e3, self.a["id"]
        self.load(f"assignment/{aid}", lambda: e3.assignment(aid), self.fill, fresh)

    def action_reload(self):
        self.get(fresh=True)

    def can_submit(self):
        return not self.a["not_open_yet"] and not self.a["closed"] and self.a["can_edit"]

    def fill(self, a):
        self.a, e3 = a, self.app.e3
        top = assignment_state(a) + T(f"   {DUE} ") + due_text(a["due"], a["submitted"])
        if a["cutoff"] and a["cutoff"] != a["due"]:
            top += T(L(f"   最晚 {a['cutoff'][5:]}", f"   closes {a['cutoff'][5:]}"), DIM)
        if a["by_group"]:
            top += T(L("   全組共同繳交", "   Group work"), ORANGE)
        parts = [plain(top, classes="state")]
        if self.can_submit():
            parts.append(Button(L("重新繳交 (s)", "Submit again (s)") if a["submitted"] else L("繳交作業 (s)", "Submit (s)"), id="submit", variant="primary"))
        parts += [plain(L("說明", "Description"), classes="section"),
                  plain(a["text"] or L("（沒有文字說明，請看附件）", "(No description; see the attachments)"), classes="text")]
        if a["files"]:
            parts += [plain(L("附件", "Attachments"), classes="section"), FileList(a["files"], lambda: e3.attachment_dir(a))]
        sub = a["submission"]
        if sub["files"] or sub["text"]:
            head = T(L("我的繳交", "My submission"), "bold") + T(f"  {sub['time'] or ''}", DIM)
            parts.append(plain(head, classes="section"))
            if sub["text"]:
                parts.append(plain(sub["text"], classes="card"))
            if sub["files"]:
                parts.append(FileList(sub["files"]))
        if a["feedback"]:
            parts += [plain(L("老師評語", "Feedback"), classes="section"), plain(a["feedback"], classes="card")]
        self.body(*parts)
        if self.then_submit:
            self.then_submit = False
            self.action_submit()

    @on(Button.Pressed, "#submit")
    def action_submit(self):
        a, e3 = self.a, self.app.e3
        if a["not_open_yet"]:
            return self.app.warn(L(f"這份作業 {a['opens']} 才開放", f"Opens {a['opens']}"))
        if not self.can_submit():
            return self.app.warn(L("這份作業已經關閉或鎖定，不能再交", "This assignment is closed or locked"))
        # 遲交會寫在確認視窗裡，由使用者決定
        self.app.push_screen(ComposeScreen(
            L("繳交作業", "Submit"), f"{a['course']} · {a['title']}",
            lambda c: e3.plan_submit(a["id"], c.files, c.text, c.draft, late_ok=True), ask_draft=True), self.changed)

    def changed(self, result):
        if result:
            self.app.forget("assignments")
            self.get(fresh=True)

    def action_web(self):
        webbrowser.open(self.a.get("url") or self.app.e3.client.base_url)


# ================================================================ 撰寫、確認、登入
class Picker(DirectoryTree):
    def filter_paths(self, paths):
        return [p for p in paths if not p.name.startswith(".")]


class ComposeScreen(Screen):
    """繳交、發文、回覆、上傳共用：左邊挑檔案，右邊寫文字。確認過的結果會交回上一個畫面。"""
    BINDINGS = [Binding("escape", "leave", L("取消", "Cancel")), Binding("ctrl+s", "go", L("預覽並送出", "Preview & send")),
                Binding("ctrl+u", "up", L("上層資料夾", "Parent folder")), Binding("q", "leave", show=False)]

    def __init__(self, title, sub, plan, *, text="", ask_title=False, ask_text=True, ask_files=True, ask_draft=False):
        super().__init__()
        self.head, self.sub, self.plan = title, sub, plan
        self.start_text, self.ask_title, self.ask_text, self.ask_files, self.ask_draft = text, ask_title, ask_text, ask_files, ask_draft
        self.files, self.recent = [], self.recent_files() if ask_files else []

    def recent_files(self, n=6):
        """最近動過的檔案通常就是要交的那個。"""
        found = {}
        for d in {self.start_dir(), DOWNLOADS}:
            try:
                for p in d.iterdir():
                    # 幾百 MB 的影片、安裝檔不會是作業；真的要交可以從下面的資料夾選
                    if not p.name.startswith(".") and p.is_file() and 0 < p.stat().st_size < 300 << 20:
                        found[p] = p.stat().st_mtime
            except OSError:
                continue
        return sorted(found, key=found.get, reverse=True)[:n]

    def file_label(self, p):
        mark = "✓ " if p in self.files else "  "
        return T(mark, GREEN) + T(p.name) + T(f"  {core.human(p.stat().st_size)}", DIM)

    def compose(self) -> ComposeResult:
        with Vertical(classes="titlebar"):
            yield plain(self.head, classes="title")
            yield plain(self.sub, classes="subtitle")
        with Horizontal(id="compose"):
            if self.ask_files:
                with Vertical(id="pick"):
                    yield Input(placeholder=L("把檔案拖進來，或貼上路徑再按 Enter", "Drop a file here, or paste a path and press Enter"), id="path")
                    yield Label(L("最近的檔案", "Recent files"))
                    yield OptionList(*[Option(self.file_label(p)) for p in self.recent], id="recent")
                    yield Label(L("全部檔案", "All files"))
                    yield Picker(self.start_dir())
            with Vertical(id="write"):
                if self.ask_files:
                    yield Label(L("要送出的檔案（Enter 移除）", "Files to send (Enter removes)"))
                    yield OptionList(id="chosen")
                if self.ask_title:
                    yield Input(placeholder=L("標題", "Title"), id="title")
                if self.ask_text:
                    yield Label(L("文字", "Text") + (L("（可以不寫）", " (optional)") if self.ask_draft else ""))
                    yield TextArea(self.start_text, id="text")
                if self.ask_draft:
                    yield Checkbox(L("只存草稿，先不正式繳交", "Save as a draft only"), id="draft")
                with Horizontal(classes="buttons"):
                    yield Button(L("取消", "Cancel"), id="leave")
                    yield Button(L("預覽並送出", "Preview & send"), id="go", variant="primary")
        yield Footer()

    def start_dir(self):
        last = self.app.pick_dir
        for p in (last, DOWNLOADS, Path.home()):
            if p and Path(p).is_dir():
                return Path(p)
        return Path("/")

    def on_mount(self):
        self.draw_files()
        target = self.query("#title") or self.query("#recent" if self.recent else "Picker") or self.query("#text")
        if target:
            target.first().focus()

    @property
    def text(self):
        return self.query_one("#text", TextArea).text if self.ask_text else ""

    @property
    def title_text(self):
        return self.query_one("#title", Input).value if self.ask_title else ""

    @property
    def draft(self):
        return self.ask_draft and self.query_one("#draft", Checkbox).value

    def draw_files(self):
        if not self.ask_files:
            return
        box = self.query_one("#chosen", OptionList)
        box.clear_options()
        box.add_options([Option(T("✗ ", RED) + T(p.name) + T(f"  {core.human(p.stat().st_size)}", DIM)) for p in self.files]
                        or [Option(T(L("還沒選檔案", "No files chosen"), DIM), disabled=True)])
        for i, p in enumerate(self.recent):
            if p.exists():
                self.query_one("#recent", OptionList).replace_option_prompt_at_index(i, self.file_label(p))

    def add(self, path):
        if path in self.files:
            self.files.remove(path)
        else:
            self.files.append(path)
        self.draw_files()

    @on(DirectoryTree.FileSelected)
    def _picked(self, event):
        self.add(event.path)

    @on(OptionList.OptionSelected, "#recent")
    def _recent(self, event):
        self.add(self.recent[event.option_index])

    @on(OptionList.OptionSelected, "#chosen")
    def _removed(self, event):
        if event.option_index < len(self.files):
            self.files.pop(event.option_index)
            self.draw_files()

    @on(Input.Submitted, "#path")
    def _path(self, event):
        raw = event.value.strip()
        path = Path(raw).expanduser()
        paths = [path]
        if raw and not path.exists():
            try:  # 拖進終端機的檔案會帶跳脫字元或引號，而且可能一次好幾個
                paths = [Path(p).expanduser() for p in shlex.split(raw)]
            except ValueError:
                pass
        for p in paths if raw else []:
            if p.is_dir():
                self.query_one(Picker).path = p
            elif p.is_file():
                if p not in self.files:
                    self.add(p)
            else:
                self.app.warn(L(f"找不到：{p}", f"Not found: {p}"))
                return
        event.input.value = ""

    def action_up(self):
        if self.ask_files:
            tree = self.query_one(Picker)
            tree.path = Path(tree.path).resolve().parent

    @on(Button.Pressed, "#go")
    def action_go(self):
        if self.files:
            self.app.pick_dir = str(self.files[-1].parent)
        # 先在畫面這邊讀好內容，背景執行緒不碰元件
        c = Draft(list(self.files), self.text, self.title_text, self.draft)
        self.app.confirm(lambda: self.plan(c), self.dismiss, L("已存成草稿", "Draft saved") if c.draft else L("已送出", "Sent"))

    @on(Button.Pressed, "#leave")
    def action_leave(self):
        if (self.files or self.text.strip() != self.start_text.strip()) and not getattr(self, "warned", False):
            self.warned = True
            return self.app.warn(L("還沒送出。再按一次會放棄內容", "Not sent yet. Press again to discard"))
        self.dismiss(None)


class Draft:
    def __init__(self, files, text, title_text, draft):
        self.files, self.text, self.title_text, self.draft = files, text, title_text, draft


class ConfirmScreen(ModalScreen):
    """所有寫入的唯一出口：顯示 Plan.preview，按下確定才呼叫 Plan.run()。"""
    BINDINGS = [Binding("escape,n", "no", L("取消", "Cancel")), Binding("y", "yes", L("確定", "Confirm")),
                Binding("left", "app.focus_previous", show=False), Binding("right", "app.focus_next", show=False)]

    def __init__(self, plan, danger=False):
        super().__init__()
        self.plan, self.danger, self.sending = plan, danger, False

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="danger" if self.danger else ""):
            yield plain(L("確定要送出嗎？", "Send this?"), classes="title")
            with VerticalScroll(id="preview"):
                yield plain("\n".join(self.plan.preview))
            yield plain("", id="status")
            with Horizontal(classes="buttons"):
                yield Button(L("取消 (n)", "Cancel (n)"), id="no")
                yield Button(L("確定 (y)", "Confirm (y)"), id="yes", variant="error" if self.danger else "primary")

    def on_mount(self):
        self.query_one("#no").focus()

    @on(Button.Pressed, "#yes")
    def action_yes(self):
        if self.sending:
            return
        self.sending = True
        for b in self.query(Button):
            b.disabled = True
        self.query_one("#status", Static).update(T(L("送出中，請不要關閉…", "Sending, please wait…"), YELLOW))
        self.app.task(self.plan.run, self.dismiss, owner=self, fail=self.failed_send, login=False)

    def failed_send(self, message):
        # 不提供「再試一次」：第一次可能其實成功了，要先回去看狀態
        self.query_one("#status", Static).update(T(message, RED))
        no = self.query_one("#no", Button)
        no.label, no.disabled, self.sending = L("關閉", "Close"), False, False
        self.query_one("#yes").display = False
        no.focus()

    @on(Button.Pressed, "#no")
    def action_no(self):
        if not self.sending:
            self.dismiss(None)

    def check_action(self, action, parameters):
        return not (action == "yes" and self.is_mounted and not self.query_one("#yes").display)


class LoginScreen(ModalScreen):
    """登入、新增帳號、重新登入。密碼只送到使用者填的 Moodle 網址。"""
    BINDINGS = [Binding("escape", "leave", L("離開", "Leave"))]

    def __init__(self, profile=None, new=False):
        super().__init__()
        self.new, self.profile = new, profile

    def compose(self) -> ComposeResult:
        p, active = self.profile or {}, get_active_profile()
        cfg = core.load_config()
        name = p.get("name") or ("" if self.new else active)
        url = p.get("moodle_url") or cfg.moodle.url
        with VerticalScroll(id="dialog"):
            yield plain(L("新增帳號", "Add a profile") if self.new else L("登入", "Log in"), classes="title")
            if not self.new and not self.profile and has_credentials(active):
                yield plain(L("登入已失效。你存過這個帳號的密碼，可以直接重新登入。", "Your login expired. This profile's password is saved, so you can log in again."))
                with Horizontal(classes="buttons"):
                    yield Button(L("用存好的密碼重新登入", "Log in with saved password"), id="again", variant="primary")
            yield Label(L("這個帳號的名稱（自己取）", "Profile name (your choice)"))
            yield Input(name, id="name", placeholder="nycu")
            yield Label(L("Moodle 網址", "Moodle URL"))
            yield Input(url, id="url")
            yield Label(L("學號或帳號", "Student ID or username"))
            yield Input(p.get("username", ""), id="user")
            yield Label(L("密碼", "Password"))
            yield Input(password=True, id="password")
            yield Checkbox(L("記住密碼（加密存在這台電腦），過期時自動重新登入", "Remember the password (encrypted on this computer)"), True, id="remember")
            yield plain("", id="status")
            with Horizontal(classes="buttons"):
                yield Button(L("取消", "Cancel"), id="leave")
                yield Button(L("登入", "Log in"), id="go", variant="primary")

    def on_mount(self):
        empty = [w for w in self.query(Input) if not w.value]
        target = self.query("#again") or empty or self.query("#password")
        target[0].focus()

    def status(self, text, color):
        self.query_one("#status", Static).update(T(text, color))

    def attempt(self, fn):
        self.status(L("登入中…", "Logging in…"), YELLOW)
        self.app.task(fn, lambda _: self.dismiss(True), owner=self, fail=lambda m: self.status(m, RED), login=False)

    @on(Button.Pressed, "#again")
    def _again(self):
        self.attempt(core.login_again)

    @on(Input.Submitted)
    def _next(self, event):
        self.go() if event.input.id == "password" else self.focus_next()

    @on(Button.Pressed, "#go")
    def go(self):
        v = {i: self.query_one(f"#{i}", Input).value for i in ("name", "url", "user", "password")}
        remember = self.query_one("#remember", Checkbox).value
        if self.new and v["name"].strip() in {p["name"] for p in list_profiles()}:
            return self.status(L("已經有同名的帳號", "That name is taken"), RED)
        self.attempt(lambda: core.login(v["name"].strip(), v["url"].strip(), v["user"].strip(), v["password"], remember))

    @on(Button.Pressed, "#leave")
    def action_leave(self):
        self.dismiss(False)


# ================================================================ 主程式
class MainScreen(Screen):
    NAV = ((L("總覽", "Overview"), OverviewPage), (L("作業", "Assignments"), AssignmentPage), (L("公告", "Announcements"), AnnouncementPage),
           (L("測驗", "Quizzes"), QuizPage), (L("教材同步", "Sync files"), SyncPage), (L("所有課程", "All courses"), CourseListPage),
           (L("帳號", "Profiles"), ProfilePage))
    BINDINGS = [Binding(str(i + 1), f"app.go({i})", show=False) for i in range(len(NAV))] + [
        Binding("1-7", "app.noop", L("切換頁面", "Pages"), key_display="1-7"), Binding("escape", "app.back", show=False)]

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield plain(T(" e3cli ", "bold #11151c on #4dabf7"), id="brand")
            yield plain("", id="who")
        with Horizontal():
            yield Sidebar(id="side")
            yield Container(id="main")
        yield Footer()


class Sidebar(OptionList):
    BINDINGS = [Binding("right", "select", show=False), Binding("j", "cursor_down", show=False), Binding("k", "cursor_up", show=False)]


class E3App(App):
    TITLE = "e3cli"
    CSS_PATH = "tui.tcss"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("question_mark", "help", L("說明", "Help"), key_display="?"), Binding("q", "quit", L("離開", "Quit"))]
    HORIZONTAL_BREAKPOINTS = [(0, "-tiny"), (72, "-narrow"), (100, "-wide")]

    def __init__(self):
        super().__init__()
        self.e3, self.pick_dir = None, None
        self.reset()

    def reset(self):
        self.cache, self.courses, self.waiting = {}, [], []
        self.where, self.want_focus = None, False

    def on_mount(self):
        self.register_theme(THEME)
        self.theme = "e3cli"
        self.push_screen(MainScreen())
        self.call_after_refresh(self.start)

    # ---------------------------------------------- 背景工作
    def task(self, fn, done, owner=None, fail=None, login=True):
        """在背景執行 fn，結果回到畫面執行緒交給 done。登入失效會先請使用者登入再重試。"""
        e3 = self.e3

        def back(call, *a):
            if self.is_running and (owner is None or owner.is_mounted):
                call(*a)

        def work():
            try:
                result = fn()
            except core.EXPECTED as e:
                expired = isinstance(e, core.LoginRequired) or (isinstance(e, MoodleAPIError) and e.errorcode == "invalidtoken")
                if expired and login:
                    self.call_from_thread(self.need_login, e3)
                else:
                    message = L("登入已失效，請重新登入", "Your login expired; log in again") if expired else core.explain(e)
                    self.call_from_thread(back, fail or self.warn, message)
            else:
                self.call_from_thread(back, done, result)

        self.run_worker(work, thread=True, group="e3")

    def fetch(self, key, fn, done, owner, fresh=False):
        """查詢用：同一份資料只抓一次，正在抓的就一起等。"""
        if fresh:
            self.cache.pop(key, None)
        entry = self.cache.get(key)
        if entry and "value" in entry:
            return done(entry["value"])
        if entry:
            return entry["wait"].append((owner, done))
        entry = self.cache[key] = {"wait": [(owner, done)]}

        def share(value):
            entry["value"] = value
            for o, d in entry["wait"]:
                if o.is_mounted:
                    d(value)
            self.update_badge()

        def broke(message):
            if self.cache.get(key) is entry:
                del self.cache[key]
            for o, _ in entry["wait"]:
                if o.is_mounted:
                    o.failed(message)

        self.task(fn, share, fail=broke)

    def forget(self, key):
        self.cache.pop(key, None)
        for page in self.main.query(ListPage) if self.main else []:
            if page.key == key:
                page.load()

    def need_login(self, used):
        """登入後整個重新載入，而不是逐一重試：換帳號時舊的查詢已經沒有意義。"""
        if used is self.e3 and not any(isinstance(s, LoginScreen) for s in self.screen_stack):
            self.push_screen(LoginScreen(), lambda ok: self.restart() if ok else self.exit())

    def restart(self):
        while self.screen is not self.main:
            self.pop_screen()
        self.reset()
        self.e3 = None
        self.main.query_one("#main").remove_children()
        self.main.query_one(Sidebar).clear_options()
        self.start()

    def confirm(self, make_plan, done, message, danger=False):
        """先在背景準備好計畫（要查作業狀態），再跳出確認視窗。"""
        def finished(result):
            if result:
                self.say(message)
                done(result)

        self.task(make_plan, lambda plan: self.push_screen(ConfirmScreen(plan, danger), finished))

    # ---------------------------------------------- 訊息
    def say(self, message):
        self.notify(message, markup=False, timeout=4)

    def warn(self, message):
        self.notify(message, severity="warning", markup=False, timeout=6)

    # ---------------------------------------------- 導覽
    @property
    def main(self):
        return next((s for s in self.screen_stack if isinstance(s, MainScreen)), None)

    def start(self):
        def get():
            e3 = core.E3.open()
            return e3, e3.me(), e3.courses(False)

        self.task(get, self.ready, fail=self.offline)

    def offline(self, message):
        self.warn(message)
        self.main.query_one("#who", Static).update(T(L(f"{message}。按 r 再試一次", f"{message}. Press r to retry"), RED))

    def action_reload(self):
        if self.e3 is None:
            self.start()

    def ready(self, data):
        self.e3, me, self.courses = data
        term = self.courses[0]["semester_name"] if self.courses and self.courses[0]["current"] else ""
        self.main.query_one("#who", Static).update(T(me["name"], "bold") + T("  ·  ".join(
            ["", *filter(None, [term, L(f"{len(self.courses)} 門課", f"{len(self.courses)} courses"), get_active_profile()])]), DIM))
        side = self.main.query_one(Sidebar)
        side.clear_options()
        side.add_options([Option(self.nav_label(i), id=f"nav{i}") for i in range(len(MainScreen.NAV))])
        side.add_option(None)
        side.add_options([Option(T(c["name"] or "?"), id=f"course{c['id']}") for c in self.courses])
        side.highlighted = 0
        self.show(0)

    def nav_label(self, i):
        label = T(f"{i + 1} ", DIM) + T(MainScreen.NAV[i][0], "bold")
        if i == 1 and "value" in self.cache.get("assignments", {}):
            n = sum(1 for a in self.cache["assignments"]["value"] if urgent(a))
            label += T(f"  {n}", f"bold {RED}") if n else T()
        return label

    def update_badge(self):
        side = self.main.query_one(Sidebar) if self.main else None
        if side and side.option_count:
            side.replace_option_prompt("nav1", self.nav_label(1))

    def show(self, where, tab=0):
        """where 是導覽編號或課程 dict。"""
        if where == self.where and self.page():
            return self.focus_page()
        self.where = where
        page = CoursePage(where, tab) if isinstance(where, dict) else MainScreen.NAV[where][1]()
        if isinstance(where, dict):
            side = self.main.query_one(Sidebar)
            ids = [side.get_option_at_index(i).id for i in range(side.option_count)]
            side.highlighted = ids.index(f"course{where['id']}") if f"course{where['id']}" in ids else 5
        box = self.main.query_one("#main")

        async def swap():
            await box.remove_children()
            await box.mount(page)
            self.call_after_refresh(self.focus_page)

        self.want_focus = True
        self.main.remove_class("nav")
        self.main.call_later(swap)

    def page(self):
        kids = self.main.query_one("#main").children
        return kids[0] if kids else None

    def focus_page(self):
        self.main.remove_class("nav")
        self.want_focus = True
        self.landed()

    def landed(self):
        """資料到了就把游標放進清單。載入中的元件不能取得焦點，所以每次有資料進來都再試一次。"""
        def go():
            page = self.page() if self.main else None
            if not self.want_focus or page is None or self.screen is not self.main:
                return
            page.focus_list()
            f = self.main.focused
            self.want_focus = f is None or page not in f.ancestors_with_self

        self.call_after_refresh(go)

    @on(OptionList.OptionSelected, "#side")
    def _nav(self, event):
        oid = event.option_id or ""
        if oid.startswith("nav"):
            self.show(int(oid[3:]))
        elif oid.startswith("course"):
            self.show(next(c for c in self.courses if str(c["id"]) == oid[6:]))

    def action_go(self, i):
        if self.e3:
            self.main.query_one(Sidebar).highlighted = i
            self.show(i)

    def action_back(self):
        if self.screen is not self.main:
            return self.pop_screen()
        page = self.page()
        if page and hasattr(page, "clear_filter") and page.clear_filter():
            return
        self.want_focus = False
        self.main.add_class("nav")  # 極窄的視窗平常藏著左欄，這時才顯示
        self.main.query_one(Sidebar).focus()

    def action_mark_material(self):
        for page in self.main.query(MaterialPage):
            if page.has_focus_within:
                page.action_mark()

    def on_app_focus(self):
        # 視窗在背景時資料就到了的話，切回來再把游標放好
        if self.want_focus or (self.main and self.main.focused is None):
            self.want_focus = True
            self.landed()

    def action_noop(self):
        pass

    def action_help(self):
        self.push_screen(ReadScreen(L("操作說明", "Help"), f"e3cli {__version__}", HELP, []))

    async def action_quit(self):
        for page in self.main.query("MaterialPage, SyncPage") if self.main else []:
            page.action_cancel()  # 下載中也能馬上離開
        self.exit()


HELP = L("""移動
  ↑ ↓ 或 j k      上下移動
  Enter 或 →      打開
  ← 或 Esc        回上一層
  1 到 7          總覽、作業、公告、測驗、教材同步、所有課程、帳號
  [ 和 ]          切換課程裡的頁籤
  滑鼠            都可以點，也可以捲動

清單
  /               搜尋
  r               重新整理（資料會先記住，按 r 才重抓）
  f               作業頁切換「未交」和「全部」
  s               繳交作業（可以把檔案拖進視窗）

教材
  空白鍵          勾選檔案；在章節上按會勾選整章
  a               勾選所有還沒下載的
  d               下載勾選的；沒勾選就下載全部
  Enter           已下載的直接打開，沒下載的下載後打開
  c               取消下載
  o               打開存放的資料夾

教材同步
  d               下載這門課的新教材
  Shift+D         下載所有課的新教材（會先告訴你有多大）

帳號
  Enter           切換帳號（不同學校也可以）
  n、e、x         新增、重新登入、刪除

所有會送出的動作都會先給你看內容，按「確定」才會真的送出。
線上測驗請到網頁作答。""", """Moving around
  Up/Down or j k  Move
  Enter or Right  Open
  Left or Esc     Back
  1 to 7          Overview, Assignments, Announcements, Quizzes, Sync, Courses, Profiles
  [ and ]         Switch tabs inside a course
  Mouse           Everything can be clicked and scrolled

Lists
  /               Search
  r               Reload (data is remembered until you press r)
  f               Assignments: to do / all
  s               Submit (you can drop files into the window)

Materials
  Space           Mark a file, or a whole section
  a               Mark everything not downloaded yet
  d               Download the marked files, or all of them
  Enter           Open the file, downloading it first if needed
  c               Cancel the download
  o               Open the folder

Sync files
  d               Download this course's new files
  Shift+D         Download new files from all courses (shows the size first)

Profiles
  Enter           Switch profile (other schools too)
  n, e, x         Add, log in again, delete

Nothing is sent until you have seen a preview and pressed Confirm.
Take quizzes on the website.""")


def run():
    E3App().run()
