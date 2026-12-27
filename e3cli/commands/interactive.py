"""e3cli i — 開啟互動介面。"""

from __future__ import annotations

import sys


from e3cli.core import CoreError
from e3cli.i18n import L


def interactive():
    """Open the full-screen interface."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise CoreError(L("互動介面只能在終端機裡開", "The interactive interface needs a terminal"))
    from e3cli.tui import run

    run()
