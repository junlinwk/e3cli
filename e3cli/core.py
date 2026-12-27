"""共用核心 — 查詢、寫入計畫、下載。

不印東西、不問問題；文字指令（commands/）和互動介面（tui.py）都建在這上面。
查詢一律回傳整理好的 dict / list，寫入一律回傳 Plan。
"""

from __future__ import annotations

import html
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import requests

from e3cli.api.assignments import (
    get_assignments,
    get_submission_status,
    save_submission,
    submit_for_grading,
)
from e3cli.api.client import MoodleAPIError, MoodleClient
from e3cli.api.courses import get_course_contents, get_enrolled_courses, get_grades
from e3cli.api.files import DownloadCancelled, download_file
from e3cli.api.forums import get_forum_discussions, get_forums
from e3cli.api.members import get_enrolled_users
from e3cli.api.messages import send_message
from e3cli.api.quizzes import get_quiz_attempts, get_quiz_best_grade, get_quizzes
from e3cli.api.site import get_site_info
from e3cli.auth import AuthError, get_token
from e3cli.config import Config, load_config, load_token
from e3cli.course_name import display_name, migrate_course_dir, parse_course_name
from e3cli.credential import (
    activate_profile,
    get_active_profile,
    load_credentials,
    load_profile_meta,
    save_credentials,
    save_profile_meta,
    save_token_for_profile,
)
from e3cli.http import validate_moodle_url
from e3cli.i18n import L
from e3cli.semester import filter_current_semester, format_semester, parse_semester_code
from e3cli.storage.db import Database


class CoreError(Exception):
    """可以直接給使用者看的失敗原因。"""


class LoginRequired(CoreError):
    """沒有 token，或 token 已失效。"""


# 這些都是「預期內」的失敗：顯示訊息就好，不是程式壞掉
EXPECTED = (CoreError, MoodleAPIError, requests.RequestException, OSError, DownloadCancelled)


def explain(e: BaseException) -> str:
    """把例外變成一句人話。requests 的訊息會帶網址（裡面可能有 token），不能直接顯示。"""
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return L(f"伺服器回應 {e.response.status_code}", f"Server answered {e.response.status_code}")
    if isinstance(e, requests.Timeout):
        return L("連線逾時", "Connection timed out")
    if isinstance(e, requests.RequestException):
        return L("連不上 Moodle", "Cannot reach Moodle")
    return str(e) or type(e).__name__


@dataclass
class Plan:
    """還沒執行的寫入動作。preview 給人看，run() 才真的送出；兩種介面都必須先確認。"""

    preview: list[str]
    run: Callable[[], dict]


# ─── 文字與時間 ──────────────────────────────────────────────────────────


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre"}

    def __init__(self):
        super().__init__()
        self.out: list[str] = []
        self.skip = 0
        self.href: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n" + ("• " if tag == "li" else ""))
        elif tag == "img":
            self.out.append(L("[圖片]", "[image]"))
        elif tag == "a":
            self.href = a.get("href")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag == "a" and self.href:
            if self.href.startswith("http") and self.href not in "".join(self.out[-3:]):
                self.out.append(f" ({self.href})")
            self.href = None

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def clean(text: str | None) -> str:
    """拿掉控制字元：標題和內文是別人寫的，不能讓它操縱使用者的終端機。"""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text or "")


def text_of(markup: str | None) -> str:
    p = _Text()
    p.feed(markup or "")
    p.close()
    t = clean("".join(p.out).replace("\xa0", " "))
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", t)).strip()


def to_html(text: str) -> str:
    """純文字 → HTML；內容一律跳脫，不會被當成標籤。"""
    return "".join(f"<p>{html.escape(line) or '<br>'}</p>" for line in text.strip().splitlines())


def when(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else None


def human(n: float) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.2f} GB"


def safe_name(name: str, limit: int = 180) -> str:
    """各種作業系統都能用的檔名；也擋掉 ../ 這種想寫到別處的名字。limit 以位元組計。"""
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name or "")
    name = re.sub(r"\s+", " ", name).strip().rstrip(".")
    if len(name.encode()) > limit:
        stem, dot, ext = name.rpartition(".")
        if not dot or len(ext.encode()) > 12:
            stem, dot, ext = name, "", ""
        keep = limit - len((dot + ext).encode())
        name = stem.encode()[:keep].decode(errors="ignore").rstrip(" .") + dot + ext
    return name if name.strip("._ ") else "unnamed"


def _indent(text: str, pad: str = "  ") -> list[str]:
    return [pad + line for line in text.splitlines()]


def _attachment(f: dict) -> dict:
    return {"name": clean(f.get("filename")), "size": f.get("filesize") or 0, "url": f.get("fileurl")}


# ─── 作業狀態 ────────────────────────────────────────────────────────────


def _attempt(status: dict, team: bool = False) -> dict:
    """目前這次繳交。分組作業的狀態在 teamsubmission，不在 submission。"""
    last = status.get("lastattempt") or {}
    if team and last.get("teamsubmission"):
        return last["teamsubmission"]
    return last.get("submission") or last.get("teamsubmission") or {}


def _submitted_files(attempt: dict) -> list[dict]:
    return [
        _attachment(f)
        for p in attempt.get("plugins") or [] if p.get("type") == "file"
        for area in p.get("fileareas") or []
        for f in area.get("files") or []
    ]


def _submitted_text(attempt: dict) -> str:
    return "\n".join(filter(None, (
        text_of(e.get("text"))
        for p in attempt.get("plugins") or [] if p.get("type") == "onlinetext"
        for e in p.get("editorfields") or []
    )))


def is_pending(a: dict) -> bool:
    return not a["submitted"] and not a["closed"]


def sort_key(a: dict) -> tuple:
    """還沒到期的照截止日在前，再來是過期但還能補交的，最後是其餘的（新的在前）。"""
    if is_pending(a) and not a["late"]:
        return 0, a["due_ts"] or float("inf")
    return (1 if is_pending(a) else 2), -(a["due_ts"] or 0)


# ─── 登入 ────────────────────────────────────────────────────────────────


def login(profile: str, url: str, username: str, password: str, remember: bool = True) -> None:
    """登入並切換到這個帳號。remember 會把帳密加密存在本機，之後可以自動重新登入。"""
    if not (profile and url and username and password):
        raise CoreError(L("每一欄都要填", "Fill in every field"))
    if profile != safe_name(profile) or profile.startswith("."):
        raise CoreError(L("帳號名稱不能有特殊字元", "The profile name has unsupported characters"))
    url = url.rstrip("/")
    ok, reason = validate_moodle_url(url)
    if not ok:
        raise CoreError(L(f"網址不對或連不上：{reason}", f"Bad or unreachable URL: {reason}"))
    service = load_config().moodle.service
    try:
        token = get_token(url, username, password, service)
    except AuthError as e:
        raise CoreError(str(e)) from None
    if remember:
        save_credentials(username, password, profile)
    save_token_for_profile(token, profile)
    save_profile_meta(profile, moodle_url=url, service=service)
    if remember:
        activate_profile(profile)


def login_again() -> bool:
    """用存好的帳密重新取得 token；沒有存帳密則回傳 False。"""
    profile = get_active_profile()
    creds = load_credentials(profile)
    if not creds:
        return False
    cfg = load_config()
    url = load_profile_meta(profile).get("moodle_url") or cfg.moodle.url
    try:
        save_token_for_profile(get_token(url, *creds, cfg.moodle.service), profile)
    except AuthError as e:
        raise CoreError(str(e)) from None
    return True


# ─── 主體 ────────────────────────────────────────────────────────────────


class E3:
    """一個已登入的 Moodle 帳號。"""

    def __init__(self, client: MoodleClient, cfg: Config):
        self.client, self.cfg = client, cfg
        self._info: dict | None = None
        self._courses: list[dict] | None = None

    @classmethod
    def open(cls) -> E3:
        cfg, token = load_config(), load_token()
        if not token:
            raise LoginRequired(L("還沒登入", "Not logged in"))
        return cls(MoodleClient(cfg.moodle.url, token), cfg)

    def _each(self, fn, items):
        with ThreadPoolExecutor(6) as pool:
            return list(pool.map(fn, items))

    # ── 帳號與課程 ──

    def info(self) -> dict:
        if self._info is None:
            self._info = get_site_info(self.client)
        return self._info

    @property
    def user_id(self) -> int:
        return self.info()["userid"]

    def me(self) -> dict:
        i = self.info()
        return {"id": i["userid"], "name": i.get("fullname"), "username": i.get("username"),
                "site": i.get("sitename"), "url": self.client.base_url}

    def courses(self, all_semesters: bool = True) -> list[dict]:
        if self._courses is None:
            raw = get_enrolled_courses(self.client, self.user_id)
            now = {c["id"] for c in filter_current_semester(raw)}
            self._courses = []
            for c in raw:
                full, short = c.get("fullname", ""), c.get("shortname", "")
                code = parse_semester_code(short)
                self._courses.append({
                    "id": c["id"], "code": parse_course_name(full, short)[0] or short, "shortname": short,
                    "fullname": full, "name": clean(display_name(full, short)), "semester": code,
                    "semester_name": format_semester(code) if code else "", "current": c["id"] in now,
                    "progress": c.get("progress"), "summary": text_of(c.get("summary")),
                })
            self._courses.sort(key=lambda c: c["semester"] or "", reverse=True)
        if all_semesters:
            return self._courses
        # 這學期一門都沒有（學期格式不合、寒暑假）就全部列出，跟以前一樣
        return [c for c in self._courses if c["current"]] or self._courses

    def course(self, cid: int) -> dict:
        found = next((c for c in self.courses() if c["id"] == cid), None)
        if not found:
            raise CoreError(L(f"你沒有修課程 {cid}", f"You are not enrolled in course {cid}"))
        return found

    def _scope(self, cid: int | None, all_semesters: bool = False) -> list[dict]:
        return [self.course(cid)] if cid else self.courses(all_semesters)

    # ── 作業 ──

    def _assignment(self, a: dict, status: dict, course: dict) -> dict:
        now = int(time.time())
        last = status.get("lastattempt") or {}
        attempt = _attempt(status, bool(a.get("teamsubmission")))
        due = last.get("extensionduedate") or a.get("duedate") or 0
        cutoff = a.get("cutoffdate") or 0
        opens = a.get("allowsubmissionsfromdate") or 0
        state = attempt.get("status") or ("new" if last else "unknown")
        feedback = status.get("feedback") or {}
        early = opens > now
        locked = bool(last.get("locked")) or last.get("submissionsenabled") is False
        past_cutoff = bool(cutoff) and now > max(cutoff, last.get("extensionduedate") or 0)
        closed = not early and (locked or past_cutoff or (bool(last) and not last.get("canedit") and state != "submitted"))
        return {
            "id": a["id"], "cmid": a.get("cmid"), "course_id": course["id"], "course": course["name"],
            "title": clean(a["name"]), "opens": when(opens), "due": when(due), "due_ts": due, "cutoff": when(cutoff),
            "status": state, "submitted": state == "submitted", "late": bool(due) and now > due,
            "not_open_yet": early, "closed": closed, "can_edit": bool(last.get("canedit")),
            "by_group": bool(a.get("teamsubmission")), "graded": bool(last.get("graded")),
            "grade": clean(html.unescape(re.sub(r"<[^>]+>", "", feedback.get("gradefordisplay") or ""))).strip() or None,
            "attachments": len(a.get("introattachments") or []),
        }

    def _status(self, aid: int) -> dict:
        try:
            return get_submission_status(self.client, aid)
        except MoodleAPIError as e:
            if e.errorcode == "invalidtoken":
                raise
            return {}  # 個別作業查不到狀態（隱藏、權限）不影響其他作業

    def assignments(self, cid: int | None = None, all_semesters: bool = False) -> list[dict]:
        scope = {c["id"]: c for c in self._scope(cid, all_semesters)}
        data = get_assignments(self.client, list(scope))
        raw = [(a, scope[c["id"]]) for c in data.get("courses", []) if c["id"] in scope for a in c["assignments"]]
        states = self._each(lambda x: self._status(x[0]["id"]), raw)
        return sorted((self._assignment(a, s, c) for (a, c), s in zip(raw, states)), key=sort_key)

    def _find(self, aid: int) -> tuple[dict, dict, dict]:
        """(作業原始資料, 狀態, 課程)。當期找不到才查全部學期。"""
        for scope in (self.courses(False), self.courses()):
            by_id = {c["id"]: c for c in scope}
            for c in get_assignments(self.client, list(by_id)).get("courses", []):
                for a in c["assignments"]:
                    if a["id"] == aid:
                        return a, get_submission_status(self.client, aid), by_id[c["id"]]
        raise CoreError(L(f"找不到作業 {aid}", f"Assignment {aid} not found"))

    def assignment(self, aid: int) -> dict:
        a, status, course = self._find(aid)
        attempt = _attempt(status, bool(a.get("teamsubmission")))
        comments = [
            text_of(e.get("text"))
            for p in (status.get("feedback") or {}).get("plugins") or []
            for e in p.get("editorfields") or []
        ]
        return {
            **self._assignment(a, status, course), "text": text_of(a.get("intro")),
            "files": [_attachment(f) for f in a.get("introattachments") or []],
            "submission": {
                "time": when(attempt.get("timemodified")), "files": _submitted_files(attempt),
                "text": _submitted_text(attempt),
            },
            "feedback": "\n".join(filter(None, comments)) or None,
            "url": f"{self.client.base_url}/mod/assign/view.php?id={a.get('cmid')}",
        }

    def plan_submit(self, aid: int, files: list[Path], text: str = "", draft: bool = False, late_ok: bool = False) -> Plan:
        a, status, course = self._find(aid)
        row, text = self._assignment(a, status, course), (text or "").strip()
        attempt = _attempt(status, row["by_group"])
        files = [Path(f).expanduser() for f in files]
        for f in files:
            if not f.is_file():
                raise CoreError(L(f"找不到檔案：{f}", f"File not found: {f}"))
        if not files and not text:
            raise CoreError(L("沒有東西可以交：請給檔案或文字", "Nothing to submit: give files or text"))
        enabled = {c["plugin"] for c in a.get("configs") or []
                   if c.get("subtype") == "assignsubmission" and c.get("name") == "enabled" and str(c.get("value")) == "1"}
        if text and enabled and "onlinetext" not in enabled:
            raise CoreError(L("這份作業不收文字，只收檔案", "This assignment does not accept text"))
        if files and enabled and "file" not in enabled:
            raise CoreError(L("這份作業不收檔案，只收文字", "This assignment does not accept files"))
        if row["not_open_yet"]:
            raise CoreError(L(f"還沒開放繳交，{row['opens']} 才開始", f"Not open yet; opens {row['opens']}"))
        if row["closed"] or (status.get("lastattempt") and not row["can_edit"]):
            raise CoreError(L("這份作業已經關閉或鎖定，不能再交", "This assignment is closed or locked"))
        if row["late"] and not late_ok:
            raise CoreError(L(f"已過截止時間（{row['due']}）。要遲交請加 --force", f"Past due ({row['due']}). Use --force to submit late"))

        needs_final = bool(a.get("submissiondrafts")) and not draft
        old = _submitted_files(attempt)
        preview = [
            (L("即將存成草稿：", "About to save a draft: ") if draft else L("即將繳交：", "About to submit: "))
            + f"{course['name']} / {row['title']} (ID {aid})",
            L("截止：", "Due: ") + (row["due"] or L("無", "none")) + (L("  [已過截止，算遲交]", "  [LATE]") if row["late"] else "")
            + (L("  [代表全組繳交]", "  [on behalf of your group]") if row["by_group"] else ""),
            *[L("  檔案：", "  File: ") + f"{f} ({human(f.stat().st_size)})" for f in files],
        ]
        if text:
            preview += [L("  文字：", "  Text:"), *_indent(text, "    ")]
        if old:
            preview.append(L("會取代目前已交的檔案：", "Replaces the files already submitted: ") + ", ".join(f["name"] for f in old))
        if draft and not a.get("submissiondrafts"):
            preview.append(L("注意：這份作業沒有草稿階段，存檔就等於繳交", "Note: this assignment has no draft stage; saving counts as submitting"))
        if needs_final:
            preview.append(L("送出後就不能再改", "You cannot change it after submitting"))
        if needs_final and a.get("requiresubmissionstatement"):
            preview.append(L("確定送出表示你同意學校的原創聲明（內容是你自己完成的）",
                             "Confirming means you accept the submission statement (this is your own work)"))

        def run() -> dict:
            itemid = 0
            for f in files:
                got = self.client.upload_file(f, itemid=itemid)
                if not isinstance(got, list) or not got or not got[0].get("itemid"):
                    raise CoreError(L(f"上傳 {f.name} 失敗", f"Upload of {f.name} failed"))
                itemid = got[0]["itemid"]
            if not itemid:
                itemid = self.client.call("core_files_get_unused_draft_itemid")["itemid"]
            _check(save_submission(self.client, aid, itemid, to_html(text) if text else ""))
            if needs_final:
                _check(submit_for_grading(self.client, aid, bool(a.get("requiresubmissionstatement"))))
            # 回頭讀一次，確認伺服器真的收到
            after = _attempt(get_submission_status(self.client, aid), row["by_group"])
            names = {f["name"] for f in _submitted_files(after)}
            missing = [f.name for f in files if f.name not in names]
            if len(names) < len({f.name for f in files}):
                raise CoreError(L("已送出，但伺服器上少了：", "Sent, but missing on the server: ") + ", ".join(missing))
            if not draft and after.get("status") != "submitted":
                raise CoreError(L(f"檔案已上傳，但狀態是「{after.get('status')}」，還不算繳交，請到網頁確認",
                                  f"Uploaded, but the status is '{after.get('status')}', not submitted. Check the website"))
            return {"ok": True, "assignment_id": aid, "status": after.get("status"), "files": sorted(names)}

        return Plan(preview, run)

    # ── 公告、成績、測驗、成員、訊息 ──

    def announcements(self, cid: int | None = None, limit: int = 20) -> list[dict]:
        scope = {c["id"]: c for c in self._scope(cid)}
        forums = [f for f in get_forums(self.client, list(scope)) if f.get("type") == "news"]
        pages = self._each(lambda f: get_forum_discussions(self.client, f["id"], perpage=limit).get("discussions", []), forums)
        rows = [{
            "id": d.get("discussion") or d["id"], "course_id": f["course"], "course": scope[f["course"]]["name"],
            "title": clean(d.get("name")), "by": clean(d.get("userfullname")), "time": when(d.get("timemodified")),
            "text": text_of(d.get("message")), "files": [_attachment(x) for x in d.get("attachments") or []],
        } for f, page in zip(forums, pages) for d in page]
        return sorted(rows, key=lambda r: r["time"] or "", reverse=True)

    def grades(self, cid: int) -> list[dict]:
        data = get_grades(self.client, cid, self.user_id).get("usergrades") or [{}]
        return [{
            "name": clean(g.get("itemname")) or {"course": L("課程總分", "Course total"), "category": L("小計", "Subtotal")}.get(
                g.get("itemtype"), g.get("itemtype")),
            "type": g.get("itemmodule") or g.get("itemtype"), "grade": clean(g.get("gradeformatted")) or None,
            "has_grade": g.get("graderaw") is not None, "max": g.get("grademax"),
            "percentage": clean(g.get("percentageformatted")) or None, "feedback": text_of(g.get("feedback")) or None,
        } for g in data[0].get("gradeitems") or []]

    def quizzes(self, cid: int | None = None) -> list[dict]:
        scope = {c["id"]: c for c in self._scope(cid)}
        raw = [q for q in get_quizzes(self.client, list(scope)).get("quizzes", []) if q["course"] in scope]
        now = int(time.time())

        def results(q):
            try:
                tries = [a for a in get_quiz_attempts(self.client, q["id"]).get("attempts", []) if a.get("state") == "finished"]
                best = get_quiz_best_grade(self.client, q["id"])
            except MoodleAPIError as e:
                if e.errorcode == "invalidtoken":
                    raise
                return 0, None
            return len(tries), best.get("grade") if best.get("hasgrade") else None

        rows = [{
            "id": q["id"], "course_id": q["course"], "course": scope[q["course"]]["name"], "title": clean(q["name"]),
            "opens": when(q.get("timeopen")), "due": when(q.get("timeclose")), "due_ts": q.get("timeclose") or 0,
            "minutes": (q.get("timelimit") or 0) // 60 or None, "attempts": n, "attempt_limit": q.get("attempts") or None,
            "not_open_yet": (q.get("timeopen") or 0) > now, "closed": 0 < (q.get("timeclose") or 0) < now,
            "grade": best, "max": q.get("grade"), "text": text_of(q.get("intro")),
            "url": f"{self.client.base_url}/mod/quiz/view.php?id={q.get('coursemodule')}",
        } for q, (n, best) in zip(raw, self._each(results, raw))]
        return sorted(rows, key=lambda r: r["due_ts"] or float("inf"), reverse=True)

    def members(self, cid: int) -> list[dict]:
        rows = []
        for u in get_enrolled_users(self.client, cid):
            roles = [r.get("shortname") for r in u.get("roles") or []]
            role = "teacher" if {"editingteacher", "teacher"} & set(roles) else roles[0] if roles else "student"
            rows.append({"id": u["id"], "name": clean(u.get("fullname")), "role": role, "email": u.get("email") or None})
        return sorted(rows, key=lambda r: (r["role"] != "teacher", r["role"] == "student"))

    def plan_message(self, user_id: int, text: str, name: str | None = None) -> Plan:
        text = (text or "").strip()
        if not text:
            raise CoreError(L("訊息是空的", "The message is empty"))

        def run() -> dict:
            got = send_message(self.client, user_id, text)
            if isinstance(got, list) and got and got[0].get("errormessage"):
                raise CoreError(got[0]["errormessage"])
            return {"ok": True, "to": user_id}

        return Plan([L("即將傳訊息給 ", "About to message ") + (f"{name} (ID {user_id})" if name else f"ID {user_id}"), *_indent(text)], run)

    # ── 教材 ──

    def materials(self, cid: int) -> list[dict]:
        """一門課的教材。link 是外部連結，不是檔案。"""
        out = []
        for no, section in enumerate(get_course_contents(self.client, cid)):
            for m in section.get("modules") or []:
                for f in m.get("contents") or []:
                    name, url = clean(f.get("filename")), f.get("fileurl")
                    if not name or not url:
                        continue
                    link = f.get("type") == "url" or not self.client.is_own_url(url)
                    out.append({
                        "course_id": cid, "module_id": m["id"], "module": clean(m.get("name")), "section_no": no,
                        "section": clean(section.get("name")) or "unnamed", "name": name, "raw_name": f["filename"],
                        "size": f.get("filesize") or 0, "modified": f.get("timemodified") or 0, "url": url, "link": link,
                    })
        return out

    def course_dir(self, course: dict) -> Path:
        base = self.cfg.storage.download_dir
        return base / migrate_course_dir(base, course["fullname"], course["shortname"] or str(course["id"]))

    def attachment_dir(self, a: dict) -> Path:
        return self.course_dir(self.course(a["course_id"])) / "_assignments" / safe_name(a["title"])

    def fetch(self, f: dict, folder: Path) -> Path:
        """下載單一附件；同名但內容可能不同的檔案不會被蓋掉。"""
        if not self.client.is_own_url(f["url"]):
            raise CoreError(L("這是外部連結，不是檔案", "This is an external link, not a file"))
        dest = _free(folder / safe_name(f["name"]), set())
        return download_file(self.client, f["url"], dest)

    def download(self, course: dict, files: list[dict] | None = None, force: bool = False) -> CourseDownload:
        return CourseDownload(self, course, self.materials(course["id"]) if files is None else files, force)


def _check(result) -> None:
    """Moodle 存檔失敗時不丟例外，而是回傳 warnings。"""
    warnings = result.get("warnings") if isinstance(result, dict) else result
    if warnings:
        w = warnings[0]
        raise CoreError(L("Moodle 沒有接受：", "Moodle refused: ") + str(w.get("message") or w.get("item") or w))


def _free(dest: Path, taken: set[str]) -> Path:
    n, cand = 1, dest
    while cand.exists() or str(cand).casefold() in taken:
        n += 1
        cand = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
    return cand


class CourseDownload:
    """一門課的下載工作。todo 是要抓的 [(檔案, 存檔路徑)]，run() 逐一回報結果。

    預設略過下載過的（就算使用者已經搬走或刪掉）；force 則是紀錄還在、檔案不見了也重抓。
    """

    def __init__(self, e3: E3, course: dict, files: list[dict], force: bool = False):
        self.e3, self.course, self.files = e3, course, [f for f in files if not f["link"]]
        self.root, self.stop = e3.course_dir(course), threading.Event()
        self.have: dict[tuple, Path] = {}  # 已經有最新版的
        self.todo: list[tuple[dict, Path]] = []
        db = self._db()
        try:
            taken: set[str] = set()
            for f in self.files:
                row = db.get_download(f["course_id"], f["module_id"], f["raw_name"])
                old = Path(row["local_path"]) if row else None
                if row and row["time_modified"] >= f["modified"] and (old.is_file() or not force):
                    self.have[self.key(f)] = old
                    continue
                dest = self.root / safe_name(f["section"]) / safe_name(f["name"])
                if old and _untouched(old, row) and str(old).casefold() not in taken:
                    dest = old  # 老師更新了，而且使用者沒動過舊檔：直接換新
                else:
                    dest = _free(dest, taken)
                taken.add(str(dest).casefold())
                self.todo.append((f, dest))
        finally:
            db.close()

    def _db(self) -> Database:
        return Database(self.e3.cfg.storage.db_path)

    @staticmethod
    def key(f: dict) -> tuple:
        return f["course_id"], f["module_id"], f["raw_name"]

    def local_path(self, f: dict) -> Path | None:
        p = self.have.get(self.key(f))
        return p if p and p.is_file() else None

    @property
    def size(self) -> int:
        return sum(f["size"] for f, _ in self.todo)

    def run(self, jobs: int = 3, on_bytes: Callable[[int], None] | None = None) -> Iterator[tuple[dict, Path, int | Exception]]:
        """產生 (檔案, 路徑, 大小或例外)。設定 self.stop 可以取消。"""
        db, pool, waiting = self._db(), ThreadPoolExecutor(jobs), {}
        try:
            db.upsert_course(self.course["id"], self.course["shortname"], self.course["fullname"])
            for f, dest in self.todo:
                waiting[pool.submit(download_file, self.e3.client, f["url"], dest, on_bytes, self.stop)] = (f, dest)
            for job in as_completed(waiting):
                f, dest = waiting[job]
                try:
                    job.result()
                except DownloadCancelled:
                    raise
                except EXPECTED as e:
                    yield f, dest, e
                    continue
                db.record_download(f["course_id"], f["module_id"], f["raw_name"], f["url"], f["size"], f["modified"],
                                   str(dest), int(time.time()))
                self.have[self.key(f)] = dest
                yield f, dest, dest.stat().st_size
        finally:
            if any(not j.done() for j in waiting):
                self.stop.set()
            pool.shutdown(cancel_futures=True)
            db.close()


def _untouched(path: Path, row) -> bool:
    """下載之後使用者有沒有改過（例如在 PDF 上寫筆記）。不確定就當作有改過。"""
    try:
        st = path.stat()
    except OSError:
        return False
    return st.st_size == (row["filesize"] or -1) and st.st_mtime <= row["downloaded_at"] + 2
