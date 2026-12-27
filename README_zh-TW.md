<p align="center">
  <img src="https://img.shields.io/badge/python-3.11+-blue?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey?logo=apple&logoColor=white" alt="Platform">
  <img src="https://img.shields.io/github/license/junlinwk/e3cli?color=green" alt="License">
  <img src="https://img.shields.io/github/v/tag/junlinwk/e3cli?label=version&color=orange" alt="Version">
</p>

<h1 align="center">e3cli</h1>

<p align="center">
  <b>Moodle 自動化 CLI 工具 — 支援任何 Moodle 平台</b><br>
  同步課程、下載教材、提交作業、查看公告 — 全部在終端機完成。
</p>

<p align="center">
  <a href="#安裝">安裝</a> &bull;
  <a href="#快速開始">快速開始</a> &bull;
  <a href="#指令說明">指令</a> &bull;
  <a href="#互動模式">互動模式</a> &bull;
  <a href="#安全性">安全性</a> &bull;
  <a href="#ai-agent-整合">AI Agent</a> &bull;
  <a href="./README.md">English</a>
</p>

---

> **正確用法：** 寫完作業後懶得開網頁，直接用 CLI 上傳。
>
> ~~**錯誤用法：** 給 Claude Code 自動拉新的 E3 作業，做完上傳，省時省力。（不建議這麼做）~~

## 功能

- **登入** — Moodle Web Service API 認證，帳密加密儲存
- **多帳號** — 支援多個帳號，每個帳號獨立儲存 Moodle 網址；切換帳號即切換學校
- **課程** — 按學期分組列出修課清單，查看課程簡介
- **作業** — 查看作業描述、截止日期、繳交狀態、附件
- **下載** — 批次下載課程教材（預設只抓當期）
- **提交 / 編輯** — 上傳、提交、重新上傳（覆蓋）作業
- **公告** — 查看課程公告內容
- **成員** — 列出課程成員（教師與學生）
- **訊息** — 發送 Moodle 站內訊息給課程成員
- **同步** — 一個指令拉取所有新內容（教材 + 作業狀態）
- **排程** — 基於 cron 的自動同步
- **互動介面** — 全螢幕介面，鍵盤滑鼠都能用（直接輸入 `e3cli`）
- **成績／測驗** — 查看成績、測驗作答次數與結果
- **方便寫腳本** — 所有查詢都支援 `--json`，並有固定的結束代碼
- **雙語** — 完整中文/英文支援
- **多校支援** — 支援任何 Moodle 平台（可設定學期格式）
- **AI Agent Skill** — 內建 SKILL.md，可一鍵安裝到 Claude Code / Codex CLI / Gemini CLI / Antigravity CLI (`agy`)（`e3cli skill install`）

## 支援平台

| 平台 | 架構 | 狀態 |
|------|------|------|
| macOS | Apple Silicon (ARM64) | :white_check_mark: 支援 |
| macOS | Intel (x86_64) | :white_check_mark: 支援 |
| Linux | x86_64 | :white_check_mark: 支援 |
| Linux | ARM64 | :white_check_mark: 支援 |

需要 **Python 3.11+**。

---

## 安裝

### Homebrew（推薦）

```bash
brew tap junlinwk/e3cli
brew install e3cli
```

### pipx

```bash
pipx install git+https://github.com/junlinwk/e3cli.git
```

### pip

```bash
pip install git+https://github.com/junlinwk/e3cli.git
```

### 從原始碼安裝

```bash
git clone https://github.com/junlinwk/e3cli.git
cd e3cli
pip install -e ".[dev]"
```

> 安裝完成後，`e3cli` 即可作為系統指令使用。

### 更新

| 安裝方式 | 更新指令 |
|---------|---------|
| Homebrew | `brew update && brew upgrade e3cli` |
| pipx (GitHub) | `pipx install git+https://github.com/junlinwk/e3cli.git --force` |
| pipx (PyPI) | `pipx upgrade e3cli` |
| pip (PyPI) | `pip install e3cli --upgrade` |

---

## 快速開始

> 首次執行時，**任何** `e3cli <指令>` 都會自動啟動互動式設定引導（語言、Moodle 網址、學期格式、別名、登入、AI agent skill）。設定完後請再執行一次原本的指令。

```bash
# 1. 登入（首次使用會啟動互動式引導）
e3cli login --save

# 2. 列出修課清單
e3cli courses

# 3. 下載當期教材
e3cli download

# 4. 查看作業與截止日期
e3cli assignments

# 5. 提交作業
e3cli submit <作業ID> homework.pdf

# 6. 啟動互動模式
e3cli
```

---

## 指令說明

### `e3cli login`

登入 Moodle 帳號並儲存 API token。

```bash
e3cli login                    # 互動式輸入
e3cli login -u <學號>           # 指定帳號
e3cli login --save             # 加密儲存帳密，下次自動登入
e3cli login --refresh          # 用已儲存的帳密重新取得 token
```

### `e3cli logout`

安全清除所有已儲存的認證資料。

```bash
e3cli logout
```

### `e3cli courses`

按學期分組列出修課清單。

```bash
e3cli courses                  # 只顯示當期
e3cli courses --all            # 所有學期
e3cli courses --semester 1142  # 指定學期
```

### `e3cli assignments`

查看作業，含描述、截止日期、繳交狀態、附件數量。按緊急度排序（未繳最近到期在上，已過期在中，已繳交在下）。

```bash
e3cli assignments                  # 當期
e3cli assignments --due-soon 7     # 7 天內到期
e3cli assignments --all            # 所有學期
e3cli assignments --detail <ID>    # 查看完整描述與附件
e3cli assignments --detail <ID> --download         # 同時下載作業附件
e3cli assignments --detail <ID> --download -o DIR  # 下載到指定資料夾
```

### `e3cli download`

下載課程教材（預設只下載當期）。

```bash
e3cli download                     # 當期課程（預設）
e3cli download --all               # 所有學期
e3cli download --course "OS"       # 模糊比對課程名稱
e3cli download --select            # 互動式選擇課程
```

檔案預設儲存在 `~/e3-downloads/<帳號>/<課程>/<章節>/`，已下載的檔案會自動跳過。老師更新了你改過的檔案時，新版會另存成 `檔名 (2).pdf`，不會蓋掉你的筆記。

### `e3cli submit`

上傳並提交作業。

```bash
e3cli submit <作業ID> file1.pdf file2.zip
e3cli submit <作業ID> report.pdf --text "一些備註"
e3cli submit <作業ID> late-hw.pdf --force     # 過期仍可強制提交
e3cli submit <作業ID> draft.pdf --draft       # 只存草稿
e3cli submit <作業ID> report.pdf --yes        # 不再詢問，直接送出
```

送出前會先預覽並詢問。沒有終端機的情況（腳本、AI agent）要加 `--yes` 才會送出。對同一作業重新提交會覆蓋之前的繳交。

### `e3cli grades`、`e3cli quizzes`

```bash
e3cli grades -c "OS"           # 一門課的成績
e3cli quizzes                  # 當期的測驗、作答次數、最高分
```

### `e3cli announcements`

查看課程公告。

```bash
e3cli announcements                        # 當期所有課程
e3cli announcements -c "OS"                # 列出公告
e3cli announcements -c "OS" --detail <ID>  # 查看完整內容與附件
```

### `e3cli members`

列出課程成員，含角色與 email。

```bash
e3cli members -c "OS"          # 教師在前
```

### `e3cli message`

發送 Moodle 站內訊息（對方是否收到 email 取決於其通知設定）。

```bash
e3cli message <用戶ID> "你好"     # 直接發送
e3cli message <用戶ID>            # 互動式多行輸入
```

### JSON 輸出與結束代碼

`courses`、`assignments`、`grades`、`quizzes`、`announcements`、`members`、`download`、`sync`、`submit`、`message` 都可以加 `--json`。

| 結束代碼 | 意思 |
|----------|------|
| 0 | 成功 |
| 1 | 失敗（`--json` 時輸出 `{"error", "message"}`） |
| 2 | 用法錯誤 |
| 3 | 需要確認，還沒送出；確認後加 `--yes` 重跑 |
| 4 | 還沒登入，或登入已失效 |

### `e3cli sync`

一鍵拉取所有新教材並更新作業狀態。

```bash
e3cli sync                     # 當期課程（預設）
e3cli sync --all               # 所有學期
e3cli sync --course "OS"       # 指定課程
e3cli sync --quiet             # 安靜模式（適用排程）
```

### `e3cli schedule`

管理基於 crontab 的自動同步。

```bash
e3cli schedule enable                  # 預設每 60 分鐘
e3cli schedule enable --interval 30    # 每 30 分鐘
e3cli schedule disable                 # 停用
e3cli schedule status                  # 查看目前狀態
```

### `e3cli profile`

管理多帳號。每個帳號獨立儲存帳密、token 和 **Moodle 網址**，切換帳號即可切換學校平台。

```bash
e3cli profile                  # 列出所有帳號（含學校網址）
e3cli profile use <名稱>       # 切換到指定帳號（同時切換 Moodle 網址）
e3cli profile remove <名稱>    # 刪除帳號
```

切換帳號時，`config.toml` 中的 Moodle 網址會自動更新為該帳號所屬學校。

```bash
# 登入不同學校
e3cli login --profile nycu --url https://e3p.nycu.edu.tw --save
e3cli login --profile ntu --url https://cool.ntu.edu.tw --save

# 切換學校
e3cli profile use nycu    # → 連線 NYCU E3
e3cli profile use ntu     # → 連線 NTU COOL
```

### `e3cli setup`

重新執行互動式設定引導。共 6 步驟：Moodle 網址 → 學期格式 → 下載目錄 → 指令別名 → 登入 → AI agent skill 安裝。

```bash
e3cli setup
```

> 首次執行任何 `e3cli` 指令時（找不到 config 檔），會自動跑這個 wizard。

### `e3cli skill`

安裝內建的 SKILL.md，讓 AI 編程助手（Claude Code / Codex CLI / Gemini CLI / Antigravity CLI `agy`）知道如何正確使用 e3cli — 何時 sync、如何讀取作業完整描述、提交前必先詢問等。

```bash
e3cli skill status                # 列出偵測到 / 已安裝的 agent
e3cli skill install               # 自動偵測 ~/.claude / ~/.codex / ~/.gemini / antigravity-cli
e3cli skill install -t claude     # 安裝到特定目標 (claude/codex/gemini/antigravity)
e3cli skill install -t all        # 安裝到所有已知 agent（即使未偵測到）
e3cli skill install --force       # 覆寫既有的
e3cli skill uninstall             # 從所有 agent 目錄移除
```

setup wizard 的 Step 6 會自動詢問是否安裝；事後跑 `e3cli skill install` 效果相同。

### `e3cli version`

```bash
e3cli version
```

---

## 互動模式

直接輸入 `e3cli`（或 `e3cli i`）就會開啟全螢幕介面，鍵盤和滑鼠都能操作。

| 頁面 | 內容 |
|------|------|
| **總覽** | 接下來要交的作業、還沒作答的測驗、最新公告 |
| **作業** | 所有還沒交的作業，越接近截止顏色越紅；可看說明、附件、評語並繳交 |
| **公告**／**測驗** | 當期所有課程的 |
| **教材同步** | 先看每門課有幾個新檔案、多大，再決定要不要下載 |
| **所有課程** | 歷年學期的課 |
| **帳號** | 切換、新增、重新登入、刪除；不同學校也可以 |
| **課程** | 頁籤：作業、教材、公告、成績、測驗、成員（可傳訊息）、簡介 |

| 按鍵 | 功能 |
|------|------|
| `↑` `↓`、`Enter`／`→`、`←`／`Esc` | 移動、打開、返回 |
| `1`–`7`、`[` `]` | 切換頁面、切換課程裡的頁籤 |
| `/`、`r` | 搜尋、重新整理 |
| `f`、`s` | 作業：切換未交／全部、繳交 |
| `空白鍵`、`a`、`d`、`c` | 教材：勾選、全選未下載的、下載、取消 |
| `?`、`q` | 說明、離開 |

繳交時可以從最近的檔案挑、瀏覽資料夾，或把檔案拖進終端機視窗。送出前一定會先預覽，確認後才真的送出。

---

## 設定檔

位置：`~/.e3cli/config.toml`

```toml
[moodle]
url = "https://e3p.nycu.edu.tw"
service = "moodle_mobile_app"

[storage]
download_dir = "~/e3-downloads"

[schedule]
interval_minutes = 60
notify = true

[general]
lang = "zh"              # "zh" 或 "en"，省略則自動偵測
semester_format = "nycu"  # "nycu", "western", "none"
alias = ""                # 自訂指令名稱（如 "moodle"）
```

### 學期格式

| 格式 | 適用學校 | 範例 |
|------|---------|------|
| `nycu`（預設） | 陽明交大、台大等台灣大學 | `1142` = 114學年第2學期 |
| `western` | 西曆年制學校 | `2025` |
| `none` | 任何學校（不過濾） | 所有課程視為當期 |

首次執行時自動建立。可手動編輯，或執行 `e3cli setup` 重新設定。

---

## 安全性

### 帳密儲存機制

e3cli 使用 **PBKDF2-HMAC-SHA256** 金鑰衍生搭配完整性驗證來保護帳密：

```
~/.e3cli/profiles/<名稱>/
  key               # 256-bit 隨機加密金鑰   (chmod 600)
  credentials.enc   # 加密後的帳號密碼       (chmod 600)
  token             # Moodle API token       (chmod 600)
  profile.json      # Moodle 網址與服務設定
```

| 措施 | 說明 |
|------|------|
| 加密 | PBKDF2-HMAC-SHA256（10 萬次迭代）+ XOR 串流加密 |
| 完整性 | 每次讀取時驗證 HMAC-SHA256 |
| 檔案權限 | `chmod 600` — 僅擁有者可讀寫 |
| 密碼輸入 | `getpass` — 不會出現在 shell 歷史記錄或 CLI 參數中 |
| 登出 | `e3cli logout` 先覆寫為零再刪除 |
| 金鑰分離 | 加密金鑰與加密資料分開儲存 |

### 不會儲存的東西

- :x: 不會在磁碟上存明文密碼
- :x: 不會把帳密寫進 `config.toml`
- :x: 不會存在環境變數中
- :x: 不會出現在 shell 歷史記錄中

### 建議

- `e3cli login --save` 只在信任的機器上使用
- 在共用電腦上用完後執行 `e3cli logout`
- `~/.e3cli/` 目錄已加入 `.gitignore` — 永遠不要 commit 它

---

## AI Agent 整合

e3cli 內建一份 `SKILL.md`，教 AI 編程助手 — [Claude Code](https://claude.ai/code)、OpenAI Codex CLI、Google Gemini CLI、以及 Google Antigravity CLI (`agy`，Gemini CLI 的繼任者) — 如何正確使用：先 sync、開工前先讀完整作業描述、提交前必先詢問、不讀帳密檔等。

### 安裝 skill

setup wizard 的 Step 6 會自動詢問。事後手動安裝：

```bash
e3cli skill install               # 自動偵測 ~/.claude / ~/.codex / ~/.gemini / antigravity-cli
e3cli skill status                # 查看偵測 / 安裝狀態
```

裝好後，agent 偵測到 Moodle 相關需求（"Moodle"、"NYCU"、"E3"、"作業"、"繳交" …）就會自動依照內建流程操作。

### Agent 能做的事

- 同步並檢查新作業 (`e3cli sync`)
- 讀取作業描述與已下載的教材
- 協助完成作業（需人工審查）
- 提交完成的作業 (`e3cli submit`)

詳見 [`e3cli/skills/e3cli/SKILL.md`](./e3cli/skills/e3cli/SKILL.md)、[`CLAUDE.md`](./CLAUDE.md) 與 [`e3cli/agent_prompt.md`](./e3cli/agent_prompt.md)。

> **注意：** AI agent 在提交作業前一定會先詢問確認。

---

## 本地資料

| 路徑 | 用途 |
|------|------|
| `~/.e3cli/config.toml` | 使用者設定 |
| `~/.e3cli/token` | 當前帳號的 Moodle API token (chmod 600) |
| `~/.e3cli/active_profile` | 當前帳號名稱 |
| `~/.e3cli/profiles/<名稱>/` | 各帳號的帳密、token、金鑰、Moodle 網址 |
| `~/.e3cli/data/e3cli.db` | SQLite 追蹤資料庫 |
| `~/e3-downloads/` | 下載的課程教材 |

---

## 開發

```bash
git clone https://github.com/junlinwk/e3cli.git
cd e3cli
make dev       # pip install -e ".[dev]"
make lint      # ruff check
make test      # pytest
make build     # python -m build
```

## 未來規劃

- [x] 方向鍵互動介面
- [x] 學期過濾（預設當期）
- [x] 多校 Moodle 支援（每個帳號獨立網址）
- [x] 作業描述與附件
- [x] 課程公告
- [x] 課程成員與訊息
- [x] 編輯/重新提交作業
- [ ] AI 教材自動摘要
- [ ] AI 輔助作業撰寫
- [ ] 智慧截止日期通知與優先排序
- [ ] 桌面通知（Linux `notify-send`、macOS `osascript`）
- [ ] 平行下載加速

---

## 授權

[MIT](./LICENSE)
