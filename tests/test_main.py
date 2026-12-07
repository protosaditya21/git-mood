"""Tests for git-mood. Repo-backed tests build real throwaway git repositories."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import git_mood
from git_mood import analyzer, cli, render
from git_mood.analyzer import (
    MOODS,
    Commit,
    GitMoodError,
    NotAGitRepoError,
    analyze,
    compute_score,
    is_early_bird,
    is_fix_message,
    is_late_night,
    parse_log,
    pick_mood,
    read_commits,
)

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

# 2026-01-05 is a Monday, 2026-01-10 a Saturday.
MONDAY = 5
SATURDAY = 10


def mk(hour: int, subject: str = "feat: add thing", day: int = MONDAY) -> Commit:
    return Commit(
        sha="a" * 40,
        author="Tester",
        when=datetime(2026, 1, day, hour, 0, tzinfo=timezone.utc),
        subject=subject,
    )


def commit_dates(n: int, hour: int = 12) -> list[Commit]:
    return [mk(hour, day=MONDAY + (i % 5)) for i in range(n)]


# --------------------------------------------------------------------------- classification


@pytest.mark.parametrize(
    "subject",
    [
        "fix: null pointer",
        "Fixed the build",
        "fixes #12",
        "bugfix for login",
        "hotfix prod",
        "oops",
        "Whoops, wrong branch",
        "typo",
        'Revert "add feature"',
        "WIP",
        "hmmmm",
        "ughh",
        "forgot to commit file",
        "broke the tests",
    ],
)
def test_fix_messages_are_detected(subject: str) -> None:
    assert is_fix_message(subject)


@pytest.mark.parametrize(
    "subject",
    ["feat: add dashboard", "prefix handling", "refactor parser", "update docs", "suffix", ""],
)
def test_normal_messages_are_not_fixes(subject: str) -> None:
    assert not is_fix_message(subject)


@pytest.mark.parametrize(
    ("hour", "late"),
    [(21, False), (22, True), (23, True), (0, True), (4, True), (5, False), (12, False)],
)
def test_late_night_boundaries(hour: int, late: bool) -> None:
    assert is_late_night(hour) is late


@pytest.mark.parametrize(("hour", "early"), [(4, False), (5, True), (8, True), (9, False)])
def test_early_bird_boundaries(hour: int, early: bool) -> None:
    assert is_early_bird(hour) is early


def test_score_is_clamped() -> None:
    assert compute_score(0, 0, 0) == 100
    assert compute_score(1, 1, 1) == 0
    assert 0 <= compute_score(0.5, 0.5, 0.5) <= 100


@pytest.mark.parametrize(
    ("ratios", "expected"),
    [
        ((0.5, 0.9, 0.9, 0.0), "firefighter"),  # fixes win over everything
        ((0.1, 0.4, 0.0, 0.0), "night_owl"),
        ((0.1, 0.1, 0.5, 0.0), "weekend_warrior"),
        ((0.1, 0.1, 0.1, 0.4), "early_bird"),
        ((0.05, 0.05, 0.1, 0.1), "zen"),
        ((0.2, 0.2, 0.2, 0.1), "steady"),
    ],
)
def test_pick_mood(ratios: tuple[float, float, float, float], expected: str) -> None:
    assert pick_mood(*ratios) == expected


def test_every_mood_emoji_is_two_cells_wide() -> None:
    # The dashboard's box alignment relies on this.
    for mood in MOODS.values():
        assert render.display_width(mood.emoji) == 2, mood.name


# --------------------------------------------------------------------------- analyze()


def test_analyze_counts() -> None:
    commits = [
        mk(23, "fix: crash"),  # late, fix
        mk(2, "oops"),  # late, fix
        mk(9, "feat: x"),
        mk(7, "feat: y", day=SATURDAY),  # early, weekend
    ]
    r = analyze(commits, repo="demo")
    assert r.total == 4
    assert r.late_night == 2
    assert r.fix == 2
    assert r.weekend == 1
    assert r.early_bird == 1
    assert r.late_night_pct == 50.0
    assert r.fix_pct == 50.0
    assert r.last_oops == "fix: crash"  # newest-first input, so the first match is the latest
    assert r.mood_key == "firefighter"
    assert r.hours[23] == 1 and r.hours[2] == 1 and sum(r.hours) == 4
    assert r.weekdays[0] == 3 and r.weekdays[5] == 1


def test_analyze_busiest_hour_and_weekday_ties_pick_earliest() -> None:
    r = analyze([mk(15), mk(10), mk(10, day=SATURDAY), mk(15, day=SATURDAY)])
    assert r.busiest_hour == 10
    assert r.busiest_weekday == 0  # Monday ties with Saturday


def test_analyze_date_range() -> None:
    commits = [mk(10, day=9), mk(10, day=7), mk(10, day=5)]
    r = analyze(commits)
    assert (r.first_date, r.last_date) == ("2026-01-05", "2026-01-09")


def test_analyze_empty() -> None:
    r = analyze([], repo="x")
    assert r.total == 0
    assert r.mood_key == "blank"
    assert r.busiest_hour is None and r.busiest_weekday is None
    assert r.late_night_pct == 0.0
    render.render_dashboard(r)  # must not raise


def test_to_dict_is_json_serialisable() -> None:
    r = analyze([mk(23, "fix it"), mk(10)], repo="demo")
    data = json.loads(json.dumps(r.to_dict()))
    assert data["repo"] == "demo"
    assert data["commits_analyzed"] == 2
    assert data["late_night"] == {"count": 1, "percent": 50.0}
    assert data["busiest_weekday"] == "Monday"
    assert len(data["commits_by_hour"]) == 24
    assert list(data["commits_by_weekday"]) == list(analyzer.WEEKDAY_NAMES)


# --------------------------------------------------------------------------- parsing


def test_parse_log_roundtrip_and_skips_garbage() -> None:
    sep, rec = "\x1f", "\x1e"
    good = f"{'b' * 40}{sep}Ada{sep}2026-01-05T23:30:00+02:00{sep}fix: thing{rec}\n"
    bad_date = f"{'c' * 40}{sep}Bob{sep}not-a-date{sep}hi{rec}\n"
    short = f"onlytwo{sep}fields{rec}\n"
    commits = parse_log(good + bad_date + short)
    assert len(commits) == 1
    c = commits[0]
    assert (c.author, c.subject, c.when.hour) == ("Ada", "fix: thing", 23)
    assert c.when.utcoffset() == timedelta(hours=2)


# --------------------------------------------------------------------------- rendering


def _lines(text: str) -> list[str]:
    return text.splitlines()


def test_render_box_is_perfectly_aligned() -> None:
    commits = [mk(h, "oops" if h % 3 == 0 else "feat", day=MONDAY + h % 7) for h in range(24)]
    text = render.render_dashboard(analyze(commits, repo="my-repo"))
    widths = {render.display_width(line) for line in _lines(text)}
    assert widths == {render.INNER_WIDTH + 2}


def test_render_ascii_mode_is_pure_ascii_and_aligned() -> None:
    text = render.render_dashboard(analyze(commit_dates(12), repo="ünï-repo"), ascii_only=True)
    # The repo name itself may be non-ASCII; everything *we* draw must be ASCII.
    drawn = text.replace("ünï-repo", "")
    assert drawn.isascii()
    assert {render.display_width(ln) for ln in _lines(text)} == {render.INNER_WIDTH + 2}


def test_render_contains_key_facts() -> None:
    text = render.render_dashboard(analyze([mk(23, "oops"), mk(23), mk(23), mk(10)], repo="demo"))
    assert "git-mood" in text and "demo" in text
    assert "Night Owl" in text
    assert "Late-night coding" in text and "Fix/oops commits" in text
    assert "Busiest hour   23:00" in text
    assert "Busiest day    Monday" in text
    assert 'Latest oops: "oops"' in text
    assert "pip install git-mood" in text


def test_render_without_oops_says_so() -> None:
    assert "No oops detected" in render.render_dashboard(analyze(commit_dates(5)))


def test_render_color_toggle() -> None:
    report = analyze(commit_dates(5))
    assert "\x1b[" not in render.render_dashboard(report, color=False)
    colored = render.render_dashboard(report, color=True)
    assert "\x1b[" in colored
    # Colors must not break alignment.
    assert {render.display_width(ln) for ln in _lines(colored)} == {render.INNER_WIDTH + 2}


def test_render_survives_hostile_commit_message() -> None:
    evil = "fix \x1b[2J\x1b]0;pwned\x07 ‮gnp.exe " + "A" * 200
    text = render.render_dashboard(analyze([mk(10, evil)], repo="r\x1b[31m"))
    assert "\x1b" not in text and "\x07" not in text and "‮" not in text
    assert {render.display_width(ln) for ln in _lines(text)} == {render.INNER_WIDTH + 2}


def test_render_handles_huge_counts_and_long_repo_name() -> None:
    commits = [mk(h % 24, "fix") for h in range(1500)]
    text = render.render_dashboard(analyze(commits, repo="x" * 300))
    assert {render.display_width(ln) for ln in _lines(text)} == {render.INNER_WIDTH + 2}


def test_single_commit_uses_singular() -> None:
    text = render.render_dashboard(analyze([mk(10)]))
    assert "last 1 commit " in text
    assert "(1 commit)" in text


def test_sparkline_never_hides_nonzero_values() -> None:
    cells = render._spark([0, 1, 1000], render.UNICODE_THEME)
    assert cells[0] == render.UNICODE_THEME.zero
    assert cells[1] != render.UNICODE_THEME.zero
    assert cells[2] == render.UNICODE_THEME.ramp[-1]


def test_bar_never_hides_nonzero_values() -> None:
    bar = render._bar(0.001, 20, render.UNICODE_THEME)
    assert bar.startswith(render.UNICODE_THEME.full)
    assert len(bar) == 20
    assert render._bar(0, 20, render.UNICODE_THEME) == render.UNICODE_THEME.empty * 20
    assert render._bar(5, 20, render.UNICODE_THEME) == render.UNICODE_THEME.full * 20


def test_truncate_respects_wide_characters() -> None:
    out = render.truncate("🦉" * 10, 7)
    assert render.display_width(out) <= 7
    assert out.endswith("…")
    assert render.truncate("short", 20) == "short"


def test_markdown_is_fenced() -> None:
    md = render.render_markdown(analyze(commit_dates(3), repo="demo"))
    assert md.startswith("```text\n") and md.endswith("\n```")


# --------------------------------------------------------------------------- real git repos


def _git(repo: Path, *args: str, date: str | None = None) -> None:
    env = dict(os.environ)
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test User", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True, env=env,
    )  # fmt: skip


def _commit(repo: Path, message: str, date: str, author: str | None = None) -> None:
    extra = [f"--author={author}"] if author else []
    _git(repo, "commit", "--allow-empty", "-q", "-m", message, *extra, date=date)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "demo-repo"
    path.mkdir()
    _git(path, "init", "-q")
    # oldest -> newest
    _commit(path, "feat: first", "2026-01-05 09:00:00 +0000")
    _commit(path, "fix: second", "2026-01-05 23:30:00 +0200")  # author-local hour is 23
    _commit(path, "oops third", "2026-01-10 01:15:00 +0000")  # Saturday, 1am
    _commit(path, "feat: fourth", "2026-01-12 14:00:00 +0000")
    return path


@needs_git
def test_read_commits_newest_first(repo: Path) -> None:
    commits = read_commits(repo)
    assert [c.subject for c in commits] == [
        "feat: fourth",
        "oops third",
        "fix: second",
        "feat: first",
    ]


@needs_git
def test_read_commits_uses_author_local_hour(repo: Path) -> None:
    by_subject = {c.subject: c for c in read_commits(repo)}
    assert by_subject["fix: second"].when.hour == 23


@needs_git
def test_read_commits_respects_count(repo: Path) -> None:
    assert len(read_commits(repo, count=2)) == 2
    assert len(read_commits(repo, count=500)) == 4


@needs_git
def test_read_commits_rejects_bad_count(repo: Path) -> None:
    with pytest.raises(ValueError):
        read_commits(repo, count=0)


@needs_git
def test_read_commits_from_subdirectory(repo: Path) -> None:
    sub = repo / "a" / "b"
    sub.mkdir(parents=True)
    assert len(read_commits(sub)) == 4
    assert analyzer.find_repo_root(sub).name == "demo-repo"


@needs_git
def test_read_commits_filters_by_author(repo: Path) -> None:
    _commit(
        repo, "feat: from alice", "2026-01-13 10:00:00 +0000", author="Alice <alice@example.com>"
    )
    commits = read_commits(repo, author="alice")
    assert [c.subject for c in commits] == ["feat: from alice"]


@needs_git
def test_merge_commits_are_skipped(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "feat: on side", "2026-01-13 10:00:00 +0000")
    _git(repo, "checkout", "-q", "-")
    _git(
        repo, "merge", "--no-ff", "-q", "-m", "Merge side", "side", date="2026-01-14 10:00:00 +0000"
    )
    subjects = [c.subject for c in read_commits(repo)]
    assert "Merge side" not in subjects
    assert "feat: on side" in subjects


@needs_git
def test_not_a_repo(tmp_path: Path) -> None:
    with pytest.raises(NotAGitRepoError):
        read_commits(tmp_path)
    with pytest.raises(NotAGitRepoError):
        read_commits(tmp_path / "does-not-exist")


@needs_git
def test_empty_repo_returns_no_commits(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    assert read_commits(tmp_path) == []


def test_missing_git_binary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # an empty dir: no git
    with pytest.raises(analyzer.GitNotFoundError):
        analyzer.find_repo_root(tmp_path)


# --------------------------------------------------------------------------- CLI


@needs_git
def test_cli_text_output(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(repo), "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert "demo-repo" in out
    assert "last 4 commits" in out
    assert "Late-night coding" in out
    assert "\x1b[" not in out


@needs_git
def test_cli_ascii_flag(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(repo), "--ascii"]) == 0
    assert capsys.readouterr().out.replace("demo-repo", "").isascii()


@needs_git
def test_cli_json_output(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(repo), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["repo"] == "demo-repo"
    assert data["commits_analyzed"] == 4
    assert data["late_night"]["count"] == 2  # 23:30 (+0200) and 01:15
    assert data["fix_oops"]["count"] == 2
    assert data["weekend"]["count"] == 1


@needs_git
def test_cli_markdown_output(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(repo), "-f", "markdown"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("```text\n") and out.rstrip().endswith("```")


@needs_git
def test_cli_count_option(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(repo), "-n", "2", "-f", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["commits_analyzed"] == 2


@needs_git
def test_cli_defaults_to_current_directory(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    assert cli.main(["-f", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["repo"] == "demo-repo"


@needs_git
def test_cli_not_a_repo_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "git-mood: error:" in err and "not a git repository" in err


@needs_git
def test_cli_empty_repo_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _git(tmp_path, "init", "-q")
    assert cli.main([str(tmp_path)]) == 1
    assert "no commits" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["0", "-3", "abc"])
def test_cli_rejects_bad_count(bad: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["-n", bad])
    assert exc.value.code == 2
    assert "--count" in capsys.readouterr().err


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"git-mood {git_mood.__version__}"


def test_color_mode_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    assert cli._use_color("always") is True
    assert cli._use_color("never") is False
    monkeypatch.setenv("NO_COLOR", "1")
    assert cli._use_color("auto") is False
    assert cli._use_color("always") is True  # explicit flag beats NO_COLOR


def test_encodable_fallback_helper() -> None:
    assert cli._encodable("🦉", "utf-8")
    assert not cli._encodable("🦉", "ascii")
    assert not cli._encodable("🦉", "no-such-codec")
    assert cli._encodable("plain", None)


@needs_git
def test_cli_falls_back_to_ascii_on_limited_terminals(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_encodable", lambda text, enc: text.isascii())
    assert cli.main([str(repo), "--color", "never"]) == 0
    assert capsys.readouterr().out.replace("demo-repo", "").isascii()


@needs_git
def test_python_dash_m_entrypoint(repo: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "git_mood", str(repo), "-f", "json"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["commits_analyzed"] == 4


def test_public_api_exports() -> None:
    for name in git_mood.__all__:
        assert hasattr(git_mood, name), name
    assert issubclass(NotAGitRepoError, GitMoodError)
