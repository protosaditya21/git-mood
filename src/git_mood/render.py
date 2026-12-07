"""Turn a :class:`~git_mood.analyzer.MoodReport` into a shareable ASCII dashboard."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from git_mood.analyzer import WEEKDAY_NAMES, MoodReport

INNER_WIDTH = 60
LABEL_WIDTH = 19
BAR_WIDTH = 22

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

_STYLES = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "magenta": "35",
    "cyan": "36",
}


@dataclass(frozen=True)
class Theme:
    """The characters used to draw the dashboard."""

    top_left: str
    top_right: str
    bottom_left: str
    bottom_right: str
    horizontal: str
    vertical: str
    mid_left: str
    mid_right: str
    full: str
    empty: str
    zero: str  # sparkline cell for "no commits"
    ramp: str  # 7 sparkline levels, lowest first
    dot: str  # separator used in titles
    arrow: str
    ellipsis: str


UNICODE_THEME = Theme(
    "╭", "╮", "╰", "╯", "─", "│", "├", "┤", "█", "░", "·", "▂▃▄▅▆▇█", "·", "→", "…"
)
ASCII_THEME = Theme(
    "+", "+", "+", "+", "-", "|", "+", "+", "#", "-", ".", ":-=+*#%", "-", "->", "..."
)


# --------------------------------------------------------------------------- text helpers


def _char_width(ch: str) -> int:
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    """Terminal cell width of ``text`` (ignores ANSI colors, counts emoji as 2)."""
    return sum(_char_width(ch) for ch in _ANSI_RE.sub("", text))


def clean(text: str) -> str:
    """Make untrusted text (e.g. a commit message) safe to print on a terminal.

    Control characters such as ESC are replaced so a hostile commit message cannot inject
    terminal escape sequences.
    """
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def truncate(text: str, width: int, ellipsis: str = "…") -> str:
    """Shorten ``text`` so it fits in ``width`` terminal cells."""
    if display_width(text) <= width:
        return text
    budget = max(width - display_width(ellipsis), 0)
    out: list[str] = []
    used = 0
    for ch in text:
        w = _char_width(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    return "".join(out).rstrip() + ellipsis


def _paint(text: str, color: bool, *styles: str) -> str:
    if not color or not styles:
        return text
    codes = ";".join(_STYLES[s] for s in styles)
    return f"\x1b[{codes}m{text}\x1b[0m"


def _bar(fraction: float, width: int, theme: Theme) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = round(fraction * width)
    if fraction > 0 and filled == 0:
        filled = 1  # never hide a non-zero value
    return theme.full * filled + theme.empty * (width - filled)


def _spark(values: tuple[int, ...] | list[int], theme: Theme) -> list[str]:
    """One sparkline character per value."""
    peak = max(values) if values else 0
    cells = []
    for v in values:
        if v <= 0 or peak <= 0:
            cells.append(theme.zero)
        else:
            level = max(1, math.ceil(v / peak * len(theme.ramp)))
            cells.append(theme.ramp[level - 1])
    return cells


def _traffic_light(value: float, warn: float, bad: float) -> str:
    """Pick a color: green below ``warn``, yellow below ``bad``, red otherwise."""
    if value >= bad:
        return "red"
    if value >= warn:
        return "yellow"
    return "green"


# --------------------------------------------------------------------------- rendering


def render_dashboard(report: MoodReport, *, ascii_only: bool = False, color: bool = False) -> str:
    """Render the dashboard as a multi-line string (no trailing newline)."""
    theme = ASCII_THEME if ascii_only else UNICODE_THEME
    rows: list[str] = []

    def row(text: str = "") -> None:
        pad = INNER_WIDTH - display_width(text)
        rows.append(theme.vertical + text + " " * max(pad, 0) + theme.vertical)

    def rule() -> None:
        rows.append(theme.mid_left + theme.horizontal * INNER_WIDTH + theme.mid_right)

    def fit(text: str) -> str:
        return truncate(text, INNER_WIDTH - 2, theme.ellipsis)

    rows.append(theme.top_left + theme.horizontal * INNER_WIDTH + theme.top_right)
    title = fit(f"git-mood {theme.dot} {clean(report.repo) or 'repository'}")
    row(" " + _paint(title, color, "bold"))

    if report.total == 0:
        row(" " + _paint("no commits to analyze", color, "dim"))
    else:
        span = f"{report.first_date} {theme.arrow} {report.last_date}"
        noun = "commit" if report.total == 1 else "commits"
        row(" " + _paint(fit(f"last {report.total} {noun} {theme.dot} {span}"), color, "dim"))
    rule()

    # ---- mood + score
    mood = report.mood
    name = mood.name if ascii_only else f"{mood.emoji} {mood.name}"
    row(" " + _paint("MOOD ", color, "dim") + " " + _paint(name, color, "bold", "magenta"))
    row("       " + _paint(fit(mood.tagline), color, "dim"))
    score_color = "green" if report.score >= 70 else "yellow" if report.score >= 40 else "red"
    score_bar = _bar(report.score / 100, BAR_WIDTH, theme)
    row(" " + _paint("VIBE ", color, "dim") + " " + _paint(score_bar, color, score_color)
        + f" {report.score}/100")  # fmt: skip
    rule()

    # ---- ratios
    def metric(label: str, count: int, pct: float, warn: float, bad: float) -> None:
        shade = _traffic_light(pct, warn, bad)
        bar = _paint(_bar(pct / 100, BAR_WIDTH, theme), color, shade)
        row(f" {label:<{LABEL_WIDTH}}{bar} {pct:>3.0f}%  {count}/{report.total}")

    metric("Late-night coding", report.late_night, report.late_night_pct, 15, 35)
    metric("Fix/oops commits", report.fix, report.fix_pct, 20, 40)
    metric("Weekend commits", report.weekend, report.weekend_pct, 25, 40)
    metric("Early-bird (5-9am)", report.early_bird, report.early_bird_pct, 101, 101)
    rule()

    # ---- hours
    row(" " + _paint("COMMITS BY HOUR", color, "dim"))
    cells = _spark(report.hours, theme)
    row(" " + _paint("".join(c * 2 for c in cells), color, "cyan"))
    axis = [" "] * 48
    for hour in (0, 6, 12, 18, 23):
        for i, ch in enumerate(f"{hour:02d}"):
            axis[hour * 2 + i] = ch
    row(" " + _paint("".join(axis), color, "dim"))
    if report.busiest_hour is not None:
        h = report.busiest_hour
        n = report.hours[h]
        row(f" Busiest hour   {h:02d}:00{theme.horizontal}{h:02d}:59  ({n} {_plural(n)})")
    if report.busiest_weekday is not None:
        d = report.busiest_weekday
        n = report.weekdays[d]
        row(f" Busiest day    {WEEKDAY_NAMES[d]}  ({n} {_plural(n)})")
    rule()

    # ---- weekdays
    row(" " + _paint(" ".join(day[:3] for day in WEEKDAY_NAMES), color, "dim"))
    day_cells = _spark(report.weekdays, theme)
    row(" " + _paint(" ".join(f" {c} " for c in day_cells), color, "cyan"))
    rule()

    # ---- footer
    if report.last_oops:
        quote = truncate(clean(report.last_oops), INNER_WIDTH - 18, theme.ellipsis)
        row(f' Latest oops: "{quote}"')
    elif report.total:
        row(" No oops detected. Suspiciously clean.")
    row(" " + _paint("pip install git-mood", color, "dim"))
    rows.append(theme.bottom_left + theme.horizontal * INNER_WIDTH + theme.bottom_right)
    return "\n".join(rows)


def _plural(n: int) -> str:
    return "commit" if n == 1 else "commits"


def render_markdown(report: MoodReport, *, ascii_only: bool = False) -> str:
    """The plain dashboard wrapped in a fenced code block, ready for a README or a post."""
    return "```text\n" + render_dashboard(report, ascii_only=ascii_only) + "\n```"
