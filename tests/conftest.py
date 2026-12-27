"""測試一律用暫存的設定資料夾；必須在載入 e3cli 之前設定，才不會碰到使用者真正的帳號。"""

import os
import tempfile

_home = tempfile.mkdtemp(prefix="e3cli-test-")
os.environ["E3CLI_CONFIG_DIR"] = os.path.join(_home, "config")
os.environ["E3CLI_DOWNLOAD_DIR"] = os.path.join(_home, "downloads")
os.environ["E3CLI_LANG"] = "zh"
