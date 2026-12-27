"""e3cli download — 預設只下載當期課程的教材。"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn
from rich.table import Table

from e3cli.commands._common import console, emit, find_course, json_mode, json_option
from e3cli.core import E3, explain
from e3cli.i18n import t


def select_courses(course_list: list[dict]) -> list[dict]:
    """互動式選擇課程。"""
    table = Table(title=t("dl.select_prompt"))
    table.add_column("#", style="cyan", width=4)
    table.add_column(t("courses.col_name"))
    for i, c in enumerate(course_list, 1):
        table.add_row(str(i), f"{escape(c['code'])}  [bold]{escape(c['name'])}[/bold]")
    console.print(table)
    raw = typer.prompt(t("tui.enter_number"), default="all").strip().lower()
    if raw in ("all", "a"):
        return course_list
    picked = {int(p) - 1 for p in raw.split(",") if p.strip().isdigit()}
    return [c for i, c in enumerate(course_list) if i in picked] or course_list


def pick_scope(e3: E3, course: str | None, select: bool, all_courses: bool) -> list[dict]:
    if course:
        return [find_course(e3, course)]
    if select:
        return select_courses(e3.courses())
    return e3.courses(all_courses)


def download_courses(e3: E3, scope: list[dict], quiet: bool = False) -> dict:
    """下載這些課程的新教材。單一檔案或單一課程失敗不影響其他的。"""
    quiet = quiet or json_mode()
    done, failed, skipped = [], [], 0
    for c in scope:
        if not quiet:
            console.print(f"\n[cyan]{escape(c['code'])}  [bold]{escape(c['name'])}[/bold][/cyan]")
        try:
            job = e3.download(c)
        except Exception as e:
            if getattr(e, "errorcode", "") == "invalidtoken":
                raise
            failed.append({"course": c["name"], "file": None, "error": explain(e)})
            if not quiet:
                console.print(f"  [red]✗ {escape(explain(e))}[/red]")
            continue
        skipped += len(job.have)
        if not job.todo:
            if not quiet:
                console.print(f"  [dim]{t('dl.no_new')}[/dim]")
            continue
        columns = TextColumn("  {task.description}"), BarColumn(), DownloadColumn()
        with Progress(*columns, console=console, disable=quiet) as bar:
            task = bar.add_task(f"{len(job.todo)}", total=job.size or None)
            for f, dest, result in job.run(on_bytes=lambda n: bar.advance(task, n)):
                if isinstance(result, Exception):
                    failed.append({"course": c["name"], "file": f["name"], "error": explain(result)})
                    bar.console.print(f"  [red]✗ {escape(f['name'])}: {escape(explain(result))}[/red]") if not quiet else None
                else:
                    done.append(str(dest))
                    if not quiet:
                        bar.console.print(f"  [green]↓[/green] {escape(str(dest.relative_to(job.root)))}", highlight=False)
    return {"downloaded": done, "skipped": skipped, "failed": failed, "folder": str(e3.cfg.storage.download_dir)}


def download(
    course: str = typer.Option(None, "--course", "-c", help=t("dl.opt_course")),
    all_courses: bool = typer.Option(False, "--all", "-a", help=t("dl.opt_all")),
    select: bool = typer.Option(False, "--select", "-s", help="Interactive course selection"),
    json_: bool = json_option(),
):
    """Download course materials (current semester by default)."""
    e3 = E3.open()
    result = download_courses(e3, pick_scope(e3, course, select, all_courses))
    if not emit(result):
        console.print(f"\n[green]{t('dl.done', new=len(result['downloaded']), skip=result['skipped'])}[/green]")
        console.print(f"[dim]{t('dl.saved_to', path=escape(result['folder']))}[/dim]")
    if result["failed"]:
        raise typer.Exit(1)
