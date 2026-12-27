# E3CLI — Claude Code Integration

## What is this?

e3cli is a CLI tool for Moodle platforms (default: NYCU E3). It can sync courses, download materials, check assignments, view announcements, list members, send messages, and submit homework.

## Quick Reference

```bash
# Sync current semester (materials + assignments)
e3cli sync

# List assignments (sorted by urgency, with submission status)
e3cli assignments

# Assignments due within 7 days
e3cli assignments --due-soon 7

# View full assignment description + attachments
e3cli assignments --detail <ASSIGNMENT_ID>

# Download an assignment's attachments (default: <download_dir>/<course>/_assignments/<name>/)
e3cli assignments --detail <ASSIGNMENT_ID> --download
e3cli assignments --detail <ASSIGNMENT_ID> --download -o ./hw3

# List courses (current semester)
e3cli courses
e3cli courses --all    # all semesters

# Download materials
e3cli download                     # current semester
e3cli download --course "OS"       # specific course (fuzzy match)

# View announcements
e3cli announcements -c "OS"
e3cli announcements -c "OS" --detail <ID>

# List course members
e3cli members -c "OS"

# Send message to a user
e3cli message <USER_ID> "message text"

# Grades, quizzes
e3cli grades -c "OS"
e3cli quizzes

# Submit assignment: prints a preview and exits 3; add --yes to really send
e3cli submit <ASSIGNMENT_ID> <FILE_PATH>
e3cli submit <ASSIGNMENT_ID> <FILE_PATH> --yes

# Re-submit (overwrite) — same command, overwrites previous
e3cli submit <ASSIGNMENT_ID> <NEW_FILE_PATH>

# Profile management (multi-account, multi-school)
e3cli profile                      # list all profiles (with Moodle URL)
e3cli profile use <name>           # switch profile (also switches Moodle URL)
e3cli profile remove <name>        # remove a profile
e3cli login --profile <name> --url <moodle-url> --save  # add profile for different school

# Full-screen interface (for the user)
e3cli

# Token expired?
e3cli login --refresh

# AI agent skill (install SKILL.md into Claude Code / Codex / Gemini / Antigravity CLI)
e3cli skill status                 # check what's detected / installed
e3cli skill install                # auto-install for detected agents
e3cli skill install -t claude      # specific target (claude/codex/gemini/antigravity)
e3cli skill uninstall              # remove
```

> **First run:** if `~/.e3cli/config.toml` doesn't exist, ANY `e3cli <cmd>` launches the interactive setup wizard. The wizard is 6 steps (Moodle URL → semester format → download dir → alias → login → AI agent skill install). After completion, re-run the original command.

## Code layout

| File | Role |
|------|------|
| `e3cli/core.py` | Queries, write plans (`Plan`), downloads. Prints nothing, asks nothing |
| `e3cli/commands/` | Text commands on top of `core`; every write goes through `commit()` |
| `e3cli/tui.py`, `tui.tcss` | Full-screen interface (Textual); every write goes through `ConfirmScreen` |
| `tests/fake_moodle.py` | Fake server; tests never touch the real config or site |

- The token equals the user's login. Only send it to URLs that pass `MoodleClient.is_own_url`, and never print request URLs.
- Use `L("中文", "English")` for one-off UI text; both languages are required.
- A new runtime dependency must also be added to the `queue` list in `.github/workflows/release.yml`, or the Homebrew build will miss it.

## Workflow: When a New Assignment is Detected

1. `e3cli assignments` — see what's new/urgent (sorted by deadline). **No sync needed** — this hits the live API.
2. `e3cli assignments --detail <ID>` — read the full description and check attachments. Also live. Add `--download` to save the attachments (they are not part of course materials, so `download`/`sync` never fetch them).
3. **Only if** the user mentions / asks about a specific course's materials: `e3cli download --course "<name>"` or `e3cli sync --course "<name>"`. Avoid blanket `e3cli sync` / `e3cli download` — they pull every file including large media (mp4 lectures, recordings).
4. Work on the assignment
5. `e3cli submit <ID> <file>` — submit when ready
6. **Always confirm with the user before submitting**

## Reading Assignment Details

```bash
# Get assignment list with IDs
e3cli assignments

# Read full description (HTML converted to text)
e3cli assignments --detail 12345

# The output includes:
# - Full description text
# - Attachment list with URLs
# - Submission status
# - Due date
```

## Checking Course Materials

```bash
# Download materials for a course
e3cli download --course "artificial intelligence"

# Materials are saved to the download directory
# The exact path is shown after download completes
```

## Important Rules

1. **Never submit without user confirmation** — always ask before running `e3cli submit`
2. **Academic integrity** — assist, don't replace the student's work
3. **Check deadlines first** — prioritize urgent assignments
4. **Token expiry** — if commands fail with auth errors, run `e3cli login --refresh`
5. **Don't read credential files** — use CLI commands, not direct file access
6. **First-run wizard hangs the agent** — if a command opens an interactive setup wizard (config missing) or `login --refresh` prompt, STOP and tell the user to run `e3cli setup` / `e3cli login --refresh` themselves in their terminal. Both are interactive and will hang an agent session.

## Data Locations

| Path | Content |
|------|---------|
| Download directory | Course materials (shown in sync/download output) |
| `~/.e3cli/data/e3cli.db` | Local tracking database |
| `~/.e3cli/config.toml` | Configuration |

## Full Agent Automation Guide

See `e3cli/agent_prompt.md` for the complete automation workflow.
