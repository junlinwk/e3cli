"""e3cli grades — 查看課程成績。"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_option
from e3cli.core import E3
from e3cli.i18n import t


def grades(
    course: str = typer.Option(..., "--course", "-c", help=t("members.opt_course")),
    json_: bool = json_option(),
):
    """Show your grades in a course."""
    e3 = E3.open()
    target = find_course(e3, course)
    rows = e3.grades(target["id"])
    if emit(rows):
        return
    if not rows:
        console.print(f"[yellow]{t('tui.no_grades')}[/yellow]")
        return
    table = Table(title=f"{t('tui.grades')} — {escape(target['name'])}")
    table.add_column(t("tui.grade_item"), style="bold")
    table.add_column(t("tui.grade_value"), justify="right")
    table.add_column(t("tui.grade_pct"), justify="right")
    for g in rows:
        table.add_row(escape(g["name"]), f"{g['grade'] or '—'} / {g['max']}", g["percentage"] or "—")
    console.print(table)
