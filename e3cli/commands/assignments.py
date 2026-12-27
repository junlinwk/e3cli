"""e3cli assignments"""

from __future__ import annotations

import time
from pathlib import Path

import typer
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_option
from e3cli.core import E3, CoreError, human
from e3cli.formatting import format_duedate, format_submission_status
from e3cli.i18n import L, t
from e3cli.storage.db import Database


def _detail(e3: E3, aid: int, download: bool, output: Path | None) -> None:
    a = e3.assignment(aid)
    saved = []
    if download:
        folder = output.expanduser() if output else e3.attachment_dir(a)
        saved = [str(e3.fetch(f, folder)) for f in a["files"]]
    if emit({**a, **({"downloaded": saved} if download else {})}):
        return

    console.print(Panel(f"[bold]{escape(a['title'])}[/bold]  (ID: {a['id']})", border_style="yellow"))
    console.print(f"  {L('課程', 'Course')}: {escape(a['course'])}" + (L("  全組共同繳交", "  (group)") if a["by_group"] else ""))
    console.print(f"  {t('assign.col_due')}: {format_duedate(a['due_ts'])}")
    console.print(f"  {t('assign.col_status')}: {format_submission_status(a['status'])}"
                  + (f"  {escape(a['grade'])}" if a["grade"] else ""))
    console.print(f"\n[bold]{t('tui.assign_desc')}[/bold]")
    console.print(Panel(escape(a["text"]) or f"[dim]{t('tui.assign_no_desc')}[/dim]", border_style="dim"))
    for title, files in ((t("tui.assign_attachments"), a["files"]), (t("edit.current_files"), a["submission"]["files"])):
        if files:
            console.print(f"\n[bold]{title} ({len(files)})[/bold]")
            for f in files:
                console.print(f"  📎 {escape(f['name'])}  [dim]{human(f['size'])}[/dim]", highlight=False)
    if a["submission"]["text"]:
        console.print(f"\n[bold]{L('已交的文字', 'Submitted text')}[/bold]\n{escape(a['submission']['text'])}")
    if a["feedback"]:
        console.print(f"\n[bold]{L('老師評語', 'Feedback')}[/bold]\n{escape(a['feedback'])}")
    if download:
        console.print()
        if not saved:
            console.print(f"[yellow]{L('沒有附件可以下載', 'No attachments to download')}[/yellow]")
        for path in saved:
            console.print(f"  {t('tui.downloaded', f=escape(path))}", highlight=False)


def assignments(
    due_soon: int = typer.Option(None, "--due-soon", help=t("assign.opt_due_soon")),
    all_semesters: bool = typer.Option(False, "--all", "-a", help="Show all semesters"),
    course: str = typer.Option(None, "--course", "-c", help=L("只看一門課（編號或名稱）", "Only one course (ID or name)")),
    pending: bool = typer.Option(False, "--pending", "-p", help=L("只看還沒交而且還能交的", "Only unsubmitted ones that still accept work")),
    detail: int = typer.Option(None, "--detail", "-d", help="Show full description of an assignment by ID"),
    download: bool = typer.Option(False, "--download", help="With --detail: download the assignment's attachments"),
    output: Path = typer.Option(
        None, "--output", "-o",
        help="With --detail: folder for the attachments (default: <download_dir>/<course>/_assignments/<name>)",
    ),
    json_: bool = json_option(),
):
    """List assignments and deadlines with submission status."""
    if (download or output is not None) and detail is None:
        raise CoreError("--download / --output require --detail <ID>")
    e3 = E3.open()
    if detail is not None:
        return _detail(e3, detail, download or output is not None, output)

    rows = e3.assignments(find_course(e3, course)["id"] if course else None, all_semesters)
    now = int(time.time())
    db = Database(e3.cfg.storage.db_path)
    try:
        for a in rows:
            db.upsert_assignment(a["id"], a["course_id"], a["course"], a["title"], a["due_ts"], now)
            db.update_assignment_status(a["id"], a["status"])
    finally:
        db.close()
    if due_soon is not None:
        rows = [a for a in rows if now <= a["due_ts"] <= now + due_soon * 86400]
    if pending:
        rows = [a for a in rows if not a["submitted"] and not a["closed"]]
    if emit(rows):
        return
    if not rows:
        console.print(f"[green]{t('assign.empty')}[/green]")
        return

    table = Table(title=t("assign.title"), show_lines=True)
    table.add_column(t("courses.col_id"), style="dim")
    table.add_column(t("assign.col_course"), style="cyan")
    table.add_column(t("assign.col_name"), style="bold")
    table.add_column(t("assign.col_due"))
    table.add_column(t("assign.col_status"))
    table.add_column("📎", justify="center", width=3)
    for a in rows:
        table.add_row(str(a["id"]), escape(a["course"]), escape(a["title"]), format_duedate(a["due_ts"]),
                      format_submission_status(a["status"]), str(a["attachments"] or ""))
    console.print(table)
    console.print("\n[dim]Use e3cli assignments --detail <ID> to view full description[/dim]")
