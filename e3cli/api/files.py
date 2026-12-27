"""檔案下載功能。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from e3cli.api.client import MoodleAPIError, MoodleClient


class DownloadCancelled(Exception):
    """使用者取消下載。"""


def download_file(
    client: MoodleClient,
    fileurl: str,
    dest: Path,
    on_bytes: Callable[[int], None] | None = None,
    stop: threading.Event | None = None,
) -> Path:
    """
    從 Moodle 下載檔案到本地路徑。

    先寫到 .part，完整了才換成正式檔名，所以中斷不會留下壞檔。
    """
    if stop and stop.is_set():
        raise DownloadCancelled
    with client.session.get(client.download_url(fileurl), stream=True, timeout=120) as resp:
        resp.raise_for_status()
        # Moodle 出錯時回的是 200 加一段 JSON，不能存成檔案
        if resp.headers.get("Content-Type", "").startswith("application/json") and not dest.name.endswith(".json"):
            data = resp.json()
            if isinstance(data, dict) and ("errorcode" in data or "error" in data):
                raise MoodleAPIError(data.get("errorcode", "unknown"), data.get("error") or data.get("message", ""))
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        try:
            got = 0
            with open(part, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    if stop and stop.is_set():
                        raise DownloadCancelled
                    f.write(chunk)
                    got += len(chunk)
                    if on_bytes:
                        on_bytes(len(chunk))
            length = resp.headers.get("Content-Length")
            if length and "Content-Encoding" not in resp.headers and got != int(length):
                raise OSError(f"incomplete download ({got}/{length})")
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
    return dest
