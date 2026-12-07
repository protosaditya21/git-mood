# git-mood

**Repo health & commit vibe analyzer.** Scan your last 50 git commits and get a fun, shareable
ASCII dashboard of your project's *mood*: how much you code at night, how many commits are
"fix/oops" commits, and when you're most productive.

```text
╭────────────────────────────────────────────────────────────╮
│ git-mood · demo                                            │
│ last 50 commits · 2026-11-01 → 2026-11-28                  │
├────────────────────────────────────────────────────────────┤
│ MOOD  🦉 Night Owl                                         │
│       The best code is written after the world sleeps.     │
│ VIBE  █████████████░░░░░░░░░ 57/100                        │
├────────────────────────────────────────────────────────────┤
│ Late-night coding  ██████████████░░░░░░░░  62%  31/50      │
│ Fix/oops commits   ████████░░░░░░░░░░░░░░  36%  18/50      │
│ Weekend commits    ███████░░░░░░░░░░░░░░░  30%  15/50      │
│ Early-bird (5-9am) ░░░░░░░░░░░░░░░░░░░░░░   0%  0/50       │
├────────────────────────────────────────────────────────────┤
│ COMMITS BY HOUR                                            │
│ ▄▄▅▅▄▄▃▃············▂▂▄▄····▃▃▃▃▃▃········▄▄··██           │
│ 00          06          12          18        23           │
│ Busiest hour   23:00─23:59  (13 commits)                   │
│ Busiest day    Sunday  (8 commits)                         │
├────────────────────────────────────────────────────────────┤
│ Mon Tue Wed Thu Fri Sat Sun                                │
│  █   █   █   █   █   █   █                                 │
├────────────────────────────────────────────────────────────┤
│ Latest oops: "hmmm trying again"                           │
│ pip install git-mood                                       │
╰────────────────────────────────────────────────────────────╯
```

## Install

```bash
pip install git-mood
```

Requires Python 3.9+ and `git` on your `PATH`. There are **no other dependencies**.

## Usage

```bash
git-mood                    # analyze the repo in the current directory
git-mood path/to/repo       # ...or any directory inside a repo
git-mood -n 200             # look at the last 200 commits instead of 50
git-mood --author alice     # only commits whose author matches "alice"
git-mood --format markdown  # fenced code block, ready for a README or a post
git-mood --format json      # machine-readable stats
git-mood --ascii            # plain ASCII only (no emoji or box-drawing characters)
python -m git_mood          # same thing, without the console script
```

| Option | Description |
| --- | --- |
| `path` | Any path inside a git repository (default: `.`) |
| `-n, --count N` | Number of commits to analyze (default: 50) |
| `-a, --author PATTERN` | Passed to `git log --author` |
| `-f, --format {text,markdown,json}` | Output format (default: `text`) |
| `--ascii` | Use only ASCII characters |
| `--color {auto,always,never}` | Colorize text output; `auto` respects `NO_COLOR` and non-TTY pipes |
| `-V, --version` | Print the version |

**Exit codes:** `0` success, `1` the repository has no commits, `2` error (not a git repo, git
missing, bad arguments).

### Put it on your GitHub profile

```bash
git-mood --format markdown >> README.md
```

Paste the fenced block into your profile README, a gist, or a social post.

## What gets measured

| Stat | Definition |
| --- | --- |
| **Late-night coding** | Commits made between 22:00 and 04:59 |
| **Early-bird** | Commits made between 05:00 and 08:59 |
| **Weekend commits** | Commits made on Saturday or Sunday |
| **Fix/oops ratio** | Subjects containing words like `fix`, `bug`, `hotfix`, `oops`, `whoops`, `typo`, `revert`, `wip`, `hmm`, `ugh`, `broke`, `forgot` |
| **Busiest hour / day** | The hour of day and weekday with the most commits (ties go to the earliest) |
| **Vibe score** | `100 − 60·fix − 30·late-night − 10·weekend` (ratios 0-1), clamped to 0-100. Entirely unscientific |

Times use each commit's **author timezone**, so the hour is the local time at which the author
wrote it. Merge commits are skipped.

Moods are picked in this order: **Firefighter** (≥ 40% fix/oops), **Night Owl** (≥ 35% late
night), **Weekend Warrior** (≥ 40% weekend), **Early Bird** (≥ 30% early morning), **Zen
Gardener** (≤ 10% fix/oops and ≤ 10% late night), otherwise **Steady Eddie**.

## Use it as a library

```python
from git_mood import analyze, read_commits, render_dashboard

report = analyze(read_commits(".", count=50), repo="my-project")
print(report.mood.name, report.score, f"{report.late_night_pct:.0f}% late night")
print(render_dashboard(report))
print(report.to_dict())  # JSON-friendly
```

## Privacy and safety

git-mood runs `git log` locally and prints to your terminal. Nothing is sent anywhere. Commit
messages are treated as untrusted input: control characters (including terminal escape
sequences) are stripped before printing.

## Development

```bash
git clone https://github.com/protosaditya21/git-mood
cd git-mood
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest --cov        # tests (they create throwaway git repos in temp dirs)
ruff check . && ruff format --check .
mypy                # strict type checking
python -m build && twine check dist/*
```

### Releasing

1. Bump `__version__` in `src/git_mood/__init__.py` and add a `CHANGELOG.md` entry.
2. Create a GitHub release. The `publish.yml` workflow builds and uploads to PyPI using
   [trusted publishing](https://docs.pypi.org/trusted-publishers/), so no token is stored.

## License

MIT
