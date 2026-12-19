"""Mutation report import: did the tests catch deliberate bugs?

Mutation testing plants small deliberate bugs ("mutants") in the code
and checks whether the tests notice. A mutant that survives is a bug
your suite would happily ship. This module reads the two common
report formats and turns them into plain words:

- Stryker JSON (``stryker-report.json`` / mutation-testing-report
  schema): ``{"files": {"src/pay.ts": {"mutants": [{"status":
  "Killed"|"Survived"|"NoCoverage"|"Timeout"|..., "mutatorName": ...,
  "location": {"start": {"line": 12}}}]}}}``
- PIT XML (``mutations.xml``): ``<mutations><mutation status="KILLED"
  detected="true"><sourceFile>Pay.java</sourceFile>
  <mutatedClass>com.example.Pay</mutatedClass>
  <lineNumber>12</lineNumber><mutator>...</mutator></mutation>``

Standard library only. No network calls.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .config import DEFAULT_RISK_KEYWORDS


class MutationError(ValueError):
    """A mutation report we cannot read, explained plainly."""


_DETECTED = {"killed", "timeout", "timed_out"}
_UNDETECTED = {"survived", "nocoverage", "no_coverage"}


def _risk_matches(text: str, keywords: list[str]) -> list[str]:
    low = text.lower()
    return [kw for kw in keywords
            if re.search(r"\b" + re.escape(kw.lower()) + r"[a-z]*\b", low)]


def _summarise(tool: str, mutants: list[dict],
               risk_keywords: list[str]) -> dict:
    """mutants: [{file, line, status (lowercase), mutator}]"""
    caught = sum(1 for m in mutants if m["status"] in _DETECTED)
    survived = [m for m in mutants if m["status"] == "survived"]
    no_coverage = sum(1 for m in mutants
                      if m["status"] in ("nocoverage", "no_coverage"))
    total = caught + len(survived) + no_coverage
    score = round(100.0 * caught / total, 1) if total else 0.0
    risk_survived = [m for m in survived
                     if _risk_matches(m["file"], risk_keywords)]

    def label(m: dict) -> str:
        where = f"{m['file']}:{m['line']}" if m.get("line") else m["file"]
        return where + (f" ({m['mutator']})" if m.get("mutator") else "")

    if total == 0:
        verdict = ("The report has no mutants in it, so there is "
                   "nothing to judge yet.")
    elif not survived and not no_coverage:
        verdict = (f"Your tests caught all {total} deliberate bugs. "
                   "That is the smoke alarm actually going off — "
                   "green really means protected here.")
    elif score >= 80:
        verdict = (f"Your tests caught {caught} of {total} deliberate "
                   "bugs. Strong — now look at the survivors below; "
                   "each one is a bug that could ship quietly.")
    elif score >= 50:
        verdict = (f"Your tests caught {caught} of {total} deliberate "
                   "bugs. Half the planted bugs walked straight past "
                   "a green build, so coverage numbers are flattering "
                   "you. Fix the survivors in money/login/data code "
                   "first.")
    else:
        verdict = (f"Your tests caught only {caught} of {total} "
                   "deliberate bugs. Most planted bugs survive a green "
                   "build — the tests look busy but check very little "
                   "that matters.")
    if risk_survived:
        verdict += (f" ⚠️ {len(risk_survived)} survivor(s) sit in "
                    "money/login/data code — those need human eyes "
                    "first.")
    return {
        "tool": tool,
        "total": total,
        "caught": caught,
        "survived": len(survived),
        "no_coverage": no_coverage,
        "score_percent": score,
        "verdict": verdict,
        "survived_examples": [label(m) for m in survived[:10]],
        "risk_survived": [label(m) for m in risk_survived[:10]],
    }


def _parse_stryker(data: object, path: str) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise MutationError(
            f"{path} does not look like a Stryker mutation report "
            "(expected JSON with a \"files\" object). Point --mutation "
            "at stryker-report.json, or at PIT's mutations.xml.")
    mutants = []
    for file_name, info in sorted(data["files"].items()):
        if not isinstance(info, dict):
            continue
        for mutant in info.get("mutants") or []:
            if not isinstance(mutant, dict):
                continue
            status = str(mutant.get("status", "")).strip().lower()
            if status in ("ignored", "compileerror", "runtimeerror",
                          "pending"):
                continue
            location = mutant.get("location") or {}
            start = location.get("start") or {}
            mutants.append({
                "file": file_name,
                "line": start.get("line"),
                "status": status,
                "mutator": mutant.get("mutatorName") or "",
            })
    return mutants


def _parse_pit(text: str, path: str) -> list[dict]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise MutationError(
            f"{path} is not readable XML ({exc}). Point --mutation at "
            "PIT's mutations.xml or Stryker's stryker-report.json."
        ) from exc
    if root.tag.rsplit("}", 1)[-1] != "mutations":
        raise MutationError(
            f"{path} does not look like a PIT mutations.xml "
            "(expected a <mutations> root element).")
    mutants = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "mutation":
            continue
        status = (node.get("status") or "").strip().lower()
        if status in ("non_viable", "memory_error", "run_error"):
            continue

        def child_text(tag: str) -> str:
            for child in node:
                if child.tag.rsplit("}", 1)[-1] == tag:
                    return (child.text or "").strip()
            return ""

        source_file = child_text("sourceFile")
        mutated_class = child_text("mutatedClass")
        if mutated_class:
            package = mutated_class.rsplit(".", 1)[0] \
                if "." in mutated_class else ""
            file_name = (package.replace(".", "/") + "/" + source_file) \
                if package and source_file else source_file or mutated_class
        else:
            file_name = source_file or "(unknown file)"
        line_text = child_text("lineNumber")
        mutator = child_text("mutator").rsplit(".", 1)[-1]
        mutants.append({
            "file": file_name,
            "line": int(line_text) if line_text.isdigit() else None,
            "status": status,
            "mutator": mutator,
        })
    return mutants


def analyse_mutation_file(path: str | Path,
                          risk_keywords: list[str] | None = None) -> dict:
    """Read a Stryker JSON or PIT XML mutation report, plain summary."""
    keywords = risk_keywords or DEFAULT_RISK_KEYWORDS
    p = Path(path)
    if not p.is_file():
        raise MutationError(
            f"mutation report not found: {path}. Run your mutation "
            "tool first (Stryker writes stryker-report.json, PIT "
            "writes mutations.xml), then pass that file.")
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise MutationError(f"could not read {path}: {exc}") from exc
    stripped = text.lstrip()
    if stripped.startswith("<"):
        return _summarise("PIT", _parse_pit(text, str(path)), keywords)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MutationError(
            f"{path} is neither Stryker JSON nor PIT XML "
            f"({exc.msg} at line {exc.lineno}).") from exc
    return _summarise("Stryker", _parse_stryker(data, str(path)), keywords)
