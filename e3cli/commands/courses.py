"""e3cli courses — 按學期分組列出修課清單。"""

from __future__ import annotations

from itertools import groupby

import typer
from rich.markup import escape
from rich.table import Table

from e3cli.commands._common import console, emit, json_option
from e3cli.core import E3
from e3cli.i18n import t


def courses(
    all_semesters: bool = typer.Option(False, "--all", "-a", help="Show all semesters"),
    semester: str = typer.Option(None, "--semester", help="Filter by semester code (e.g. 1142)"),
    json_: bool = json_option(),
):
    """List enrolled courses (grouped by semester)."""
    rows = E3.open().courses(all_semesters or bool(semester))
    if semester:
        rows = [c for c in rows if c["semester"] == semester]
    if emit(rows):
        return
    if not rows:
        console.print(f"[yellow]{t('courses.empty')}[/yellow]")
        return
    for _, group in groupby(rows, key=lambda c: c["semester"]):
        group = list(group)
        now = group[0]["current"]
        table = Table(title=(group[0]["semester_name"] or t("sem.other")) + (" ★" if now else ""),
                      title_style="bold green" if now else "bold")
        table.add_column(t("courses.col_id"), style="dim", width=8)
        table.add_column(t("courses.col_name"))
        for c in group:
            table.add_row(str(c["id"]), f"{escape(c['code'])}  [bold]{escape(c['name'])}[/bold]")
        console.print(table)
        console.print()
