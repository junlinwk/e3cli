"""e3cli quizzes — 查看測驗（只查詢，不作答）。"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_option
from e3cli.core import E3
from e3cli.i18n import L, t


def quizzes(
    course: str = typer.Option(None, "--course", "-c", help=t("members.opt_course")),
    json_: bool = json_option(),
):
    """List quizzes, your attempts and best grade."""
    e3 = E3.open()
    rows = e3.quizzes(find_course(e3, course)["id"] if course else None)
    if emit(rows):
        return
    if not rows:
        console.print(f"[dim]{L('沒有測驗', 'No quizzes')}[/dim]")
        return
    table = Table(title=L("測驗", "Quizzes"), show_lines=True)
    table.add_column("ID", style="dim")
    table.add_column(t("assign.col_course"), style="cyan")
    table.add_column(L("測驗", "Quiz"), style="bold")
    table.add_column(t("assign.col_due"))
    table.add_column(L("作答次數", "Attempts"), justify="right")
    table.add_column(L("最高分", "Best"), justify="right")
    for q in rows:
        best = f"{q['grade']:g} / {q['max']:g}" if q["grade"] is not None else "—"
        table.add_row(str(q["id"]), escape(q["course"]), escape(q["title"]), q["due"] or "—",
                      f"{q['attempts']}/{q['attempt_limit'] or '∞'}", best)
    console.print(table)
