"""Read a Playwright JSON report and say, in plain words, how flaky it is.

A flaky test fails, then passes on re-run with no code change. Green after
a retry is not the same as green. This counts those honestly.
"""
from __future__ import annotations

import json
from pathlib import Path


class FlakeError(ValueError):
    """Raised with a plain-language message when the report cannot be read."""


def _walk_specs(suites, prefix=""):
    for suite in suites or []:
        if not isinstance(suite, dict):
            continue
        title = suite.get("title") or ""
        here = f"{prefix} › {title}" if prefix and title else (title or prefix)
        for spec in suite.get("specs") or []:
            if isinstance(spec, dict):
                yield here, spec
        yield from _walk_specs(suite.get("suites"), here)


def analyse_flake(data) -> dict:
    if not isinstance(data, dict) or "suites" not in data:
        raise FlakeError(
            "This does not look like a Playwright JSON report (no 'suites' "
            "found). Generate one with: npx playwright test "
            "--reporter=json > report.json")
    tests = []
    for suite_title, spec in _walk_specs(data.get("suites")):
        file = spec.get("file") or suite_title or "(unknown file)"
        line = spec.get("line")
        for test in spec.get("tests") or []:
            if not isinstance(test, dict):
                continue
            results = [r for r in (test.get("results") or [])
                       if isinstance(r, dict)]
            statuses = [r.get("status") for r in results]
            retries = max([r.get("retry") or 0 for r in results] + [0])
            status = test.get("status") or ""
            final = statuses[-1] if statuses else status
            passed = final in ("passed", "expected")
            failed_first = any(s in ("failed", "timedOut", "interrupted")
                               for s in statuses[:-1])
            flaky = status == "flaky" or (passed and (retries > 0 or failed_first))
            skipped = status == "skipped" or final == "skipped"
            tests.append({
                "title": spec.get("title") or "(unnamed test)",
                "file": file, "line": line,
                "status": status or final or "unknown",
                "retries": retries, "flaky": bool(flaky and not skipped),
                "skipped": bool(skipped),
                "passed": bool(passed and not skipped),
            })
    if not tests:
        raise FlakeError(
            "No tests found in this report. Did the run actually execute any "
            "tests? Check the JSON file has suites with specs and results.")
    ran = [t for t in tests if not t["skipped"]]
    flaky = sorted((t for t in ran if t["flaky"]),
                   key=lambda t: (-t["retries"], t["file"], t["title"]))
    failed = [t for t in ran if not t["passed"]]
    rate = round(100.0 * len(flaky) / len(ran), 1) if ran else 0.0
    if not flaky:
        verdict = ("No flakiness spotted. Every test that passed did so "
                   "first time — green means green.")
    elif rate < 5:
        verdict = (f"A little flaky: {len(flaky)} of {len(ran)} tests only "
                   "passed after a re-run. Worth fixing before it grows — "
                   "flaky tests teach teams to ignore red builds.")
    elif rate < 15:
        verdict = (f"Noticeably flaky: {len(flaky)} of {len(ran)} tests "
                   "needed a re-run to pass. People will start re-running "
                   "instead of investigating, and real bugs will hide in "
                   "the noise.")
    else:
        verdict = (f"Seriously flaky: {len(flaky)} of {len(ran)} tests "
                   "passed only after re-runs. A green build here is close "
                   "to a coin flip. Fix the worst offenders below first, "
                   "and report 'passed after retry' separately from a "
                   "clean pass.")
    return {
        "total_tests": len(tests), "ran": len(ran),
        "skipped": len(tests) - len(ran),
        "passed": sum(1 for t in ran if t["passed"]),
        "failed": len(failed), "flaky": len(flaky),
        "flake_rate_percent": rate, "verdict": verdict,
        "flakiest": flaky[:10],
    }


def analyse_flake_file(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FlakeError(f"File not found: {path}")
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise FlakeError(
            f"Could not read {path} as JSON ({exc.msg} at line {exc.lineno}). "
            "Playwright writes this file with --reporter=json.") from exc
    return analyse_flake(data)


def render_flake_md(result: dict) -> str:
    lines = [
        "# Pass today, fail tomorrow?",
        "",
        f"**Flake rate: {result['flake_rate_percent']:.1f}%** — "
        f"{result['flaky']} of {result['ran']} tests only passed after a re-run "
        f"({result['passed']} passed, {result['failed']} failed, "
        f"{result['skipped']} skipped).",
        "",
        result["verdict"],
        "",
    ]
    if result["flakiest"]:
        lines += ["## Flakiest tests", ""]
        for t in result["flakiest"]:
            where = f"{t['file']}:{t['line']}" if t["line"] else t["file"]
            lines.append(f"- **{t['title']}** (`{where}`) — "
                         f"{t['retries']} retr{'y' if t['retries'] == 1 else 'ies'}")
        lines.append("")
    lines += ["A test that passes on the third try is not passing. It is "
              "guessing. Count these, show them separately from clean "
              "passes, and fix the worst first.",
              "",
              "*Generated by Who Tests the Testers — ankitmistri.com*", ""]
    return "\n".join(lines)
