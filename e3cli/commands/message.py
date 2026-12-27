"""e3cli message — 發送站內訊息。"""

from __future__ import annotations

import sys

import typer

from e3cli.commands._common import commit, console, emit, json_mode, json_option, yes_option
from e3cli.core import E3
from e3cli.i18n import t


def message(
    to: int = typer.Argument(..., help=t("msg.opt_to")),
    text: str = typer.Argument(None, help=t("msg.opt_text")),
    yes: bool = yes_option(),
    json_: bool = json_option(),
):
    """Send a message to a Moodle user (asks first; --yes skips the question)."""
    if not text and sys.stdin.isatty() and not json_mode():
        console.print(f"[dim]{t('msg.content_prompt')}[/dim]")
        lines = []
        try:
            while line := input():
                lines.append(line)
        except EOFError:
            pass
        text = "\n".join(lines)
    result = commit(E3.open().plan_message(to, text or ""), yes)
    if not emit(result):
        console.print(f"[green]{t('msg.sent')}[/green]")
