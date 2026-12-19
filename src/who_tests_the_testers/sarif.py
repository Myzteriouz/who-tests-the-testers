"""SARIF 2.1.0 output, so GitHub code scanning can show findings
next to the code in a pull request.

Every scanner finding becomes one SARIF result with a rule, a plain
message and a file:line location. The trust score rides along in run
properties. Standard library only.
"""
from __future__ import annotations

import hashlib
import json

from .scanner import ScanResult
from .version import __version__

# rule id -> (short plain description, default level)
RULES: dict[str, tuple[str, str]] = {
    "no_assertions": (
        "Test checks nothing at all, so it passes even if the "
        "feature is broken", "error"),
    "weak_only": (
        "Test only checks that things exist, not that they worked",
        "warning"),
    "snapshot_only": (
        "Test only takes a snapshot/photo — a snapshot can "
        "photograph the bug and then guard it", "warning"),
    "mock_only": (
        "Test only checks the mock was called, not that the "
        "result was right", "warning"),
    "hard_sleep": (
        "Hard sleep makes tests slow and flaky; wait for the "
        "thing you actually need", "warning"),
    "only": (
        ".only left in: other tests in the file are silently "
        "skipped", "error"),
    "skipped": (
        "Skipped test protects nothing", "note"),
    "commented_assertion": (
        "Check is commented out, so it protects nothing", "warning"),
    "retries": (
        "Retries are configured: a test that passes on re-run is "
        "hiding flakiness", "note"),
    "heal_masking": (
        "Self-heal hid a real bug: the test healed and passed on "
        "a broken build", "error"),
    "flake_rate": (
        "Flake rate is high: green after retry is not green",
        "warning"),
    "no_then": (
        "Scenario never checks the outcome (no Then step), so it "
        "passes even if the feature does the wrong thing", "error"),
    "survived_mutant": (
        "A deliberate bug survived: the tests did not catch it, so "
        "a real bug like it could ship on a green build", "error"),
}


def _fingerprint(rule: str, path: str, line: int, message: str) -> str:
    raw = f"{rule}|{path}|{line}|{message}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def render_sarif(result: ScanResult) -> str:
    d = result.to_dict()
    results: list[dict] = []
    used_rules: set[str] = set()

    def add(rule: str, message: str, path: str, line: int) -> None:
        if rule not in RULES:
            rule = "weak_only"
        used_rules.add(rule)
        results.append({
            "ruleId": rule,
            "level": RULES[rule][1],
            "message": {"text": message},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": path},
                    "region": {"startLine": max(1, int(line or 1))},
                },
            }],
            "partialFingerprints": {
                "wttt/v1": _fingerprint(rule, path, line, message)},
        })

    for file_result in result.files:
        for finding in file_result.findings:
            add(finding.kind, finding.detail, file_result.path,
                finding.line)
    if result.heals and result.heals.get("masking"):
        for name in result.heals.get("masking_tests", []) or ["(suite)"]:
            add("heal_masking",
                f"{name} healed itself and passed on a broken build "
                f"(masking rate "
                f"{result.heals['masking_rate_percent']:.1f}%). "
                "Show every heal and have a human confirm healed "
                "locators on important flows.",
                str(name), 1)
    if result.flake and result.flake.get("flake_rate_percent", 0) >= 5:
        for flaky in result.flake.get("flakiest", [])[:10]:
            add("flake_rate",
                f"{flaky['title']} only passed after "
                f"{flaky['retries']} retries. Suite flake rate is "
                f"{result.flake['flake_rate_percent']:.1f}% — green "
                "after retry is not green.",
                flaky.get("file") or "(suite)", flaky.get("line") or 1)

    if result.mutation and result.mutation.get("survived_examples"):
        for example in result.mutation["survived_examples"][:20]:
            path, _, rest = example.partition(":")
            line = int(rest.split(" ", 1)[0]) \
                if rest.split(" ", 1)[0].isdigit() else 1
            add("survived_mutant",
                f"A deliberate bug survived at {example}: the tests "
                "did not catch it. Add a check of the exact result "
                "this code changes.",
                path or "(suite)", line)

    rules = [{
        "id": rule_id,
        "name": "".join(part.capitalize()
                        for part in rule_id.split("_")),
        "shortDescription": {"text": RULES[rule_id][0]},
        "fullDescription": {"text": RULES[rule_id][0]},
        "defaultConfiguration": {"level": RULES[rule_id][1]},
        "properties": {"tags": ["testing", "ai-generated-tests"]},
    } for rule_id in sorted(used_rules)]

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "Who Tests the Testers",
                    "informationUri": "https://ankitmistri.com",
                    "version": __version__,
                    "semanticVersion": __version__,
                    "rules": rules,
                },
            },
            "results": results,
            "properties": {
                "trustScore": d["score"],
                "band": d["band"],
                "bandMeaning": d["band_meaning"],
                "filesScanned": d["files_scanned"],
                "totalTests": d["total_tests"],
                "topFixes": [fix["title"] for fix in d["top_fixes"]],
            },
        }],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False) + "\n"
