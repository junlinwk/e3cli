"""假的 Moodle：只實作測試需要的 Web Service。"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from e3cli import config
from e3cli.semester import get_current_semester_code

DAY = 86400


class Moodle:
    """伺服器加上它的狀態。writes 記下每一次會改資料的呼叫。"""

    TOKEN = "good-token"

    def __init__(self):
        now, sem = int(time.time()), get_current_semester_code()
        self.writes: list[tuple[str, dict]] = []
        self.log: list[tuple[str, str]] = []
        self.warnings: list[dict] = []
        self.uploaded: list[str] = []
        self.submitted: list[str] = []
        self.status = "new"
        self.last: dict = {"canedit": True, "submissionsenabled": True, "locked": False}
        self.blobs = {"a.pdf": b"a" * 200_000, "b.pdf": b"b" * 10, "c.pdf": b"c" * 20}
        self.truncate: set[str] = set()
        self.courses = [
            {"id": 1, "shortname": f"{sem}.1", "fullname": f"{sem}.1.微積分 Calculus", "summary": "<p>簡介</p>", "progress": 50},
            {"id": 2, "shortname": "1001.2", "fullname": "1001.2.舊課程 Old", "summary": "", "progress": None},
        ]
        self.assignment = {
            "id": 10, "cmid": 110, "name": "作業[b]一", "duedate": now + DAY, "cutoffdate": 0, "allowsubmissionsfromdate": 0,
            "submissiondrafts": 0, "teamsubmission": 0, "requiresubmissionstatement": 0, "intro": "<p>寫<b>完</b></p>",
            "introattachments": [], "configs": [
                {"plugin": p, "subtype": "assignsubmission", "name": "enabled", "value": "1"} for p in ("file", "onlinetext")],
        }
        moodle = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, data, ctype="application/json", length=None):
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(length or len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_HEAD(self):
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                url = urlsplit(self.path)
                moodle.log.append((url.path, url.query))
                name = url.path.rsplit("/", 1)[-1]
                if name == "token.php":
                    return self.answer({"error": "missing"})
                data = moodle.blobs[name]
                if name in moodle.truncate:
                    return self.answer(data[: len(data) // 2], "application/pdf", len(data))
                self.answer(data, "application/pdf")

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                path = urlsplit(self.path).path
                if path.endswith("upload.php"):
                    name = re.search(rb'filename="([^"]+)"', body)
                    moodle.uploaded.append(name[1].decode())
                    return self.answer([{"itemid": 777, "filename": moodle.uploaded[-1]}])
                form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                if path.endswith("token.php"):
                    ok = form["password"] == "right"
                    return self.answer({"token": moodle.TOKEN} if ok else {"error": "帳密錯誤", "errorcode": "invalidlogin"})
                if form["wstoken"] != moodle.TOKEN:
                    return self.answer({"exception": "x", "errorcode": "invalidtoken", "message": "Invalid token"})
                self.answer(moodle.call(form.pop("wsfunction"), form))

        ThreadingHTTPServer.request_queue_size = 128  # 預設 5，同時連線一多就會被拒
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.files = [
            {"type": "file", "filename": n, "filesize": len(b), "timemodified": 100, "fileurl": f"{self.url}/f/{n}"}
            for n, b in self.blobs.items()]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def call(self, fn, form):
        a = self.assignment
        if fn == "core_webservice_get_site_info":
            return {"userid": 7, "fullname": "測試", "username": "u", "sitename": "S"}
        if fn == "core_enrol_get_users_courses":
            return self.courses
        if fn == "mod_assign_get_assignments":
            ids = {int(v) for k, v in form.items() if k.startswith("courseids")}
            return {"courses": [{"id": 1, "assignments": [a]}] if 1 in ids else []}
        if fn == "mod_assign_get_submission_status":
            plugins = [{"type": "file", "fileareas": [{"files": [{"filename": n, "filesize": 1, "fileurl": f"{self.url}/f/a.pdf"} for n in self.submitted]}]}]
            attempt = {"status": self.status, "plugins": plugins, "timemodified": 100}
            return {"lastattempt": {**self.last, "teamsubmission" if a["teamsubmission"] else "submission": attempt}}
        if fn == "core_course_get_contents":
            mods = [{"id": 20 + i, "name": f["filename"], "contents": [f]} for i, f in enumerate(self.files)]
            return [{"name": "第一章", "modules": mods}] if form["courseid"] == "1" else []
        if fn == "mod_forum_get_forums_by_courses":
            return [{"id": 5, "course": 1, "type": "news"}]
        if fn == "mod_forum_get_forum_discussions":
            return {"discussions": [{"id": 1, "discussion": 50, "name": "公告\x1b[31m", "userfullname": "老師", "timemodified": 100, "message": "<p>內文</p>"}]}
        if fn == "mod_quiz_get_quizzes_by_courses":
            return {"quizzes": [{"id": 30, "course": 1, "coursemodule": 130, "name": "小考", "grade": 10}]}
        if fn == "mod_quiz_get_user_attempts":
            return {"attempts": []}
        if fn == "mod_quiz_get_user_best_grade":
            return {"hasgrade": False}
        if fn == "gradereport_user_get_grade_items":
            return {"usergrades": [{"gradeitems": [{"itemname": "作業一", "itemmodule": "assign", "graderaw": 9, "gradeformatted": "9.00", "grademax": 10}]}]}
        if fn == "core_enrol_get_enrolled_users":
            return [{"id": 8, "fullname": "同學", "roles": [{"shortname": "student"}]}, {"id": 9, "fullname": "老師", "roles": [{"shortname": "teacher"}]}]
        self.writes.append((fn, form))
        if fn == "core_files_get_unused_draft_itemid":
            return {"itemid": 778}
        if fn == "mod_assign_save_submission" and not self.warnings:
            self.submitted, self.status = list(self.uploaded), "draft" if a["submissiondrafts"] else "submitted"
        if fn == "mod_assign_submit_for_grading":
            self.status = "submitted"
        return [{"msgid": 1}] if fn.startswith("core_message") else self.warnings

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def login(moodle: Moodle, token: str | None = None) -> Path:
    """建立乾淨的設定並登入假伺服器，回傳可以放檔案的暫存資料夾。"""
    assert "e3cli-test-" in str(config.CONFIG_DIR), "測試不能用真正的設定資料夾"
    shutil.rmtree(config.CONFIG_DIR, ignore_errors=True)
    shutil.rmtree(config.DEFAULT_DOWNLOAD_DIR, ignore_errors=True)
    config.ensure_dirs()
    config.CONFIG_FILE.write_text(f'[moodle]\nurl = "{moodle.url}"\n')
    config.save_token(token or moodle.TOKEN)
    return Path(tempfile.mkdtemp(prefix="e3cli-test-files-"))
