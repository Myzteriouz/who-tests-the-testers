"""`wttt` command-line interface.

One command to check your own suite:

    wttt scan tests/                 # plain-language trust report
    wttt scan tests/ --format html --out report.html
    wttt scan tests/ --fail-under 60 # CI gate: fail if score drops
    wttt flake report.json           # how flaky was that Playwright run?
    wttt checklist tests/            # "break it on purpose" checklist
    wttt scan tests/ --history .wttt-history.json   # track the trend
    wttt scan tests/ --changed --format pr-comment  # PR review comment
    wttt judge-kit                   # test your AI reviewer
    wttt dashboard --history .wttt-history.json --out dashboard.html
    wttt doctor tests/               # plain pass/fix setup checks
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .checklist import render_checklist
from .dashboard import DashboardError, load_history, render_dashboard
from .doctor import render_doctor, run_doctor
from .config import ConfigError, load_config
from .diff import DiffError, changed_test_files
from .flake import FlakeError, analyse_flake_file, render_flake_md
from .history import record_history
from .heal_audit import HealError, audit_from_dicts, load_heals_file
from .judge_eval import evaluate_judge
from .judge_kit import JudgeKitError, generate_judge_kit
from .mutation import MutationError, analyse_mutation_file
from .oracle import score_file
from .report import RENDERERS
from .scanner import scan_path
from .trust_routing import route_many, route_test


def _load_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _emit(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"Wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def _scan_or_error(args):
    """Shared scan setup. Returns (result, config) or (None, exit_code)."""
    root = Path(args.path)
    if not root.exists():
        print(f"Error: path not found: {args.path}", file=sys.stderr)
        return None, 2
    try:
        config = load_config(root, getattr(args, "config", None))
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return None, 2
    if getattr(args, "ignore", None):
        config.ignore = list(args.ignore)  # CLI flags win over config
    only_files = None
    scope = None
    if getattr(args, "changed", False) or getattr(args, "changed_base", None):
        base = getattr(args, "changed_base", None)
        try:
            only_files = changed_test_files(root, base)
        except DiffError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return None, 2
        scope = ("changed files only (git diff"
                 + (f" vs {base}" if base else "") + ")")
        if config.ignore:
            only_files = [p for p in only_files
                          if not config.ignored(p.name)]
        if not only_files:
            print("No changed test files found"
                  + (f" vs {base}" if base else "")
                  + ". Nothing to score in this change — run a full "
                    "scan without --changed to check the whole suite.",
                  file=sys.stderr)
            return None, 2
    result = scan_path(root, config, only_files=only_files, scope=scope)
    if not result.files:
        print("No test files found. I look for Playwright specs "
              "(*.spec.ts / *.spec.js / *.test.ts / *.test.js), Cypress "
              "specs (*.cy.ts / *.cy.js / cypress/e2e/), Python "
              "tests (test_*.py / *_test.py), Java tests (*Test.java / "
              "*Tests.java / *IT.java), C# tests (*Tests.cs) and "
              "Cucumber features (*.feature). Point me at the folder that "
              "holds your tests, e.g. `wttt scan tests/`.",
              file=sys.stderr)
        return None, 2
    if result.total_tests == 0:
        print(f"Found {len(result.files)} test file(s) but no tests inside "
              "them. Nothing to score yet.", file=sys.stderr)
        return None, 2
    return (result, config), None


def _cmd_scan(args) -> int:
    scanned, err = _scan_or_error(args)
    if err is not None:
        return err
    result, config = scanned
    if args.heals:
        try:
            result.heals = load_heals_file(args.heals)
        except HealError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
    if args.flake_report:
        try:
            result.flake = analyse_flake_file(args.flake_report)
        except FlakeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
    if args.mutation:
        try:
            result.mutation = analyse_mutation_file(
                args.mutation, config.risk_keywords)
        except MutationError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
    if args.history:
        result.history = record_history(args.history, result)
    _emit(RENDERERS[args.format](result), args.out)
    fail_under = args.fail_under if args.fail_under is not None \
        else config.fail_under
    if fail_under is not None and result.score < fail_under:
        print(f"Trust score {result.score:.0f}/100 ({result.band}) is below "
              f"the fail-under {fail_under:g} gate.",
              file=sys.stderr)
        return 1
    return 0


def _cmd_checklist(args) -> int:
    scanned, err = _scan_or_error(args)
    if err is not None:
        return err
    result, _config = scanned
    _emit(render_checklist(result, limit=args.limit), args.out)
    return 0


def _cmd_judge_kit(args) -> int:
    try:
        info = generate_judge_kit(args.out, force=args.force)
    except (JudgeKitError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote the judge kit to {info['dir']}/ "
          f"({info['broken']} deliberately bad tests + {info['good']} "
          "good controls).")
    print("Next: show your AI reviewer blind_items.json (not the "
          "answer key), fill in verdicts.json, then run:")
    print(f"  wttt judge-eval {info['dir']}/trap_set.json "
          f"{info['dir']}/verdicts.json")
    print("A reviewer that approves broken tests is a rubber stamp — "
          "watch the false accepts.")
    return 0


def _cmd_dashboard(args) -> int:
    try:
        entries = load_history(args.history)
    except DashboardError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    _emit(render_dashboard(entries, history_name=args.history), args.out)
    if not entries:
        print(f"No scans in {args.history} yet — the dashboard "
              "explains how to start the trend.", file=sys.stderr)
    return 0


def _cmd_doctor(args) -> int:
    checks = run_doctor(args.path, config_file=args.config)
    sys.stdout.write(render_doctor(checks))
    return 0 if all(check.ok for check in checks) else 1


def _cmd_flake(args) -> int:
    try:
        result = analyse_flake_file(args.report)
    except FlakeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        _emit(json.dumps(result, indent=2, ensure_ascii=False) + "\n", args.out)
    else:
        _emit(render_flake_md(result), args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wttt",
        description="Who Tests the Testers? Your tests are green — but are "
                    "they actually catching bugs?")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "scan", help="scan a test folder/file and get a trust report")
    p.add_argument("path", help="folder (or single file) with your tests")
    p.add_argument("--format",
                   choices=["md", "html", "json", "pr-comment", "sarif"],
                   default="md",
                   help="report format (default: md; pr-comment is a "
                        "compact Markdown comment for a pull request; "
                        "sarif feeds GitHub code scanning)")
    p.add_argument("--out", help="write the report to this file")
    p.add_argument("--fail-under", type=float, metavar="SCORE",
                   help="exit non-zero if the trust score is below SCORE "
                        "(CI gate; overrides config)")
    p.add_argument("--config", metavar="FILE",
                   help="config file (default: wttt.toml or .wttt.json "
                        "in the scanned folder)")
    p.add_argument("--ignore", action="append", metavar="GLOB",
                   help="ignore paths matching GLOB (repeatable; "
                        "overrides config ignore list)")
    p.add_argument("--history", metavar="FILE",
                   help="append this score to a history JSON file and "
                        "show the trend vs last scan")
    p.add_argument("--changed", action="store_true",
                   help="scan only test files changed in git "
                        "(staged, unstaged and untracked)")
    p.add_argument("--changed-base", metavar="REF",
                   help="scan only test files changed vs this git ref "
                        "(e.g. origin/main in a pull request)")
    p.add_argument("--heals", metavar="FILE",
                   help="heal records JSON: fold the heal masking "
                        "rate into the report")
    p.add_argument("--flake-report", metavar="FILE",
                   help="Playwright JSON report: fold the flake rate "
                        "into the report")
    p.add_argument("--mutation", metavar="FILE",
                   help="mutation report (Stryker stryker-report.json "
                        "or PIT mutations.xml): fold 'did the tests "
                        "catch deliberate bugs?' into the report")

    p = sub.add_parser(
        "checklist",
        help="plain-language 'break it on purpose' checklist for a suite")
    p.add_argument("path", help="folder (or single file) with your tests")
    p.add_argument("--out", help="write the checklist to this file")
    p.add_argument("--limit", type=int, default=8,
                   help="how many tests to include (default: 8)")
    p.add_argument("--config", metavar="FILE",
                   help="config file (default: wttt.toml or .wttt.json "
                        "in the scanned folder)")
    p.add_argument("--ignore", action="append", metavar="GLOB",
                   help="ignore paths matching GLOB (repeatable)")

    p = sub.add_parser(
        "dashboard",
        help="trend dashboard (HTML) from scan history: is the suite "
             "getting more trustworthy?")
    p.add_argument("--history", default=".wttt-history.json",
                   metavar="FILE",
                   help="history file written by scan --history "
                        "(default: .wttt-history.json)")
    p.add_argument("--out", help="write the dashboard to this file")

    p = sub.add_parser(
        "doctor",
        help="plain pass/fix checks: Python, config, git, test files")
    p.add_argument("path", nargs="?", default=".",
                   help="folder (or file) to check (default: .)")
    p.add_argument("--config", metavar="FILE",
                   help="config file to validate")

    p = sub.add_parser(
        "flake", help="how flaky was a Playwright run? (JSON reporter output)")
    p.add_argument("report", help="Playwright JSON report file")
    p.add_argument("--format", choices=["md", "json"], default="md")
    p.add_argument("--out", help="write the report to this file")

    p = sub.add_parser(
        "judge-kit",
        help="generate a 'test your AI reviewer' kit: deliberately "
             "bad tests with hidden ground truth")
    p.add_argument("--out", default="judge-kit", metavar="DIR",
                   help="folder to write the kit into (default: judge-kit)")
    p.add_argument("--force", action="store_true",
                   help="overwrite the folder even if it is not empty")

    p = sub.add_parser("score-oracle", help="score oracle strength of a Python test file")
    p.add_argument("file")

    p = sub.add_parser("heal-audit", help="audit heals from a JSON list of heal records")
    p.add_argument("json")

    p = sub.add_parser("judge-eval", help="score judge verdicts against a trap set")
    p.add_argument("trap")
    p.add_argument("verdicts")

    p = sub.add_parser("route", help="route tests from dimension scores JSON")
    p.add_argument("json")

    args = parser.parse_args(argv)

    if args.command == "scan":
        return _cmd_scan(args)
    if args.command == "checklist":
        return _cmd_checklist(args)
    if args.command == "dashboard":
        return _cmd_dashboard(args)
    if args.command == "doctor":
        return _cmd_doctor(args)
    if args.command == "flake":
        return _cmd_flake(args)
    if args.command == "judge-kit":
        return _cmd_judge_kit(args)
    try:
        if args.command == "score-oracle":
            result = score_file(args.file).to_dict()
        elif args.command == "heal-audit":
            data = _load_json(args.json)
            result = audit_from_dicts(data["records"] if isinstance(data, dict) else data)
        elif args.command == "judge-eval":
            trap = _load_json(args.trap)
            items = trap["items"] if isinstance(trap, dict) else trap
            result = evaluate_judge(items, _load_json(args.verdicts))
        elif args.command == "route":
            data = _load_json(args.json)
            result = route_many(data) if isinstance(data, list) else route_test(data)
        else:  # pragma: no cover
            parser.error("unknown command")
            return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
