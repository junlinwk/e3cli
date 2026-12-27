"""Commands 共用工具：登入、輸出、確認、錯誤代碼。"""

from __future__ import annotations

import json
import sys

import typer
from rich.console import Console
from rich.markup import escape

from e3cli.core import E3, CoreError, LoginRequired, Plan
from e3cli.i18n import L, t
from e3cli.semester import fuzzy_match_course

# 結束代碼：agent 和腳本靠這個判斷下一步
EXIT_ERROR, EXIT_NEEDS_CONFIRM, EXIT_LOGIN = 1, 3, 4

console = Console()
_state = {"json": False}


class NeedsConfirm(Exception):
    """會改資料的指令沒有得到確認；args[0] 是預覽。"""


def _set_json(value: bool) -> bool:
    if value:
        _state["json"] = True
    return value


def json_option():
    return typer.Option(False, "--json", help=L("輸出 JSON（給程式或 AI agent）", "Output JSON (for scripts and AI agents)"),
                        callback=_set_json, is_eager=True)


def yes_option():
    return typer.Option(False, "--yes", "-y", help=L("不再詢問，直接送出", "Skip the confirmation prompt"))


def json_mode() -> bool:
    return _state["json"]


def emit(data) -> bool:
    """JSON 模式就印出資料並回傳 True，呼叫端不用再畫表格。"""
    if json_mode():
        print(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    return json_mode()


def commit(plan: Plan, yes: bool) -> dict:
    """先給人看會發生什麼事。沒有 --yes 又問不到人（agent、管線）就停下來，不送出。"""
    if not yes:
        if json_mode() or not sys.stdin.isatty():
            raise NeedsConfirm(plan.preview)
        for line in plan.preview:
            console.print(escape(line), highlight=False)
        if not typer.confirm(L("確定要送出嗎？", "Send it?"), default=False):
            console.print(f"[dim]{L('已取消，沒有送出。', 'Cancelled. Nothing was sent.')}[/dim]")
            raise typer.Exit(1)
    return plan.run()


def find_course(e3: E3, query: str) -> dict:
    """課程編號或名稱（模糊匹配）→ 課程；新學期優先。"""
    courses = e3.courses()
    hits = [c for c in courses if str(c["id"]) == query] or fuzzy_match_course(courses, query)
    if not hits:
        raise CoreError(t("dl.no_match", q=query))
    return hits[0]


def fail(e: Exception) -> int:
    """印出失敗原因，回傳結束代碼。"""
    from e3cli.api.client import MoodleAPIError
    from e3cli.core import explain

    if isinstance(e, NeedsConfirm):
        code, kind = EXIT_NEEDS_CONFIRM, "needs_confirmation"
        message = L("還沒送出。確認內容後加 --yes 再執行一次。", "Not sent. Check the preview, then run again with --yes.")
    elif isinstance(e, LoginRequired) or (isinstance(e, MoodleAPIError) and e.errorcode == "invalidtoken"):
        code, kind = EXIT_LOGIN, "login_required"
        message = L("還沒登入或登入已失效。請執行：e3cli login", "Not logged in, or the token expired. Run: e3cli login")
    else:
        code, kind, message = EXIT_ERROR, "failed", explain(e)
    preview = e.args[0] if isinstance(e, NeedsConfirm) else None
    if json_mode():
        print(json.dumps({"error": kind, "message": message, **({"preview": preview} if preview else {})},
                         ensure_ascii=False, indent=1))
    else:
        for line in preview or []:
            print(line, file=sys.stderr)
        print(message, file=sys.stderr)
    return code
