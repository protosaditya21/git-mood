"""Command line interface for git-mood."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from git_mood import __version__
from git_mood.analyzer import DEFAULT_COUNT, GitMoodError, analyze, find_repo_root, read_commits
from git_mood.render import render_dashboard, render_markdown


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-mood",
        description="Scan recent git commits and print a fun ASCII dashboard of the repo's mood.",
    )
    parser.add_argument("path", nargs="?", default=".", help="path inside a git repo (default: .)")
    parser.add_argument(
        "-n", "--count", type=_positive_int, default=DEFAULT_COUNT, metavar="N",
        help=f"number of commits to analyze (default: {DEFAULT_COUNT})",
    )  # fmt: skip
    parser.add_argument(
        "-a", "--author", metavar="PATTERN",
        help="only analyze commits whose author matches PATTERN (passed to git log --author)",
    )  # fmt: skip
    parser.add_argument(
        "-f", "--format", choices=("text", "markdown", "json"), default="text",
        help="output format: text (default), markdown (fenced block for READMEs) or json",
    )  # fmt: skip
    parser.add_argument(
        "--ascii", action="store_true", help="use plain ASCII characters only (no emoji or boxes)"
    )
    parser.add_argument(
        "--color", choices=("auto", "always", "never"), default="auto",
        help="colorize text output (default: auto; honours NO_COLOR)",
    )  # fmt: skip
    parser.add_argument("-V", "--version", action="version", version=f"git-mood {__version__}")
    return parser


def _use_color(mode: str) -> bool:
    if mode == "always":
        return True
    if mode == "never" or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return sys.stdout.isatty()


def _encodable(text: str, encoding: str | None) -> bool:
    """Can ``text`` be written to a stream using ``encoding``?"""
    try:
        text.encode(encoding or "utf-8")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit code (0 ok, 1 no commits, 2 error)."""
    args = build_parser().parse_args(argv)

    try:
        root = find_repo_root(args.path)
        commits = read_commits(root, args.count, args.author)
    except GitMoodError as exc:
        print(f"git-mood: error: {exc}", file=sys.stderr)
        return 2

    if not commits:
        print("git-mood: no commits found to analyze.", file=sys.stderr)
        return 1

    report = analyze(commits, repo=root.name)

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        return 0

    ascii_only = args.ascii
    if args.format == "markdown":
        output = render_markdown(report, ascii_only=ascii_only)
        if not ascii_only and not _encodable(output, sys.stdout.encoding):
            output = render_markdown(report, ascii_only=True)
    else:
        color = _use_color(args.color)
        output = render_dashboard(report, ascii_only=ascii_only, color=color)
        if not ascii_only and not _encodable(output, sys.stdout.encoding):
            output = render_dashboard(report, ascii_only=True, color=color)
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
