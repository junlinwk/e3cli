"""e3cli submit"""

from __future__ import annotations

from pathlib import Path

import typer

from e3cli.commands._common import commit, console, emit, json_option, yes_option
from e3cli.core import E3
from e3cli.i18n import L, t
from e3cli.storage.db import Database


def submit(
    assignment_id: int = typer.Argument(..., help="Assignment ID"),
    files: list[Path] = typer.Argument(None, help="File(s) to submit"),
    text: str = typer.Option("", "--text", "-t", help=t("submit.opt_text")),
    force: bool = typer.Option(False, "--force", "-f", help=t("submit.opt_force")),
    draft: bool = typer.Option(False, "--draft", help=L("只存草稿，不正式繳交", "Save as a draft only")),
    yes: bool = yes_option(),
    json_: bool = json_option(),
):
    """Upload and submit an assignment (asks first; --yes skips the question)."""
    e3 = E3.open()
    result = commit(e3.plan_submit(assignment_id, files or [], text, draft, late_ok=force), yes)
    db = Database(e3.cfg.storage.db_path)
    try:
        db.update_assignment_status(assignment_id, result["status"] or "unknown")
    finally:
        db.close()
    if not emit(result):
        console.print(f"[green]{t('submit.draft') if result['status'] == 'draft' else t('submit.ok')}[/green]")
