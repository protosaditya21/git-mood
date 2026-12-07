# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-07

### Added
- Initial release: `git-mood` CLI that analyzes the last 50 commits (configurable with `-n`).
- Stats: late-night %, fix/oops ratio, weekend %, early-bird %, commits by hour and weekday.
- A mood label and a 0-100 "vibe score".
- Output formats: ASCII dashboard (`text`), fenced `markdown`, and `json`.
- `--ascii`, `--color`, `--author` options; `python -m git_mood` entry point.
