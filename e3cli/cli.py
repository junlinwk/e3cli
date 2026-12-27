"""E3CLI 主入口 — 組裝所有子指令。"""

from __future__ import annotations

import os
import sys

import typer

from e3cli import __version__
from e3cli.commands._common import NeedsConfirm, fail
from e3cli.commands.announcements import announcements
from e3cli.commands.assignments import assignments
from e3cli.commands.courses import courses
from e3cli.commands.download import download
from e3cli.commands.grades import grades
from e3cli.commands.interactive import interactive
from e3cli.commands.login import login
from e3cli.commands.logout import logout
from e3cli.commands.members import members
from e3cli.commands.message import message
from e3cli.commands.profile import app as profile_app
from e3cli.commands.quizzes import quizzes
from e3cli.commands.schedule import app as schedule_app
from e3cli.commands.setup import setup
from e3cli.commands.setup import is_first_run, run_setup_wizard
from e3cli.commands.skill import app as skill_app
from e3cli.commands.submit import submit
from e3cli.commands.sync import sync
from e3cli.core import EXPECTED
from e3cli.i18n import L, t

# 用 command 而不是 add_typer 註冊：後者是「群組」，選項寫在參數後面（submit 1 a.pdf --force）會被當成參數
app = typer.Typer(
    name="e3cli",
    help=t("cli.help"),
    no_args_is_help=True,
)

app.command("i", help=t("cli.interactive"))(interactive)
app.command("login", help=t("cli.login"))(login)
app.command("logout", help=t("cli.logout"))(logout)
app.command("courses", help=t("cli.courses"))(courses)
app.command("assignments", help=t("cli.assignments"))(assignments)
app.command("grades", help=L("查看成績", "Show grades"))(grades)
app.command("quizzes", help=L("查看測驗與作答結果", "List quizzes and results"))(quizzes)
app.command("download", help=t("cli.download"))(download)
app.command("submit", help=t("cli.submit"))(submit)
app.command("sync", help=t("cli.sync"))(sync)
app.add_typer(schedule_app, name="schedule", help=t("cli.schedule"))
app.command("setup", help=t("cli.setup"))(setup)
app.command("members", help=t("cli.members"))(members)
app.command("message", help=t("cli.message"))(message)
app.command("announcements", help=t("cli.announcements"))(announcements)
app.add_typer(profile_app, name="profile", help="Manage profiles")
app.add_typer(skill_app, name="skill", help="Install the e3cli SKILL.md into Claude Code / Codex / Gemini CLI")


def _version(value: bool):
    if value:
        version()
        raise typer.Exit()


@app.callback()
def root(version_: bool = typer.Option(False, "--version", callback=_version, is_eager=True, help="Show version")):
    pass


@app.command()
def version():
    """Show version"""
    typer.echo(f"e3cli {__version__}")


def main() -> None:
    """程式進入點：首次設定、預設開啟介面、統一處理錯誤。"""
    args = sys.argv[1:]
    # shell 補全是開新終端機時自動跑的，不能被設定精靈擋住
    completing = "_E3CLI_COMPLETE" in os.environ or {"--show-completion", "--install-completion"} & set(args)
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    if is_first_run() and terminal and not completing and args[:1] not in (["version"], ["--version"], ["--help"], ["setup"]):
        run_setup_wizard()
        return
    if not args and terminal:
        sys.argv.append("i")
    try:
        app()
    except (NeedsConfirm, *EXPECTED) as e:
        sys.exit(fail(e))
