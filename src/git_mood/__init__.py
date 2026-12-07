"""git-mood: a Repo Health & Commit Vibe Analyzer."""

from git_mood.analyzer import (
    Commit,
    GitCommandError,
    GitMoodError,
    GitNotFoundError,
    MoodReport,
    NotAGitRepoError,
    analyze,
    find_repo_root,
    is_fix_message,
    read_commits,
)
from git_mood.render import render_dashboard, render_markdown

__version__ = "0.1.0"

__all__ = [
    "Commit",
    "GitCommandError",
    "GitMoodError",
    "GitNotFoundError",
    "MoodReport",
    "NotAGitRepoError",
    "__version__",
    "analyze",
    "find_repo_root",
    "is_fix_message",
    "read_commits",
    "render_dashboard",
    "render_markdown",
]
