"""e3cli members — 列出課程成員。"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_option
from e3cli.core import E3
from e3cli.i18n import t


def members(
    course: str = typer.Option(..., "--course", "-c", help=t("members.opt_course")),
    json_: bool = json_option(),
):
    """List course members."""
    e3 = E3.open()
    target = find_course(e3, course)
    rows = e3.members(target["id"])
    if emit(rows):
        return
    names = {"teacher": t("members.teacher"), "student": t("members.student")}
    table = Table(title=f"{t('members.title')} — {escape(target['name'])}", show_lines=True)
    table.add_column("ID", style="dim", width=8)
    table.add_column(t("members.col_name"), style="bold")
    table.add_column(t("members.col_email"))
    table.add_column(t("members.col_role"), style="cyan")
    for u in rows:
        table.add_row(str(u["id"]), escape(u["name"]), escape(u["email"] or "—"), names.get(u["role"], u["role"]))
    console.print(table)
    console.print(f"[dim]{t('members.total', n=len(rows))}[/dim]")
