"""e3cli sync — 下載新教材並更新作業清單，預設只同步當期課程。"""

from __future__ import annotations

import time

import typer
from rich.markup import escape

from e3cli.commands._common import console, emit, json_mode, json_option
from e3cli.commands.download import download_courses, pick_scope
from e3cli.core import E3
from e3cli.i18n import t
from e3cli.storage.db import Database


def sync(
    quiet: bool = typer.Option(False, "--quiet", "-q", help=t("sync.opt_quiet")),
    all_courses: bool = typer.Option(False, "--all", "-a", help="Sync all semesters"),
    course: str = typer.Option(None, "--course", "-c", help="Sync specific course (fuzzy match)"),
    select: bool = typer.Option(False, "--select", "-s", help="Interactive course selection"),
    json_: bool = json_option(),
):
    """Sync course materials and assignments (current semester by default)."""
    e3 = E3.open()
    scope = pick_scope(e3, course, select and not quiet, all_courses)
    quiet = quiet or json_mode()
    if not quiet:
        console.print(f"[bold]{t('sync.syncing', name=escape(e3.me()['name'] or ''))}[/bold]")
    result = download_courses(e3, scope, quiet)

    now, wanted, new = int(time.time()), {c["id"] for c in scope}, []
    db = Database(e3.cfg.storage.db_path)
    try:
        for a in e3.assignments(None if len(scope) > 1 else scope[0]["id"], all_courses or select) if scope else []:
            if a["course_id"] in wanted and db.upsert_assignment(a["id"], a["course_id"], a["course"], a["title"], a["due_ts"], now):
                new.append({"id": a["id"], "course": a["course"], "title": a["title"], "due": a["due"]})
                if not quiet:
                    console.print(f"  [yellow]{t('sync.new_assign', course=escape(a['course']), name=escape(a['title']))}[/yellow]")
    finally:
        db.close()
    if not emit({**result, "new_assignments": new}) and not quiet:
        console.print(f"\n[green]{t('sync.done', files=len(result['downloaded']), assigns=len(new))}[/green]")
        console.print(f"[dim]{t('dl.saved_to', path=escape(result['folder']))}[/dim]")
    if result["failed"]:
        raise typer.Exit(1)
