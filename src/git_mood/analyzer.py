"""Read commits from a git repository and turn them into mood statistics."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_COUNT = 50

#: Commits authored from 22:00 up to (not including) 05:00 count as "late night".
LATE_NIGHT_START = 22
LATE_NIGHT_END = 5
#: Commits authored from 05:00 up to (not including) 09:00 count as "early bird".
EARLY_BIRD_START = 5
EARLY_BIRD_END = 9

WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_FIX_RE = re.compile(
    r"\b(?:fix(?:e[sd]|ing)?|bug(?:fix(?:es)?)?|hotfix|oops|whoops|typo|"
    r"revert(?:ed|s)?|wip|hmm+|ugh+|broke(?:n)?|forgot)\b",
    re.IGNORECASE,
)

_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"


# --------------------------------------------------------------------------- errors


class GitMoodError(Exception):
    """Base class for all expected git-mood failures."""


class GitNotFoundError(GitMoodError):
    """The ``git`` executable could not be found."""


class NotAGitRepoError(GitMoodError):
    """The given path is not inside a git repository."""


class GitCommandError(GitMoodError):
    """A git command failed for another reason."""


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class Commit:
    """A single commit, reduced to the fields we care about."""

    sha: str
    author: str
    when: datetime  # author date, in the author's own timezone
    subject: str


@dataclass(frozen=True)
class Mood:
    """A named mood with an emoji and a one-line tagline."""

    name: str
    emoji: str
    tagline: str


MOODS = {
    "blank": Mood("Blank Slate", "🌱", "Nothing here yet. Infinite potential."),
    "firefighter": Mood("Firefighter", "🔥", "Always putting out something. Bless your heart."),
    "night_owl": Mood("Night Owl", "🦉", "The best code is written after the world sleeps."),
    "weekend_warrior": Mood(
        "Weekend Warrior", "🏄", "Weekdays are for meetings. Weekends are for code."
    ),
    "early_bird": Mood("Early Bird", "🐦", "Coffee first, commits second, world domination third."),
    "zen": Mood("Zen Gardener", "🧘", "Calm hours, clean commits. Inner peace achieved."),
    "steady": Mood("Steady Eddie", "🐢", "Slow, steady, shipping. Nothing to see here."),
}


@dataclass(frozen=True)
class MoodReport:
    """Everything git-mood knows about a batch of commits."""

    repo: str
    total: int
    first_date: str | None
    last_date: str | None
    late_night: int
    early_bird: int
    weekend: int
    fix: int
    hours: tuple[int, ...]  # 24 buckets, commits per hour of day
    weekdays: tuple[int, ...]  # 7 buckets, Monday first
    busiest_hour: int | None
    busiest_weekday: int | None
    mood_key: str
    score: int
    last_oops: str | None

    @property
    def mood(self) -> Mood:
        return MOODS[self.mood_key]

    def _pct(self, n: int) -> float:
        return 100.0 * n / self.total if self.total else 0.0

    @property
    def late_night_pct(self) -> float:
        return self._pct(self.late_night)

    @property
    def early_bird_pct(self) -> float:
        return self._pct(self.early_bird)

    @property
    def weekend_pct(self) -> float:
        return self._pct(self.weekend)

    @property
    def fix_pct(self) -> float:
        return self._pct(self.fix)

    def to_dict(self) -> dict[str, Any]:
        """A JSON-friendly representation (used by ``--format json``)."""
        return {
            "repo": self.repo,
            "commits_analyzed": self.total,
            "first_commit_date": self.first_date,
            "last_commit_date": self.last_date,
            "mood": self.mood.name,
            "vibe_score": self.score,
            "late_night": {"count": self.late_night, "percent": round(self.late_night_pct, 1)},
            "early_bird": {"count": self.early_bird, "percent": round(self.early_bird_pct, 1)},
            "weekend": {"count": self.weekend, "percent": round(self.weekend_pct, 1)},
            "fix_oops": {"count": self.fix, "percent": round(self.fix_pct, 1)},
            "busiest_hour": self.busiest_hour,
            "busiest_weekday": (
                WEEKDAY_NAMES[self.busiest_weekday] if self.busiest_weekday is not None else None
            ),
            "commits_by_hour": list(self.hours),
            "commits_by_weekday": dict(zip(WEEKDAY_NAMES, self.weekdays)),
            "latest_oops": self.last_oops,
        }


# --------------------------------------------------------------------------- analysis


def is_fix_message(subject: str) -> bool:
    """Return True if a commit subject sounds like a fix, a revert or an "oops"."""
    return _FIX_RE.search(subject) is not None


def is_late_night(hour: int) -> bool:
    return hour >= LATE_NIGHT_START or hour < LATE_NIGHT_END


def is_early_bird(hour: int) -> bool:
    return EARLY_BIRD_START <= hour < EARLY_BIRD_END


def compute_score(fix_ratio: float, late_ratio: float, weekend_ratio: float) -> int:
    """A fully unscientific 0-100 "vibe score" (higher means calmer)."""
    raw = 100 - 60 * fix_ratio - 30 * late_ratio - 10 * weekend_ratio
    return max(0, min(100, round(raw)))


def pick_mood(fix_ratio: float, late_ratio: float, weekend_ratio: float, early_ratio: float) -> str:
    """Choose a mood key from the ratios (each in the range 0..1)."""
    if fix_ratio >= 0.40:
        return "firefighter"
    if late_ratio >= 0.35:
        return "night_owl"
    if weekend_ratio >= 0.40:
        return "weekend_warrior"
    if early_ratio >= 0.30:
        return "early_bird"
    if fix_ratio <= 0.10 and late_ratio <= 0.10:
        return "zen"
    return "steady"


def analyze(commits: Sequence[Commit], repo: str = "") -> MoodReport:
    """Compute a :class:`MoodReport`. ``commits`` must be ordered newest first."""
    total = len(commits)
    hours = [0] * 24
    weekdays = [0] * 7
    late = early = weekend = fix = 0
    last_oops: str | None = None

    for c in commits:
        hour = c.when.hour
        hours[hour] += 1
        weekdays[c.when.weekday()] += 1
        late += is_late_night(hour)
        early += is_early_bird(hour)
        weekend += c.when.weekday() >= 5
        if is_fix_message(c.subject):
            fix += 1
            if last_oops is None:
                last_oops = c.subject

    if total == 0:
        return MoodReport(
            repo=repo, total=0, first_date=None, last_date=None, late_night=0, early_bird=0,
            weekend=0, fix=0, hours=tuple(hours), weekdays=tuple(weekdays), busiest_hour=None,
            busiest_weekday=None, mood_key="blank", score=0, last_oops=None,
        )  # fmt: skip

    fix_r, late_r, wk_r, early_r = fix / total, late / total, weekend / total, early / total
    dates = sorted(c.when.date().isoformat() for c in commits)
    return MoodReport(
        repo=repo,
        total=total,
        first_date=dates[0],
        last_date=dates[-1],
        late_night=late,
        early_bird=early,
        weekend=weekend,
        fix=fix,
        hours=tuple(hours),
        weekdays=tuple(weekdays),
        # Ties go to the earliest hour / earliest weekday so output is deterministic.
        busiest_hour=max(range(24), key=lambda h: (hours[h], -h)),
        busiest_weekday=max(range(7), key=lambda d: (weekdays[d], -d)),
        mood_key=pick_mood(fix_r, late_r, wk_r, early_r),
        score=compute_score(fix_r, late_r, wk_r),
        last_oops=last_oops,
    )


# --------------------------------------------------------------------------- git access


def _run_git(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, LC_ALL="C")  # stable, parseable error messages
    try:
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitNotFoundError("the 'git' executable was not found on your PATH") from exc


def find_repo_root(path: str | os.PathLike[str] = ".") -> Path:
    """Return the top-level directory of the repository containing ``path``."""
    p = Path(path)
    if not p.is_dir():
        raise NotAGitRepoError(f"not a directory: {p}")
    proc = _run_git(["-C", str(p), "rev-parse", "--show-toplevel"])
    if proc.returncode != 0:
        raise NotAGitRepoError(f"not a git repository: {p}")
    return Path(proc.stdout.strip())


def parse_log(output: str) -> list[Commit]:
    """Parse the output of ``git log`` produced with our custom format."""
    commits: list[Commit] = []
    for record in output.split(_RECORD_SEP):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split(_FIELD_SEP, 3)
        if len(parts) != 4:
            continue
        sha, author, iso_date, subject = parts
        try:
            when = datetime.fromisoformat(iso_date)
        except ValueError:
            continue
        commits.append(Commit(sha=sha, author=author, when=when, subject=subject))
    return commits


def read_commits(
    path: str | os.PathLike[str] = ".",
    count: int = DEFAULT_COUNT,
    author: str | None = None,
) -> list[Commit]:
    """Read the last ``count`` non-merge commits (newest first) from the repo at ``path``."""
    if count < 1:
        raise ValueError("count must be at least 1")
    root = find_repo_root(path)
    args = [
        "-C", str(root), "log", "--no-merges", f"--max-count={count}",
        f"--format=%H{_FIELD_SEP}%an{_FIELD_SEP}%aI{_FIELD_SEP}%s{_RECORD_SEP}",
    ]  # fmt: skip
    if author:
        args.append(f"--author={author}")
    proc = _run_git(args)
    if proc.returncode != 0:
        if "does not have any commits yet" in proc.stderr:
            return []
        raise GitCommandError(proc.stderr.strip() or "git log failed")
    return parse_log(proc.stdout)
