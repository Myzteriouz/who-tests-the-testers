"""Diff mode: scan only the test files that changed.

In a pull request you do not need the whole suite's score — you need to
know whether the tests in *this change* check anything real. This asks
git which files changed and hands the test files among them to the
scanner (helpers and imports still resolve against the whole tree).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .scanner import is_test_file


class DiffError(ValueError):
    """Plain-language error when changed files cannot be worked out."""


def _git(cwd: Path, *args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True, text=True, timeout=30)
    except FileNotFoundError as exc:
        raise DiffError(
            "git is not installed or not on PATH, so I cannot work out "
            "which files changed. Install git, or run a full scan "
            "without --changed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise DiffError("git took too long to list changed files. "
                        "Try a full scan without --changed.") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise DiffError(detail[0] if detail else "git command failed")
    return proc.stdout


def changed_test_files(root: Path, base: str | None = None) -> list[Path]:
    """Changed test files under root, per git.

    No base: staged + unstaged changes vs HEAD, plus untracked files
    (a brand-new spec in your working tree counts). With a base ref:
    everything that differs from that ref — e.g. `--changed-base
    origin/main` in a pull request.
    """
    start = root if root.is_dir() else root.parent
    try:
        toplevel = Path(_git(start, "rev-parse",
                             "--show-toplevel").strip())
    except DiffError as exc:
        raise DiffError(
            f"{root} is not inside a git repository, so --changed has "
            "nothing to compare against. Run it from your repo, or do "
            "a full scan without --changed.") from exc
    if base:
        try:
            names = _git(toplevel, "diff", "--name-only",
                         "--diff-filter=ACMRT", base)
        except DiffError as exc:
            raise DiffError(
                f"Could not diff against '{base}'. Check the ref exists "
                f"(branch, tag or commit). git said: {exc}") from exc
    else:
        names = _git(toplevel, "diff", "--name-only",
                     "--diff-filter=ACMRT", "HEAD")
        names += _git(toplevel, "ls-files", "--others",
                      "--exclude-standard")
    root_abs = (root if root.is_dir() else root.parent).resolve()
    found: list[Path] = []
    seen: set[str] = set()
    for line in names.splitlines():
        line = line.strip()
        if not line or line in seen:
            continue
        seen.add(line)
        path = toplevel / line
        if not path.is_file() or not is_test_file(path):
            continue
        try:
            path.resolve().relative_to(root_abs)
        except ValueError:
            continue  # changed, but outside the folder being scanned
        found.append(path)
    return sorted(found, key=lambda p: p.as_posix())
