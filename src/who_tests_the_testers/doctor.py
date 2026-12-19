"""`wttt doctor`: plain pass/fix checks before you scan.

Checks the things that most often trip people up — Python version,
config file, git (for --changed), and whether the path you point at
actually holds tests — and says exactly how to fix each problem.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigError, load_config
from .scanner import discover
from .tsconfig import find_tsconfig
from .version import __version__


@dataclass
class Check:
    ok: bool
    label: str
    detail: str
    fix: str | None = None


def run_doctor(path: str | Path = ".",
               config_file: str | None = None) -> list[Check]:
    checks: list[Check] = []
    root = Path(path)

    version = sys.version_info
    checks.append(Check(
        ok=version >= (3, 10),
        label=f"Python {version.major}.{version.minor}.{version.micro}",
        detail="wttt needs Python 3.10 or newer"
               + (" (3.11+ if you use a wttt.toml config)."
                  if version < (3, 11) else "."),
        fix=None if version >= (3, 10) else
        "Install Python 3.11+ from python.org, then reinstall wttt."))
    checks.append(Check(
        ok=True,
        label=f"Who Tests the Testers {__version__}",
        detail="Installed and running. No network calls, ever."))

    if not root.exists():
        checks.append(Check(
            ok=False,
            label=f"Path: {path}",
            detail="That path does not exist.",
            fix="Point wttt at the folder that holds your tests, "
                "e.g. `wttt doctor tests/` or `wttt scan tests/`."))
        return checks
    checks.append(Check(
        ok=True,
        label=f"Path: {path}",
        detail="Exists" + (" (a folder)." if root.is_dir()
                           else " (a single file).")))

    try:
        config = load_config(root, config_file)
        if config.source:
            detail = f"Loaded {config.source}."
            if config.fail_under is not None:
                detail += (f" Default CI gate: fail under "
                           f"{config.fail_under:g}.")
            if config.ignore:
                detail += f" Ignoring: {', '.join(config.ignore)}."
            checks.append(Check(True, "Config file", detail))
        else:
            checks.append(Check(
                True, "Config file",
                "No wttt.toml or .wttt.json found — using defaults. "
                "That is fine; add one only if you want ignore "
                "patterns or a default CI gate."))
    except ConfigError as exc:
        checks.append(Check(
            ok=False, label="Config file", detail=str(exc),
            fix="Fix the config file, or delete it to use defaults."))

    base = root if root.is_dir() else root.parent
    tsconfig = find_tsconfig(base)
    if tsconfig is not None:
        aliases = ", ".join(sorted(tsconfig.paths)) or "none"
        checks.append(Check(
            True, "TypeScript path aliases",
            f"Found {tsconfig.path.name} (baseUrl "
            f"{tsconfig.base_url}); aliases: {aliases}. "
            "Imports like @/helpers/... will resolve."))
    else:
        checks.append(Check(
            True, "TypeScript path aliases",
            "No tsconfig.json/jsconfig.json found nearby. Relative "
            "imports still resolve; @/... aliases need a tsconfig "
            "with compilerOptions.paths."))

    git = shutil.which("git")
    if git is None:
        checks.append(Check(
            ok=False, label="Git",
            detail="git was not found on PATH. Normal scans work "
                   "without it, but --changed / --changed-base need it.",
            fix="Install git from git-scm.com if you want diff mode."))
    else:
        try:
            proc = subprocess.run(
                [git, "-C", str(base), "rev-parse",
                 "--is-inside-work-tree"],
                capture_output=True, text=True, timeout=10)
            inside = proc.returncode == 0 \
                and proc.stdout.strip() == "true"
        except (OSError, subprocess.TimeoutExpired):
            inside = False
        checks.append(Check(
            ok=True, label="Git",
            detail="git is available and this folder is inside a "
                   "repository, so --changed diff mode will work."
                   if inside else
                   "git is available, but this folder is not inside a "
                   "git repository, so --changed will not work here. "
                   "Normal scans are unaffected."))

    try:
        config_for_discovery = load_config(root, config_file)
    except ConfigError:
        config_for_discovery = None
    test_files = discover(root, config_for_discovery)
    if test_files:
        checks.append(Check(
            True, "Test files",
            f"Found {len(test_files)} test file(s) here "
            "(Playwright *.spec.ts/js, Cypress *.cy.ts/js, "
            "Python test_*.py, Java *Test.java, C# *Tests.cs, "
            "Cucumber *.feature). Ready to scan: "
            f"`wttt scan {path}`."))
    else:
        checks.append(Check(
            ok=False, label="Test files",
            detail="No test files found here. I look for Playwright "
                   "specs (*.spec.ts / *.test.js), Cypress specs "
                   "(*.cy.ts / cypress/e2e/), Python tests "
                   "(test_*.py / *_test.py), Java tests (*Test.java / "
                   "*IT.java), C# tests (*Tests.cs) and Cucumber "
                   "features (*.feature).",
            fix="Point wttt at the folder that holds your tests, "
                "or check the config ignore patterns are not "
                "excluding everything."))
    return checks


def render_doctor(checks: list[Check]) -> str:
    lines = ["Who Tests the Testers — doctor", ""]
    for check in checks:
        mark = "✅" if check.ok else "❌"
        lines.append(f"{mark} {check.label} — {check.detail}")
        if not check.ok and check.fix:
            lines.append(f"   Fix: {check.fix}")
    lines.append("")
    if all(check.ok for check in checks):
        lines.append("All good. Your tests are green — now check "
                     "whether they would catch a bug: `wttt scan`.")
    else:
        bad = sum(1 for check in checks if not check.ok)
        lines.append(f"{bad} thing(s) to fix above. Everything else "
                     "looks fine.")
    return "\n".join(lines) + "\n"
