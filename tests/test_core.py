"""核心與文字指令。"""

import json
import sys
import threading
import time

import pytest

from e3cli import cli, core
from e3cli.commands import _common
from tests.fake_moodle import DAY, Moodle, login


@pytest.fixture
def moodle():
    m = Moodle()
    m.dir = login(m)
    m.report = m.dir / "報告.pdf"
    m.report.write_bytes(b"%PDF")
    yield m
    m.close()


@pytest.fixture
def run(moodle, monkeypatch, capsys):
    """執行一個指令，回傳 (結束代碼, stdout, stderr)。沒有終端機，跟 agent 呼叫時一樣。"""
    def go(*args):
        monkeypatch.setattr(sys, "argv", ["e3cli", *map(str, args)])
        _common._state["json"] = False
        with pytest.raises(SystemExit) as e:
            cli.main()
            raise SystemExit(0)
        out = capsys.readouterr()
        return e.value.code or 0, out.out, out.err
    return go


def tokens_sent(moodle):
    return [q for _, q in moodle.log if "token=" in q]


# ── 登入 token ──


def test_token_never_leaves_the_moodle_site(moodle):
    e3 = core.E3.open()
    for url in ("https://app.sli.do/x", "https://127.0.0.1/x", "http://127.0.0.1:1/x", moodle.url.replace("http://", "http://evil@") + "0/x"):
        assert e3.client.download_url(url) == url
    assert "token=" in e3.client.download_url(moodle.url + "/f/a.pdf")


def test_external_links_are_not_downloaded(moodle):
    other = Moodle()
    try:
        moodle.files.append({"type": "url", "filename": "Slido", "fileurl": f"{other.url}/f/a.pdf", "timemodified": 1})
        moodle.files.append({"type": "file", "filename": "x.pdf", "fileurl": f"{other.url}/f/a.pdf", "timemodified": 1})
        e3 = core.E3.open()
        files = e3.materials(1)
        assert [f["name"] for f in files if f["link"]] == ["Slido", "x.pdf"]
        list(e3.download(e3.course(1), files).run())
        assert other.log == []
        with pytest.raises(core.CoreError):
            e3.fetch({"name": "x", "url": f"{other.url}/f/a.pdf"}, moodle.dir)
        assert other.log == []
    finally:
        other.close()


def test_expired_token(moodle, run):
    login(moodle, "expired")
    assert run("courses")[0] == 4
    code, out, _ = run("assignments", "--json")
    assert (code, json.loads(out)["error"]) == (4, "login_required")


def test_switching_to_profile_without_token_clears_the_old_one(moodle):
    from e3cli.config import load_token
    from e3cli.credential import activate_profile, save_credentials

    save_credentials("u", "p", "other")
    assert activate_profile("other")
    assert load_token() is None


def test_error_messages_do_not_contain_urls(moodle):
    e3 = core.E3.open()
    moodle.close()
    with pytest.raises(Exception) as e:
        e3.info()
    assert "http" not in core.explain(e.value) and "token" not in core.explain(e.value)


# ── 下載 ──


def download(e3, **kw):
    job = e3.download(e3.course(1), **kw)
    return job, list(job.run())


def test_download_then_skip(moodle):
    e3 = core.E3.open()
    job, done = download(e3)
    assert {d.name for _, d, _ in done} == {"a.pdf", "b.pdf", "c.pdf"}
    assert (job.root / "第一章" / "a.pdf").read_bytes() == moodle.blobs["a.pdf"]
    job, done = download(e3)
    assert (done, len(job.have)) == ([], 3)
    (job.root / "第一章" / "b.pdf").unlink()
    assert download(e3)[1] == []  # 使用者刪掉的，同步時不會又抓回來
    assert [d.name for _, d, _ in download(e3, force=True)[1]] == ["b.pdf"]


def test_same_name_and_hostile_names(moodle):
    moodle.files = [{**moodle.files[0], "filename": n} for n in ("same.pdf", "../../../evil.pdf")]
    moodle.files.append({**moodle.files[1], "filename": "Same.pdf"})
    e3 = core.E3.open()
    job, done = download(e3)
    assert sorted(d.name for _, d, _ in done) == [".._.._.._evil.pdf", "Same (2).pdf", "same.pdf"]
    assert all(d.resolve().is_relative_to(job.root.resolve()) for _, d, _ in done)


def test_updated_file_keeps_my_notes(moodle):
    e3 = core.E3.open()
    folder = download(e3)[0].root / "第一章"
    (folder / "a.pdf").write_bytes(b"my notes")
    for f in moodle.files[:2]:
        f["timemodified"] = 200
    moodle.blobs["b.pdf"] = b"B" * 10
    download(e3)
    assert (folder / "a.pdf").read_bytes() == b"my notes"
    assert (folder / "a (2).pdf").read_bytes() == moodle.blobs["a.pdf"]
    assert (folder / "b.pdf").read_bytes() == b"B" * 10  # 沒動過的直接換新
    assert not (folder / "b (2).pdf").exists()


def test_incomplete_download_leaves_nothing(moodle):
    moodle.truncate = {"a.pdf"}
    job, done = download(core.E3.open())
    assert [f["name"] for f, _, r in done if isinstance(r, Exception)] == ["a.pdf"]
    assert sorted(p.name for p in job.root.rglob("*.*")) == ["b.pdf", "c.pdf"]


def test_cancel(moodle):
    e3 = core.E3.open()
    job = e3.download(e3.course(1))
    job.stop.set()
    with pytest.raises(core.DownloadCancelled):
        list(job.run())
    assert not list(job.root.rglob("*.pdf*")) if job.root.exists() else True


# ── 繳交 ──


def test_submit(moodle, run):
    code, out, _ = run("submit", 10, moodle.report, "--text", "<b>嗨", "--json")
    assert (code, json.loads(out)["error"]) == (3, "needs_confirmation")
    assert "報告.pdf" in "".join(json.loads(out)["preview"])
    assert run("submit", 10, moodle.report)[0] == 3
    assert (moodle.writes, moodle.uploaded) == ([], [])

    code, out, _ = run("submit", 10, moodle.report, "--text", "<b>嗨", "--yes", "--json")
    assert (code, json.loads(out)["status"], json.loads(out)["files"]) == (0, "submitted", ["報告.pdf"])
    fn, form = moodle.writes[0]
    assert (fn, form["plugindata[files_filemanager]"]) == ("mod_assign_save_submission", "777")
    assert form["plugindata[onlinetext_editor][text]"] == "<p>&lt;b&gt;嗨</p>"
    assert "會取代" in "".join(core.E3.open().plan_submit(10, [moodle.report]).preview)


def test_submit_refusals(moodle, run):
    a, now = moodle.assignment, int(time.time())
    for change, last, args, why in (
        ({"duedate": now - DAY}, {}, [], "已過截止"),
        ({"cutoffdate": now - 5, "duedate": now - DAY}, {}, ["--force"], "關閉"),
        ({"allowsubmissionsfromdate": now + DAY}, {}, [], "還沒開放"),
        ({}, {"canedit": False}, [], "關閉"),
        ({"configs": a["configs"][1:]}, {}, [], "不收檔案"),
    ):
        moodle.assignment, old = {**a, **change}, moodle.last
        moodle.last = {**old, **last}
        code, _, err = run("submit", 10, moodle.report, "--yes", *args)
        moodle.last = old
        assert (code, why in err) == (1, True), (why, err)
    moodle.assignment = {**a, "duedate": now - DAY}
    assert run("submit", 10, moodle.report, "--yes", "--force")[0] == 0
    assert run("submit", 10, "/no/such", "--yes")[0] == 1
    assert run("submit", 999, moodle.report, "--yes")[0] == 1


def test_draft_stage_is_finalised(moodle, run):
    moodle.assignment.update(submissiondrafts=1, requiresubmissionstatement=1)
    assert run("submit", 10, moodle.report, "--draft", "--yes")[0] == 0
    assert (moodle.status, len(moodle.writes)) == ("draft", 1)
    assert "原創" in run("submit", 10, moodle.report)[2]
    assert run("submit", 10, moodle.report, "--yes")[0] == 0
    assert moodle.writes[-1][0] == "mod_assign_submit_for_grading"
    assert moodle.writes[-1][1]["acceptsubmissionstatement"] == "1"


def test_moodle_warnings_are_failures(moodle, run):
    moodle.warnings = [{"message": "Could not save submission."}]
    code, _, err = run("submit", 10, moodle.report, "--yes")
    assert (code, "Could not save" in err) == (1, True)


def test_group_status(moodle):
    moodle.assignment["teamsubmission"], moodle.status = 1, "submitted"
    row = core.E3.open().assignments()[0]
    assert row["submitted"] and row["by_group"]


def test_message_needs_confirmation(moodle, run):
    assert run("message", 8, "嗨")[0] == 3
    assert moodle.writes == []
    assert run("message", 8, "嗨", "--yes")[0] == 0
    assert moodle.writes[0][1]["messages[0][touserid]"] == "8"


# ── 其他指令 ──


def test_json_commands(moodle, run):
    for args in (["courses", "--all"], ["assignments"], ["assignments", "--pending", "-c", "微積分"], ["announcements"], ["quizzes"],
                 ["grades", "-c", "1"], ["members", "-c", "微積分"]):
        code, out, _ = run(*args, "--json")
        assert code == 0 and isinstance(json.loads(out), list) and json.loads(out), args
        assert run(*args)[0] == 0
    code, out, _ = run("assignments", "--detail", 10, "--json")
    assert json.loads(out)["text"] == "寫完"
    assert run("grades", "-c", "沒有這門")[0] == 1
    assert run("i")[0] == 1
    assert run("--version")[1].startswith("e3cli ")


def test_sync(moodle, run):
    code, out, _ = run("sync", "--json")
    d = json.loads(out)
    assert (code, len(d["downloaded"]), [a["id"] for a in d["new_assignments"]]) == (0, 3, [10])
    d = json.loads(run("sync", "--json")[1])
    assert (d["downloaded"], d["skipped"], d["new_assignments"]) == ([], 3, [])
    assert run("sync", "--quiet")[1] == ""
    moodle.files[0]["timemodified"], moodle.truncate = 300, {"a.pdf"}
    assert run("download")[0] == 1


def test_other_peoples_text_is_harmless(moodle, run):
    assert "\x1b" not in core.E3.open().announcements()[0]["title"]
    assert "作業[b]一" in run("assignments", "--detail", 10)[1]
    assert core.text_of("<script>x</script><p>a&nbsp;b</p><a href='http://u'>t</a>") == "a b\nt (http://u)"


def test_login_functions(moodle):
    with pytest.raises(core.CoreError):
        core.login("nycu", moodle.url, "u", "wrong")
    with pytest.raises(core.CoreError):
        core.login("../x", moodle.url, "u", "right")
    core.login("nycu", moodle.url, "u", "right")
    assert core.E3.open().me()["name"] == "測試"
    assert core.login_again() is True


def test_first_run_launches_setup_only_in_a_terminal(moodle, run, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "is_first_run", lambda: True)
    monkeypatch.setattr(cli, "run_setup_wizard", lambda: calls.append(1))
    run("courses")
    assert calls == []
    for s in (sys.stdin, sys.stdout):
        monkeypatch.setattr(s, "isatty", lambda: True, raising=False)
    run("courses")
    assert calls == [1]


def test_parallel_requests_share_one_session(moodle):
    e3, errors = core.E3.open(), []

    def work():
        try:
            e3.assignments()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
