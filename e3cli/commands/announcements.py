"""e3cli announcements — 查看課程公告。"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_option
from e3cli.core import E3, CoreError
from e3cli.i18n import t


def announcements(
    course: str = typer.Option(None, "--course", "-c", help=t("announce.opt_course")),
    detail: int = typer.Option(None, "--detail", "-d", help="View announcement detail by discussion ID"),
    limit: int = typer.Option(20, "--limit", "-n", help="How many to list"),
    json_: bool = json_option(),
):
    """View announcements (one course with -c, otherwise all current courses)."""
    e3 = E3.open()
    rows = e3.announcements(find_course(e3, course)["id"] if course else None, max(limit, 20))
    if detail is not None:
        d = next((r for r in rows if r["id"] == detail), None)
        if not d:
            raise CoreError(f"Discussion ID {detail} not found")
        if emit(d):
            return
        console.print(Panel(f"[bold]{escape(d['title'])}[/bold]", subtitle=f"{escape(d['by'])}  |  {d['time']}", border_style="yellow"))
        console.print(Panel(escape(d["text"]) or "—", border_style="dim", padding=(0, 1)))
        for f in d["files"]:
            console.print(f"  📎 {escape(f['name'])}", highlight=False)
        return
    rows = rows[:limit]
    if emit(rows):
        return
    if not rows:
        console.print(f"[dim]{t('announce.empty')}[/dim]")
        return
    table = Table(title=t("announce.title"), show_lines=True)
    table.add_column("ID", style="dim", width=8)
    table.add_column(t("assign.col_course"), style="cyan")
    table.add_column(t("announce.col_title"), style="bold")
    table.add_column(t("announce.col_author"), style="dim")
    table.add_column(t("announce.col_date"))
    for d in rows:
        table.add_row(str(d["id"]), escape(d["course"]), escape(d["title"]), escape(d["by"]), d["time"] or "—")
    console.print(table)
    console.print("\n[dim]Use e3cli announcements --detail <ID> to view content[/dim]")
