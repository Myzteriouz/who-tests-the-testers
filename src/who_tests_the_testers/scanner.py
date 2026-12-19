"""Scan a test suite and score how much its green build can be trusted.

Plain idea: a test only protects you if it checks something real. This
module reads Playwright TypeScript/JavaScript specs and Python tests,
looks at what each test actually checks, and turns that into one clear
score (0-100) with a band: Fragile, Risky or Trustworthy.

Standard library only. No network calls. Deterministic ordering.
"""
from __future__ import annotations

import ast
import bisect
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import DEFAULT_RISK_KEYWORDS, Config
from .oracle import score_oracle
from .tsconfig import TsConfig, find_tsconfig

MAX_FILE_BYTES = 2_000_000  # cap reads so a huge file cannot stall a scan
SKIP_DIRS = {"node_modules", ".git", "dist", "build", "venv", ".venv",
             "__pycache__", ".next", "coverage", "test-results",
             "playwright-report", ".tox", ".mypy_cache",
             "target", "bin", "obj", ".gradle"}
TS_SUFFIXES = (".spec.ts", ".spec.js", ".test.ts", ".test.js",
               ".spec.mts", ".spec.mjs", ".test.mts", ".test.mjs",
               ".spec.tsx", ".spec.jsx", ".test.tsx", ".test.jsx")
CYPRESS_SUFFIXES = (".cy.ts", ".cy.js", ".cy.mts", ".cy.mjs",
                    ".cy.tsx", ".cy.jsx")

BANDS = ((75, "Trustworthy"), (40, "Risky"), (0, "Fragile"))
HELPER_TS_SUFFIXES = (".ts", ".js", ".mts", ".mjs", ".tsx", ".jsx")
# Calls that are never helpers, even if a same-named function exists.
_NON_HELPER_CALLS = {
    "test", "it", "describe", "expect", "beforeEach", "beforeAll",
    "afterEach", "afterAll", "if", "for", "while", "switch", "catch",
    "return", "require", "parseInt", "parseFloat", "String", "Number",
    "Boolean", "Array", "Object", "JSON", "Promise", "setTimeout",
    "setInterval", "print", "len", "range", "str", "int", "float",
    "list", "dict", "set", "tuple", "super", "isinstance", "getattr",
    # Cypress built-in commands (cy.get, cy.wait, ...): never helpers.
    # Custom commands (cy.loginAs) are not in this list, so they can
    # still earn helper credit.
    "get", "contains", "visit", "wait", "intercept", "request",
    "fixture", "session", "viewport", "reload", "go", "url", "title",
    "document", "window", "location", "hash", "focused", "root",
    "wrap", "task", "exec", "readFile", "writeFile", "screenshot",
    "pause", "debug", "log", "clock", "tick", "spy", "stub",
    "within", "each", "then", "should", "and", "click", "type",
    "select", "check", "uncheck", "trigger", "scrollIntoView",
    "find", "first", "last", "eq", "its", "invoke", "as", "alias",
}
BAND_MEANING = {
    "Fragile": "Green, but not safe. These tests can pass even when the "
               "product is broken, so a passing build does not mean much yet.",
    "Risky": "Mostly fine, with blind spots. There is real protection in "
             "places, but bugs can slip through the gaps below.",
    "Trustworthy": "Green means green. These tests check real results, so a "
                   "passing build is worth trusting. Keep it that way.",
}


def band_for(score: float, risky_min: float = 40.0,
             trustworthy_min: float = 75.0) -> str:
    if score >= trustworthy_min:
        return "Trustworthy"
    if score >= risky_min:
        return "Risky"
    return "Fragile"


def _risk_matches(text: str, keywords: list[str]) -> list[str]:
    """Risk keywords appearing as a word (payment, payments, auth...)."""
    low = text.lower()
    found = []
    for kw in keywords:
        if re.search(r"\b" + re.escape(kw.lower()) + r"[a-z]*\b", low) \
                and kw not in found:
            found.append(kw)
    return found


@dataclass
class Finding:
    kind: str
    line: int
    detail: str

    def to_dict(self) -> dict:
        return {"kind": self.kind, "line": self.line, "detail": self.detail}


@dataclass
class TestCase:
    name: str
    line: int
    assertions: int = 0
    strong: int = 0
    medium: int = 0
    weak: int = 0
    skipped: bool = False
    helper_assertions: int = 0  # checks credited via helper/page-object calls
    helper_calls: list[str] = field(default_factory=list)
    # Each credit: {name, source: "import"|"name", file, assertions}.
    # "import" = resolved through the test file's actual import;
    # "name" = fallback name match (import could not be resolved).
    helper_credits: list[dict] = field(default_factory=list)
    snapshot_assertions: int = 0   # toMatchSnapshot / toHaveScreenshot
    mock_assertions: int = 0       # toHaveBeenCalled and friends

    @property
    def score(self) -> float:
        if self.assertions == 0:
            return 0.0
        values = [100.0] * self.strong + [65.0] * self.medium + [20.0] * self.weak
        best = max(values)
        return 0.7 * best + 0.3 * (sum(values) / len(values))

    def to_dict(self) -> dict:
        return {"name": self.name, "line": self.line,
                "assertions": self.assertions, "strong": self.strong,
                "medium": self.medium, "weak": self.weak,
                "helper_assertions": self.helper_assertions,
                "helper_calls": list(self.helper_calls),
                "helper_credits": [dict(c) for c in self.helper_credits],
                "snapshot_assertions": self.snapshot_assertions,
                "mock_assertions": self.mock_assertions,
                "skipped": self.skipped, "score": round(self.score, 1)}


@dataclass
class FileResult:
    path: str
    language: str
    framework: str = "Playwright"   # Playwright | Cypress | Python
    tests: list[TestCase] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    hard_sleeps: int = 0
    skipped: int = 0
    only_count: int = 0
    commented_assertions: int = 0
    error: str | None = None
    risk_keywords: list[str] = field(default_factory=list)

    @property
    def assertions(self) -> int:
        return sum(t.assertions for t in self.tests)

    @property
    def strong(self) -> int:
        return sum(t.strong for t in self.tests)

    @property
    def medium(self) -> int:
        return sum(t.medium for t in self.tests)

    @property
    def weak(self) -> int:
        return sum(t.weak for t in self.tests)

    @property
    def helper_assertions(self) -> int:
        return sum(t.helper_assertions for t in self.tests)

    @property
    def snapshot_assertions(self) -> int:
        return sum(t.snapshot_assertions for t in self.tests)

    @property
    def mock_assertions(self) -> int:
        return sum(t.mock_assertions for t in self.tests)

    @property
    def score(self) -> float | None:
        active = [t for t in self.tests if not t.skipped]
        if not active:
            return None
        return sum(t.score for t in active) / len(active)

    def to_dict(self) -> dict:
        return {
            "path": self.path, "language": self.language,
            "framework": self.framework,
            "score": None if self.score is None else round(self.score, 1),
            "tests": len(self.tests), "assertions": self.assertions,
            "strong": self.strong, "medium": self.medium, "weak": self.weak,
            "hard_sleeps": self.hard_sleeps, "skipped": self.skipped,
            "only": self.only_count,
            "commented_assertions": self.commented_assertions,
            "helper_assertions": self.helper_assertions,
            "snapshot_assertions": self.snapshot_assertions,
            "mock_assertions": self.mock_assertions,
            "risk_keywords": list(self.risk_keywords),
            "error": self.error,
            "test_cases": [t.to_dict() for t in self.tests],
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class ScanResult:
    root: str
    files: list[FileResult] = field(default_factory=list)
    risky_min: float = 40.0
    trustworthy_min: float = 75.0
    history: dict | None = None
    scope: str | None = None       # e.g. "changed files only (git diff)"
    heals: dict | None = None      # heal-audit summary folded into report
    flake: dict | None = None      # flake summary folded into report
    mutation: dict | None = None   # mutation summary folded into report

    @property
    def total_tests(self) -> int:
        return sum(len(f.tests) for f in self.files)

    @property
    def active_tests(self) -> int:
        return sum(1 for f in self.files for t in f.tests if not t.skipped)

    @property
    def score(self) -> float:
        active = [t for f in self.files for t in f.tests if not t.skipped]
        if not active:
            return 0.0
        base = sum(t.score for t in active) / len(active)
        sleeps = sum(f.hard_sleeps for f in self.files)
        skipped = sum(f.skipped for f in self.files)
        onlys = sum(f.only_count for f in self.files)
        commented = sum(f.commented_assertions for f in self.files)
        penalty = min(10.0, 2.0 * sleeps)
        if self.total_tests:
            penalty += 10.0 * skipped / self.total_tests
        penalty += min(10.0, 5.0 * onlys)
        penalty += min(5.0, 1.0 * commented)
        return max(0.0, min(100.0, base - penalty))

    @property
    def band(self) -> str:
        return band_for(self.score, self.risky_min, self.trustworthy_min)

    @property
    def helper_assertions(self) -> int:
        return sum(f.helper_assertions for f in self.files)

    def risk_areas(self) -> list[dict]:
        """Files touching money/login/data: these need human eyes,
        however green they look."""
        out = []
        for f in self.files:
            if f.risk_keywords:
                out.append({
                    "path": f.path,
                    "keywords": list(f.risk_keywords),
                    "score": None if f.score is None else round(f.score, 1),
                    "tests": [t.name for t in f.tests if not t.skipped][:5],
                })
        return out

    def top_fixes(self, limit: int = 5) -> list[dict]:
        fixes: list[dict] = []

        def examples(pred, cap=3):
            out = []
            for f in self.files:
                for t in f.tests:
                    if pred(t):
                        out.append(f"{f.path}:{t.line}")
                        if len(out) >= cap:
                            return out
            return out

        def finding_examples(kind, cap=3):
            out = []
            for f in self.files:
                for fd in f.findings:
                    if fd.kind == kind:
                        out.append(f"{f.path}:{fd.line}")
                        if len(out) >= cap:
                            return out
            return out

        # Heal masking / flakiness outrank static gaps: they mean green
        # builds are actively lying right now, not just in theory.
        if self.heals and self.heals.get("masking", 0):
            n = self.heals["masking"]
            fixes.append({
                "title": f"{n} self-heal(s) hid a real bug",
                "detail": "These tests healed themselves and still passed "
                          "on a broken build — the heal masked the "
                          "regression. Show every heal in the report and "
                          "have a human confirm healed locators on "
                          "important flows before merging.",
                "examples": list(self.heals.get("masking_tests", []))[:3]})
        if self.mutation and (self.mutation.get("risk_survived")
                              or self.mutation.get("score_percent", 100) < 60):
            mut = self.mutation
            fixes.append({
                "title": f"{mut['survived']} deliberate bug(s) survived "
                         "— the tests did not catch them",
                "detail": f"Mutation testing planted {mut['total']} "
                          f"small bugs and the suite caught "
                          f"{mut['caught']} ({mut['score_percent']:.0f}%). "
                          "Every survivor is a real bug that could ship "
                          "on a green build. Start with survivors in "
                          "money/login/data code, and add a check of the "
                          "exact result they change.",
                "examples": (list(mut.get("risk_survived", []))
                             or list(mut.get("survived_examples", [])))[:3]})
        if self.flake and self.flake.get("flake_rate_percent", 0) >= 5:
            rate = self.flake["flake_rate_percent"]
            fixes.append({
                "title": f"Flake rate is {rate:.1f}% — green after retry "
                         "is not green",
                "detail": "Tests that pass only after a re-run teach the "
                          "team to ignore red builds, and real bugs hide "
                          "in the noise. Report 'passed after retry' "
                          "separately and fix the flakiest tests first.",
                "examples": [f"{t['file']}:{t['line']}" if t.get("line")
                             else t["file"]
                             for t in self.flake.get("flakiest", [])[:3]]})
        zero = [t for f in self.files for t in f.tests
                if not t.skipped and t.assertions == 0]
        if zero:
            fixes.append({
                "title": f"{len(zero)} test(s) check nothing at all",
                "detail": "They run steps but never check the result, so they "
                          "pass even if the feature is broken. Add at least "
                          "one check of a real result (a value, a message, "
                          "a saved record).",
                "examples": examples(lambda t: not t.skipped and t.assertions == 0)})
        no_then = [(f, fd) for f in self.files for fd in f.findings
                   if fd.kind == "no_then"]
        if no_then:
            fixes.append({
                "title": f"{len(no_then)} scenario(s) never check "
                         "the outcome",
                "detail": "These BDD scenarios set things up and click "
                          "around, but have no Then step — so nothing "
                          "says what 'correct' looks like. They pass "
                          "even if the feature does the wrong thing. "
                          "Add a Then that checks a real result: this "
                          "amount, this message, this record.",
                "examples": [f"{f.path}:{fd.line}"
                             for f, fd in no_then[:3]]})
        weak_only = [t for f in self.files for t in f.tests
                     if not t.skipped and t.assertions and t.strong == 0 and t.medium == 0]
        if weak_only:
            fixes.append({
                "title": f"{len(weak_only)} test(s) only check that things exist",
                "detail": "\"Button is visible\" is not the same as \"it worked\". "
                          "Check the actual result too: the amount, the "
                          "confirmation text, the final URL.",
                "examples": examples(lambda t: not t.skipped and t.assertions
                                     and t.strong == 0 and t.medium == 0)})
        snapshot_only = [t for f in self.files for t in f.tests
                         if not t.skipped and t.snapshot_assertions
                         and t.snapshot_assertions >= t.assertions]
        if snapshot_only:
            fixes.append({
                "title": f"{len(snapshot_only)} test(s) only take a "
                         "snapshot/photo",
                "detail": "A snapshot can photograph the bug and then "
                          "guard it forever: once the broken screen is "
                          "saved as 'correct', the test passes on the "
                          "bug. Add a check of a real result too — the "
                          "amount, the message, the saved record — and "
                          "review snapshot updates like code.",
                "examples": examples(
                    lambda t: not t.skipped and t.snapshot_assertions
                    and t.snapshot_assertions >= t.assertions)})
        mock_only = [t for f in self.files for t in f.tests
                     if not t.skipped and t.mock_assertions
                     and t.mock_assertions >= t.assertions]
        if mock_only:
            fixes.append({
                "title": f"{len(mock_only)} test(s) only check the mock "
                         "was called",
                "detail": "Checking that a fake was called proves the "
                          "code talked to the fake — not that the user "
                          "got the right result. Keep the mock check if "
                          "it helps, but also check the outcome: what "
                          "was saved, shown or charged.",
                "examples": examples(
                    lambda t: not t.skipped and t.mock_assertions
                    and t.mock_assertions >= t.assertions)})
        sleeps = sum(f.hard_sleeps for f in self.files)
        if sleeps:
            fixes.append({
                "title": f"{sleeps} hard sleep(s) (waitForTimeout / "
                         "cy.wait / time.sleep)",
                "detail": "Fixed sleeps make tests slow and flaky: too short on "
                          "a busy machine, wasted time on a fast one. Wait "
                          "for the thing you actually need instead.",
                "examples": finding_examples("hard_sleep")})
        onlys = sum(f.only_count for f in self.files)
        if onlys:
            fixes.append({
                "title": f"{onlys} test(s) left with .only",
                "detail": "A leftover .only quietly skips every other test in "
                          "the file. The build looks green because most tests "
                          "never ran. Remove it.",
                "examples": finding_examples("only")})
        skipped = sum(f.skipped for f in self.files)
        if skipped:
            fixes.append({
                "title": f"{skipped} skipped test(s)",
                "detail": "Skipped tests protect nothing. Fix them, or delete "
                          "them so the gap is honest and visible.",
                "examples": finding_examples("skipped")})
        commented = sum(f.commented_assertions for f in self.files)
        if commented:
            fixes.append({
                "title": f"{commented} check(s) commented out",
                "detail": "A commented-out check is a check that stopped "
                          "protecting you. Restore it or remove the test.",
                "examples": finding_examples("commented_assertion")})
        total_assert = sum(f.assertions for f in self.files)
        strong = sum(f.strong for f in self.files)
        if total_assert and strong / total_assert < 0.3 and len(fixes) < limit:
            fixes.append({
                "title": "Few checks pin down an exact expected result",
                "detail": "Most checks would still pass if the numbers or text "
                          "changed. Prefer exact values: this amount, this "
                          "message, this URL.",
                "examples": []})
        if not fixes:
            fixes.append({
                "title": "No big gaps found — now break something on purpose",
                "detail": "Change a price, break a calculation, remove a "
                          "validation, then run the suite. If it stays green, "
                          "the tests were not protecting you. Like testing a "
                          "smoke alarm with a match.",
                "examples": []})
        return fixes[:limit]

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "score": round(self.score, 1),
            "band": self.band,
            "band_meaning": BAND_MEANING[self.band],
            "files_scanned": len(self.files),
            "total_tests": self.total_tests,
            "active_tests": self.active_tests,
            "assertions": sum(f.assertions for f in self.files),
            "strong": sum(f.strong for f in self.files),
            "medium": sum(f.medium for f in self.files),
            "weak": sum(f.weak for f in self.files),
            "hard_sleeps": sum(f.hard_sleeps for f in self.files),
            "snapshot_assertions": sum(f.snapshot_assertions
                                       for f in self.files),
            "mock_assertions": sum(f.mock_assertions
                                   for f in self.files),
            "skipped": sum(f.skipped for f in self.files),
            "helper_assertions": self.helper_assertions,
            "bands": {"risky_min": self.risky_min,
                      "trustworthy_min": self.trustworthy_min},
            "risk_areas": self.risk_areas(),
            "history": self.history,
            "scope": self.scope,
            "heals": self.heals,
            "flake": self.flake,
            "mutation": self.mutation,
            "top_fixes": self.top_fixes(),
            "files": [f.to_dict() for f in self.files],
        }


# ---------------------------------------------------------------- discovery

def is_test_file(path: Path) -> str | None:
    name = path.name.lower()
    if name.endswith(TS_SUFFIXES + CYPRESS_SUFFIXES):
        return "typescript" if ".ts" in name else "javascript"
    parts = [part.lower() for part in path.parts]
    if name.endswith(HELPER_TS_SUFFIXES) and "cypress" in parts \
            and any(part in ("e2e", "integration") for part in parts) \
            and "support" not in parts and not name.endswith(".d.ts"):
        return "typescript" if ".ts" in name else "javascript"
    if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
        return "python"
    if name.endswith(".java") and (name.endswith("test.java")
                                   or name.endswith("tests.java")
                                   or path.name.endswith("IT.java")):
        return "java"
    if name.endswith(".cs") and (name.endswith("tests.cs")
                                 or name.endswith("test.cs")):
        return "csharp"
    if name.endswith(".feature"):
        return "gherkin"
    return None


def framework_for(path: Path, source: str | None = None) -> str:
    """Framework label — from the path, then the code."""
    if path.suffix == ".py":
        return "Python"
    if path.suffix == ".java":
        return "Java"
    if path.suffix == ".cs":
        return "C#"
    if path.suffix == ".feature":
        return "Cucumber"
    name = path.name.lower()
    parts = [part.lower() for part in path.parts]
    if name.endswith(CYPRESS_SUFFIXES) or (
            "cypress" in parts
            and any(part in ("e2e", "integration") for part in parts)):
        return "Cypress"
    if source and "@playwright/test" not in source \
            and re.search(r"\bcy\s*\.\s*\w+\s*\(", source):
        return "Cypress"
    return "Playwright"


def _walk_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS
                             and not d.startswith("."))
        for fn in sorted(filenames):
            yield Path(dirpath) / fn


def discover(root: Path, config: Config | None = None) -> list[Path]:
    if root.is_file():
        return [root]
    found = []
    for p in _walk_files(root):
        if not is_test_file(p):
            continue
        if config and config.ignored(p.relative_to(root).as_posix()):
            continue
        found.append(p)
    return sorted(found, key=lambda p: p.as_posix())


def is_helper_file(path: Path) -> str | None:
    """Non-test source file that might hold page objects / helpers."""
    if is_test_file(path):
        return None
    name = path.name.lower()
    if name.endswith(HELPER_TS_SUFFIXES) and not name.endswith(".d.ts"):
        return "typescript" if ".ts" in name else "javascript"
    if name.endswith(".py"):
        return "python"
    if name.endswith(".java"):
        return "java"
    if name.endswith(".cs"):
        return "csharp"
    return None


def discover_helpers(root: Path, config: Config | None = None) -> list[Path]:
    """Helper candidates: whole tree for a folder scan, siblings for a
    single-file scan (so `wttt scan login.spec.ts` still finds its
    page object next door, without walking the world)."""
    if root.is_file():
        candidates = [p for p in sorted(root.parent.iterdir())
                      if p.is_file()]
        base = root.parent
    else:
        candidates = list(_walk_files(root))
        base = root
    found = []
    for p in candidates:
        if not is_helper_file(p) and not is_test_file(p):
            continue
        try:
            rel = p.relative_to(base).as_posix()
        except ValueError:
            rel = p.name
        if config and config.ignored(rel):
            continue
        found.append(p)
    return sorted(found, key=lambda p: p.as_posix())[:5000]


def _read(path: Path) -> str:
    with open(path, "rb") as fh:
        raw = fh.read(MAX_FILE_BYTES)
    if b"\x00" in raw[:8192]:
        raise ValueError("looks like a binary file, skipped")
    # utf-8-sig strips a BOM; normalise CRLF so line maths is simple.
    return raw.decode("utf-8-sig", errors="replace") \
        .replace("\r\n", "\n").replace("\r", "\n")


# ------------------------------------------------------------- TS/JS scanner

_STRONG = {"toBe", "toEqual", "toStrictEqual", "toContainText", "toHaveText",
           "toHaveValue", "toHaveURL", "toContain", "toMatch", "toHaveTitle",
           "toHaveAttribute", "toBeCloseTo", "toThrow",
           "toHaveValues", "toBeGreaterThanOrEqual",
           # Chai-style (Cypress): expect(x).to.equal(y)
           "equal", "equals", "include", "includes", "match", "throw"}
_MEDIUM = {"toHaveCount", "toHaveClass", "toBeChecked", "toBeHidden",
           "toBeGreaterThan", "toBeLessThan", "toBeLessThanOrEqual",
           "toHaveCSS", "toHaveJSProperty", "toHaveId", "toBeNull",
           "toHaveLength", "toBeInstanceOf"}
_WEAK = {"toBeVisible", "toBeEnabled", "toBeDisabled", "toBeTruthy",
         "toBeDefined", "toBeUndefined", "toBeAttached", "toBeFocused",
         "toBeEditable", "toBeEmpty", "toBeFalsy", "toBeNaN",
         "true", "false", "exist", "exists"}
# Snapshot/photo checks: useful, but a snapshot can photograph the bug
# and then guard it. Counted medium; flagged when they are all a test has.
_SNAPSHOT_MATCHERS = {"toMatchSnapshot", "toMatchInlineSnapshot",
                      "toHaveScreenshot", "toMatchImageSnapshot",
                      "matchImageSnapshot", "matchSnapshot"}
# Mock-call checks: prove code talked to a fake, not that the user got
# the right result. Counted medium; flagged when they are all a test has.
_MOCK_MATCHERS = {"toHaveBeenCalled", "toHaveBeenCalledWith",
                  "toHaveBeenCalledTimes", "toHaveBeenLastCalledWith",
                  "toHaveBeenNthCalledWith", "toHaveReturned",
                  "toHaveReturnedWith", "toHaveLastReturnedWith",
                  "toHaveNthReturnedWith"}
_TEST_RE = re.compile(
    r"\b(test|it|xit)(?:\s*\.\s*(skip|fixme|only))?\s*\(\s*"
    r"(?:'([^'\n]*)'|\"([^\"\n]*)\"|`([^`\n]*)`)")
_EXPECT_RE = re.compile(r"\bexpect(?:\s*\.\s*(?:soft|poll))?\s*\(")
# Playwright: expect(x).toBe(y) / .not.toBe(y)
# Chai (Cypress): expect(x).to.equal(y) / .to.deep.equal(y) / .to.be.true
_MATCHER_RE = re.compile(
    r"(?:\s*\.\s*(?:not|to|be|have|deep|been|is|and|has|with|that|"
    r"which|at|of|same|but|does|still)\b)*"
    r"\s*\.\s*([A-Za-z]+)(?:\s*\(|(?=\s*(?:;|\n|$)))")
_CONCRETE_RE = re.compile(r"""['"`]|\d|/[^/\n]+/|\[|\{""")


def _split_comments(source: str) -> tuple[str, str]:
    """Blank out comments (keeping line numbers); return (code, comments)."""
    code_lines, comment_lines = [], []
    in_block = False
    for line in source.splitlines():
        code, comment, i = [], [], 0
        while i < len(line):
            if in_block:
                end = line.find("*/", i)
                if end == -1:
                    comment.append(line[i:]); i = len(line)
                else:
                    comment.append(line[i:end + 2]); i = end + 2; in_block = False
            elif line.startswith("/*", i):
                in_block = True; comment.append("/*"); i += 2
            elif line.startswith("//", i) and (i == 0 or line[i - 1] != ":"):
                comment.append(line[i:]); i = len(line)
            else:
                code.append(line[i]); i += 1
        code_lines.append("".join(code))
        comment_lines.append(" ".join(comment))
    return "\n".join(code_lines), "\n".join(comment_lines)


def _balanced(text: str, start: int) -> tuple[str, int]:
    """text[start] is '('. Return (inside, index just past matching ')')."""
    depth, i, quote = 0, start, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return text[start + 1:], len(text)


def _classify(matcher: str, subject: str, arg: str) -> str:
    subj = subject.strip().lower()
    if subj in ("true", "1", "'true'", '"true"'):
        return "weak"  # expect(true).toBe(true) checks nothing
    if matcher in _STRONG:
        return "strong" if _CONCRETE_RE.search(arg) else "medium"
    if matcher == "toBeVisible" and ("getbytext" in subj or "text=" in subj
                                     or "hastext" in subj):
        return "medium"
    if matcher in _MEDIUM:
        return "medium"
    if matcher in _WEAK:
        return "weak"
    return "medium"


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def _line_at(starts: list[int], index: int) -> int:
    # bisect, not count-from-start: minified one-line files and 500-file
    # trees stay fast even with thousands of matches.
    return bisect.bisect_right(starts, index)


@dataclass
class AssertionCounts:
    strong: int = 0
    medium: int = 0
    weak: int = 0
    snapshot: int = 0
    mock: int = 0

    @property
    def total(self) -> int:
        return self.strong + self.medium + self.weak

    def __iter__(self):  # tuple unpack: strong, medium, weak = counts
        return iter((self.strong, self.medium, self.weak))

    def add(self, strength: str) -> None:
        if strength == "strong":
            self.strong += 1
        elif strength == "weak":
            self.weak += 1
        else:
            self.medium += 1


# Cypress .should('...') / .and('...') chain assertions.
_CY_SHOULD_RE = re.compile(
    r"\.\s*(?:should|and)\s*\(\s*['\"]([^'\"]+)['\"]")
_CY_STRONG = {"have.text", "contain", "contain.text", "include",
              "includes", "have.value", "eq", "equal", "have.html",
              "have.property", "match", "have.attr", "contain.html"}
_CY_MEDIUM = {"have.length", "have.class", "have.css", "be.checked",
              "not.exist", "have.id", "have.length.gt",
              "have.length.gte", "have.length.lt", "have.length.lte",
              "be.gt", "be.gte", "be.lt", "be.lte", "have.descendants"}
_CY_WEAK = {"be.visible", "exist", "be.enabled", "be.disabled",
            "be.focused", "be.empty", "be.true", "be.false",
            "be.hidden", "not.be.visible"}


def _classify_cy_chain(chain: str) -> tuple[str, str | None]:
    """(strength, special) for a Cypress should/and chain name."""
    name = chain.strip().lower()
    if "called" in name:  # should('have.been.called') — a mock check
        return "medium", "mock"
    if name.startswith("not."):
        inner = name[4:]
        if inner in _CY_STRONG:
            return "strong", None
        if inner == "exist":
            return "medium", None
        return "medium", None
    if name in _CY_STRONG:
        return "strong", None
    if name in _CY_WEAK:
        return "weak", None
    if name in _CY_MEDIUM:
        return "medium", None
    return "medium", None


_ASSERT_STRONG = {"equal", "strictEqual", "deepEqual", "deepStrictEqual",
                  "include", "throws", "match", "isAbove", "isBelow"}
_ASSERT_WEAK = {"isTrue", "isFalse", "exists", "isDefined", "isOk",
                "isNotOk", "isNull", "isUndefined"}


def _count_ts_assertions(body: str) -> AssertionCounts:
    """Checks in a chunk of TS/JS code: Playwright expect(...),
    Cypress cy.*.should(...) chains and Chai expect(...).to.equal(...),
    plus snapshot/mock tallies."""
    counts = AssertionCounts()
    for em in _EXPECT_RE.finditer(body):
        subject, after = _balanced(body, em.end() - 1)
        mm = _MATCHER_RE.match(body, after)
        if not mm:
            continue
        matcher = mm.group(1)
        arg = ""
        if body[mm.end() - 1:mm.end()] == "(":
            arg, _ = _balanced(body, mm.end() - 1)
        if matcher in _SNAPSHOT_MATCHERS:
            counts.snapshot += 1
            counts.medium += 1
        elif matcher in _MOCK_MATCHERS:
            counts.mock += 1
            counts.medium += 1
        else:
            counts.add(_classify(matcher, subject, arg))
    # Cypress chains: cy.get(...).should('have.text', '£42.00')
    for m in _CY_SHOULD_RE.finditer(body):
        strength, special = _classify_cy_chain(m.group(1))
        counts.add(strength)
        if special == "mock":
            counts.mock += 1
    # cy.contains('Order confirmed') pins down real text even without
    # a .should(...) — medium. Skip when the same chain has a should,
    # which was already counted above.
    for m in re.finditer(r"\bcy\s*\.\s*contains\s*\(", body):
        tail = body[m.end():m.end() + 400]
        cut = len(tail)
        for sep in (";", "\n\n"):
            pos = tail.find(sep)
            if pos != -1:
                cut = min(cut, pos)
        if ".should(" not in tail[:cut] and ".and(" not in tail[:cut]:
            counts.medium += 1
    # Snapshot plugins: cy.matchImageSnapshot() / .matchImageSnapshot()
    for _m in re.finditer(
            r"\.\s*(?:matchImageSnapshot|matchSnapshot)\s*\(", body):
        counts.snapshot += 1
        counts.medium += 1
    # assert.equal(...) and friends (Node/Chai assert)
    for m in re.finditer(r"\bassert\s*\.\s*(\w+)\s*\(", body):
        name = m.group(1)
        if name in _ASSERT_STRONG:
            counts.strong += 1
        elif name in _ASSERT_WEAK:
            counts.weak += 1
        else:
            counts.medium += 1
    return counts


@dataclass
class HelperFn:
    name: str
    path: str                       # display path (relative to scan root)
    strong: int = 0
    medium: int = 0
    weak: int = 0
    snapshot: int = 0
    mock: int = 0
    calls: list[str] = field(default_factory=list)  # helpers it calls
    abs_path: str = ""              # resolved file, for import matching
    owner: str | None = None        # class name for methods, if known
    body: str = ""                  # kept for call extraction, not exported
    folded: bool = False            # helper->helper credit already folded
    base_strong: int = -1           # direct counts before folding (-1: unset)
    base_medium: int = 0
    base_weak: int = 0

    @property
    def assertions(self) -> int:
        return self.strong + self.medium + self.weak


@dataclass
class ImportBinding:
    """One imported local name in a test/helper file."""
    local: str
    kind: str               # "named" | "default" | "namespace" | "module"
    exported: str | None    # name in the source file (None: default/module)
    target: str | None      # resolved absolute file path, None if unresolved


class HelperIndex:
    """All assertion-carrying helpers, indexed three ways.

    - by_name: name -> smallest definition (conservative fallback)
    - by_file: absolute path -> {name -> helper} for import resolution
    - defaults: absolute path -> default-exported name/class
    - classes: absolute path -> {class name -> {method name -> helper}}
    - sources: absolute path -> source text (for import parsing)
    """

    def __init__(self, base: Path):
        try:
            self.base = base.resolve()
        except OSError:
            self.base = base
        self.by_name: dict[str, HelperFn] = {}
        self.by_file: dict[str, dict[str, HelperFn]] = {}
        self.defaults: dict[str, str] = {}
        self.classes: dict[str, dict[str, dict[str, HelperFn]]] = {}
        self.sources: dict[str, str] = {}
        self._raw: dict[str, list[HelperFn]] = {}
        self._indexed: set[str] = set()
        self._imports_cache: dict[str, dict[str, ImportBinding]] = {}
        self._tsconfig_cache: dict[str, TsConfig | None] = {}

    def tsconfig_for(self, from_file: Path) -> TsConfig | None:
        """Nearest tsconfig/jsconfig for a file (cached per folder)."""
        folder = str(from_file.parent)
        if folder not in self._tsconfig_cache:
            self._tsconfig_cache[folder] = find_tsconfig(from_file.parent)
        return self._tsconfig_cache[folder]

    def display(self, path: Path) -> str:
        try:
            return path.relative_to(self.base).as_posix()
        except ValueError:
            return path.name

    def add(self, helper: HelperFn) -> None:
        if helper.base_strong < 0:
            helper.base_strong = helper.strong
            helper.base_medium = helper.medium
            helper.base_weak = helper.weak
        self._raw.setdefault(helper.name, []).append(helper)
        per_file = self.by_file.setdefault(helper.abs_path, {})
        existing = per_file.get(helper.name)
        # Same name twice in one file (overloads, two classes): keep the
        # smaller, never the rosiest. Class map keeps its own entry.
        if existing is None or helper.assertions < existing.assertions:
            per_file[helper.name] = helper
        if helper.owner:
            cls = self.classes.setdefault(helper.abs_path, {}) \
                .setdefault(helper.owner, {})
            cur = cls.get(helper.name)
            if cur is None or helper.assertions < cur.assertions:
                cls[helper.name] = helper

    def finish(self) -> None:
        for name, defs in self._raw.items():
            self.by_name[name] = min(defs, key=lambda h: h.assertions)

    def ensure_file(self, path: Path) -> str | None:
        """Index one file on demand (an import target outside the tree).
        Returns its absolute path key, or None if unreadable/not source."""
        try:
            key = str(path.resolve())
        except OSError:
            return None
        if key in self._indexed:
            return key
        if not path.is_file() or not (is_helper_file(path)
                                      or is_test_file(path)):
            return None
        if not _index_one_file(self, Path(key)):
            return None
        self.finish()
        _fold_all(self)
        return key


_CALL_RE = re.compile(r"(?<![\w$.])(?:\w+\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\(")
_DEF_RES = [
    re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
               r"(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
    # class/object methods:  async expectLoggedIn() {   (own line, indented)
    re.compile(r"(?m)^[ \t]+(?:public\s+|private\s+|protected\s+)?"
               r"(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*"
               r"(?::\s*[^{]+)?\{"),
]


def _brace_body(text: str, open_idx: int) -> str:
    depth, i, quote = 0, open_idx, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:i]
        i += 1
    return text[open_idx + 1:]


def _class_spans_ts(code: str) -> list[tuple[str, int, int]]:
    """(class name, body start, body end) for each class in TS/JS code."""
    spans = []
    for m in re.finditer(r"\bclass\s+([A-Za-z_$][\w$]*)[^{]*\{", code):
        brace = m.end() - 1
        body = _brace_body(code, brace)
        spans.append((m.group(1), brace, brace + 1 + len(body)))
    return spans


def _index_ts_helpers(source: str, rel: str, index: HelperIndex,
                      abs_path: str) -> None:
    code, _ = _split_comments(source)
    # Default export: `export default class LoginPage`,
    # `export default async function checkIt`, or `export default LoginPage`.
    dm = re.search(r"\bexport\s+default\s+(?:async\s+)?"
                   r"(?:class|function)\s+([A-Za-z_$][\w$]*)", code) \
        or re.search(r"\bexport\s+default\s+([A-Za-z_$][\w$]*)\s*;", code)
    if dm:
        index.defaults[abs_path] = dm.group(1)
    spans = _class_spans_ts(code)
    seen_spans: set[tuple[str, int]] = set()
    for pattern in _DEF_RES:
        for m in pattern.finditer(code):
            name = m.group(1)
            if name in _NON_HELPER_CALLS or name in ("constructor",):
                continue
            brace = m.end() - 1 if m.group(0).rstrip().endswith("{") \
                else code.find("{", m.end())
            if brace == -1 or brace - m.end() > 300:
                continue
            if (name, brace) in seen_spans:
                continue
            seen_spans.add((name, brace))
            body = _brace_body(code, brace)
            found = _count_ts_assertions(body)
            if found.total == 0:
                continue  # only assertion-carrying helpers earn credit
            owner = None
            for cls_name, start, end in spans:
                if start < brace < end:
                    owner = cls_name  # innermost wins (later spans nest)
            calls = [c for c in _CALL_RE.findall(body)
                     if c not in _NON_HELPER_CALLS and c != name]
            index.add(HelperFn(
                name=name, path=rel, strong=found.strong,
                medium=found.medium, weak=found.weak,
                snapshot=found.snapshot, mock=found.mock,
                calls=calls, abs_path=abs_path, owner=owner,
                body=body))
    # Cypress custom commands: Cypress.Commands.add('loginAs', () => {...})
    for m in re.finditer(
            r"Cypress\s*\.\s*Commands\s*\.\s*add\s*\(\s*"
            r"['\"]([A-Za-z_$][\w$]*)['\"]", code):
        name = m.group(1)
        arrow = code.find("=>", m.end())
        func = code.find("function", m.end())
        starts = [pos for pos in (arrow, func) if pos != -1]
        if not starts:
            continue
        brace = code.find("{", min(starts))
        if brace == -1:
            continue
        body = _brace_body(code, brace)
        found = _count_ts_assertions(body)
        if found.total == 0:
            continue
        calls = [c for c in _CALL_RE.findall(body)
                 if c not in _NON_HELPER_CALLS and c != name]
        index.add(HelperFn(
            name=name, path=rel, strong=found.strong,
            medium=found.medium, weak=found.weak,
            snapshot=found.snapshot, mock=found.mock,
            calls=calls, abs_path=abs_path, owner=None, body=body))


def _index_py_helpers(source: str, rel: str, index: HelperIndex,
                      abs_path: str) -> None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name.startswith("test"):
            continue
        segment = ast.get_source_segment(source, node) or ""
        strong = medium = weak = 0
        try:
            report = score_oracle(segment)
            strong = report.exact_value_count
            weak = report.weak_count
            medium = max(0, report.assertion_count - strong - weak)
        except SyntaxError:
            pass
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) \
                    and sub.func.attr.startswith("assert"):
                strong += 1
        if strong + medium + weak == 0:
            continue
        calls = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                if isinstance(sub.func, ast.Name):
                    calls.append(sub.func.id)
                elif isinstance(sub.func, ast.Attribute):
                    calls.append(sub.func.attr)
        calls = [c for c in calls
                 if c not in _NON_HELPER_CALLS and c != node.name]
        owner = None
        parent = parents.get(id(node))
        if isinstance(parent, ast.ClassDef):
            owner = parent.name
        index.add(HelperFn(
            name=node.name, path=rel, strong=strong, medium=medium,
            weak=weak, calls=calls, abs_path=abs_path, owner=owner,
            body=segment))


def _index_one_file(index: HelperIndex, path: Path) -> bool:
    try:
        key = str(path.resolve())
    except OSError:
        return False
    if key in index._indexed:
        return True
    try:
        source = _read(path)
    except (OSError, ValueError):
        return False
    index._indexed.add(key)
    index.sources[key] = source
    rel = index.display(Path(key))
    if path.suffix == ".py":
        _index_py_helpers(source, rel, index, key)
    elif path.suffix == ".java":
        _index_brace_helpers(source, rel, index, key, "java")
    elif path.suffix == ".cs":
        _index_brace_helpers(source, rel, index, key, "csharp")
    elif path.suffix == ".feature":
        pass  # scenarios are tests, not helpers
    else:
        _index_ts_helpers(source, rel, index, key)
    return True


# ------------------------------------------------------------ import parsing

_TS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs")
_TS_IMPORT_RE = re.compile(
    r"\bimport\s+(?:type\s+)?(.+?)\s+from\s+['\"]([^'\"]+)['\"]"
    r"|\bimport\s*\(\s*['\"][^'\"]+['\"]\s*\)"
    r"|\bimport\s+['\"][^'\"]+['\"]",
    re.S)
_TS_REEXPORT_RE = re.compile(
    r"\bexport\s+(?:type\s+)?(\{[^}]*\}|\*)\s+from\s+['\"]([^'\"]+)['\"]",
    re.S)


def _first_existing(base: Path) -> Path | None:
    candidates: list[Path] = []
    if base.suffix in _TS_EXTS:
        candidates.append(base)
        if base.suffix == ".js":
            candidates += [base.with_suffix(".ts"),
                           base.with_suffix(".tsx")]
        if base.suffix == ".mjs":
            candidates.append(base.with_suffix(".mts"))
    else:
        candidates += [Path(str(base) + ext) for ext in _TS_EXTS]
        candidates += [base / f"index{ext}" for ext in _TS_EXTS]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _resolve_ts_spec(spec: str, from_file: Path,
                     index: HelperIndex | None = None) -> Path | None:
    """Resolve a TS/JS import specifier to a real file.

    Relative paths: missing extensions, index files, and the ESM habit
    of importing './login-page.js' when the file on disk is .ts.
    Aliases: tsconfig/jsconfig ``compilerOptions.paths`` + ``baseUrl``
    (``@/helpers/assertions``), via the nearest config to the file.
    """
    if spec.startswith(("./", "../")):
        return _first_existing(from_file.parent / spec)
    if index is not None:
        config = index.tsconfig_for(from_file)
        if config is not None:
            for candidate in config.candidates(spec):
                found = _first_existing(candidate)
                if found is not None:
                    return found
    return None  # package import: cannot resolve locally


def _parse_ts_imports(index: HelperIndex, abs_path: str,
                      source: str) -> dict[str, ImportBinding]:
    code, _ = _split_comments(source)
    from_file = Path(abs_path)
    bindings: dict[str, ImportBinding] = {}
    for m in _TS_IMPORT_RE.finditer(code):
        clause, spec = m.group(1), m.group(2)
        if clause is None:
            continue  # side-effect / dynamic import: no bindings
        target_path = _resolve_ts_spec(spec, from_file, index)
        target = index.ensure_file(target_path) if target_path else None
        clause = clause.strip()
        # namespace: * as ns   (possibly after a default: D, * as ns)
        ns = re.search(r"\*\s+as\s+([A-Za-z_$][\w$]*)", clause)
        if ns:
            bindings[ns.group(1)] = ImportBinding(
                ns.group(1), "namespace", None, target)
        # named: { A, B as C, type D }
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            for part in named.group(1).split(","):
                part = part.strip()
                if not part:
                    continue
                part = re.sub(r"^type\s+", "", part)
                bits = re.split(r"\s+as\s+", part)
                exported = bits[0].strip()
                local = bits[-1].strip()
                if re.fullmatch(r"[A-Za-z_$][\w$]*", local):
                    bindings[local] = ImportBinding(
                        local, "named", exported, target)
        # default: leading identifier before ',' or '{' or '*'
        head = re.split(r"[,{*]", clause, maxsplit=1)[0].strip()
        if re.fullmatch(r"[A-Za-z_$][\w$]*", head):
            bindings[head] = ImportBinding(head, "default", None, target)
    return bindings


def _resolve_py_module(index: HelperIndex, from_file: Path,
                       module: str, level: int) -> Path | None:
    parts = [p for p in module.split(".") if p]
    roots: list[Path] = []
    if level:
        root = from_file.parent
        for _ in range(level - 1):
            root = root.parent
        roots.append(root)
    else:
        roots.append(from_file.parent)
        # Walk up toward (and including) the scan root so
        # `from helpers.assertions import x` resolves from a subfolder.
        parent = from_file.parent
        while parent != index.base and index.base in parent.parents:
            parent = parent.parent
            roots.append(parent)
        if index.base not in roots:
            roots.append(index.base)
    for root in roots:
        cand = root.joinpath(*parts) if parts else root
        for path in (Path(str(cand) + ".py"), cand / "__init__.py"):
            if path.is_file():
                return path
    return None


def _parse_py_imports(index: HelperIndex, abs_path: str,
                      source: str) -> dict[str, ImportBinding]:
    bindings: dict[str, ImportBinding] = {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return bindings
    from_file = Path(abs_path)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            target_path = _resolve_py_module(
                index, from_file, node.module or "", node.level)
            target = index.ensure_file(target_path) if target_path else None
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                # `from pkg import submodule`: the binding is a module.
                sub = None
                if target_path is not None:
                    sub_path = target_path.parent / f"{alias.name}.py" \
                        if target_path.name == "__init__.py" else None
                    if sub_path is not None and sub_path.is_file():
                        sub = index.ensure_file(sub_path)
                if sub:
                    bindings[local] = ImportBinding(local, "module",
                                                    None, sub)
                else:
                    bindings[local] = ImportBinding(
                        local, "named", alias.name, target)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                target_path = _resolve_py_module(
                    index, from_file, alias.name, 0)
                target = index.ensure_file(target_path) \
                    if target_path else None
                local = alias.asname or alias.name.split(".")[0]
                bindings[local] = ImportBinding(local, "module",
                                                None, target)
    return bindings


def parse_imports(index: HelperIndex, abs_path: str,
                  source: str) -> dict[str, ImportBinding]:
    """Imported local names for one file (cached per scan)."""
    cached = index._imports_cache.get(abs_path)
    if cached is not None:
        return cached
    if abs_path.endswith(".py"):
        bindings = _parse_py_imports(index, abs_path, source)
    elif abs_path.endswith(".java"):
        bindings = _parse_java_imports(index, abs_path, source)
    elif abs_path.endswith(".cs"):
        bindings = {}  # C# using/namespace: name fallback for now
    else:
        bindings = _parse_ts_imports(index, abs_path, source)
    index._imports_cache[abs_path] = bindings
    return bindings


def _resolve_export(index: HelperIndex, file_key: str, exported: str,
                    depth: int = 0) -> HelperFn | None:
    """Helper exported as `exported` from a file, following re-exports
    (`export { x } from './y'`, `export * from './y'`) a few hops."""
    helper = index.by_file.get(file_key, {}).get(exported)
    if helper is not None:
        return helper
    if depth >= 3:
        return None
    source = index.sources.get(file_key, "")
    if file_key.endswith(".py"):
        # Python re-export: `from .y import x` in __init__.py
        bindings = parse_imports(index, file_key, source)
        binding = bindings.get(exported)
        if binding is not None and binding.target and binding.exported:
            return _resolve_export(index, binding.target,
                                   binding.exported, depth + 1)
        return None
    code, _ = _split_comments(source)
    for m in _TS_REEXPORT_RE.finditer(code):
        clause, spec = m.group(1), m.group(2)
        target_path = _resolve_ts_spec(spec, Path(file_key), index)
        if target_path is None:
            continue
        target = index.ensure_file(target_path)
        if target is None:
            continue
        if clause == "*":
            found = _resolve_export(index, target, exported, depth + 1)
            if found is not None:
                return found
        else:
            for part in clause.strip("{}").split(","):
                bits = re.split(r"\s+as\s+", part.strip())
                if bits[-1].strip() == exported:
                    return _resolve_export(index, target,
                                           bits[0].strip(), depth + 1)
    return None


def _class_methods(index: HelperIndex, file_key: str,
                   class_name: str | None) -> dict[str, HelperFn]:
    classes = index.classes.get(file_key, {})
    if class_name and class_name in classes:
        return classes[class_name]
    return {}


# ------------------------------------------------------------- credit logic

_CALL_FULL_RE = re.compile(
    r"(?<![\w$.])(?:([A-Za-z_$][\w$]*)\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\(")
_NEW_RE = re.compile(
    r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*=\s*new\s+"
    r"(?:([A-Za-z_$][\w$]*)\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\(")
_PY_NEW_RE = re.compile(
    r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:([A-Za-z_$][\w$]*)\s*\.\s*)?([A-Z][\w$]*)\s*\(")


def _instantiations(body: str, language: str) -> dict[str, tuple]:
    """var -> (namespace receiver or None, class name)."""
    pattern = _PY_NEW_RE if language == "python" else _NEW_RE
    out = {}
    for m in pattern.finditer(body):
        out[m.group(1)] = (m.group(2), m.group(3))
    return out


def _resolve_call(index: HelperIndex, bindings: dict[str, ImportBinding],
                  receiver: str | None, name: str,
                  instantiations: dict[str, tuple],
                  own_file: str | None) -> tuple[HelperFn | None, str | None]:
    """Resolve one call to a helper.

    Returns (helper, "import"|"name"), or (None, "import") when the call
    clearly goes through a resolved import but that file has no such
    checking helper — then we must NOT fall back to a same-named helper
    elsewhere. (None, None) means no credit.
    """
    if receiver and receiver in instantiations:
        ns, cls = instantiations[receiver]
        if ns and ns in bindings:
            binding = bindings[ns]
            if binding.target is None:
                pass  # unresolved import: name fallback below
            else:
                method = _class_methods(index, binding.target, cls) \
                    .get(name)
                return (method, "import") if method else (None, "import")
        elif cls in bindings:
            binding = bindings[cls]
            if binding.target is None:
                pass
            else:
                exported = binding.exported \
                    or index.defaults.get(binding.target)
                method = _class_methods(index, binding.target, exported) \
                    .get(name)
                return (method, "import") if method else (None, "import")
        # Class not imported (local/fixture): name fallback below.
    elif receiver and receiver in bindings:
        binding = bindings[receiver]
        if binding.target is not None:
            if binding.kind in ("namespace", "module"):
                helper = _resolve_export(index, binding.target, name)
                return (helper, "import") if helper else (None, "import")
            exported = binding.exported \
                or index.defaults.get(binding.target)
            method = _class_methods(index, binding.target, exported) \
                .get(name)
            if method is None:
                # Imported object whose methods were indexed by name.
                cand = index.by_file.get(binding.target, {}).get(name)
                if cand is not None and cand.owner in (exported, None):
                    method = cand
            return (method, "import") if method else (None, "import")
        # Unresolved import (package/alias): name fallback below.
    elif receiver is None and name in bindings:
        binding = bindings[name]
        if binding.target is not None:
            if binding.kind == "named" and binding.exported:
                helper = _resolve_export(index, binding.target,
                                         binding.exported)
                return (helper, "import") if helper else (None, "import")
            if binding.kind == "default":
                default_name = index.defaults.get(binding.target)
                helper = index.by_file.get(binding.target, {}) \
                    .get(default_name or "")
                return (helper, "import") if helper else (None, "import")
            return None, "import"  # namespace/module called bare: no
    # Fallback: helper defined in the same file first, else the
    # smallest same-named helper anywhere (conservative).
    if own_file:
        local = index.by_file.get(own_file, {}).get(name)
        if local is not None:
            return local, "name"
    helper = index.by_name.get(name)
    return (helper, "name") if helper else (None, None)


def _fold_helper(index: HelperIndex, helper: HelperFn) -> None:
    """Fold one level of helper->helper checks into a helper's counts,
    resolving its calls through its own file's imports when possible."""
    if helper.folded:
        return
    helper.folded = True
    if not helper.body:
        return
    language = "python" if helper.abs_path.endswith(".py") else "ts"
    source = index.sources.get(helper.abs_path, "")
    bindings = parse_imports(index, helper.abs_path, source) \
        if source else {}
    instantiations = _instantiations(helper.body, language)
    for receiver, name in _CALL_FULL_RE.findall(helper.body):
        if name in _NON_HELPER_CALLS or name == helper.name:
            continue
        inner, _src = _resolve_call(index, bindings, receiver or None,
                                    name, instantiations, helper.abs_path)
        if inner is not None and inner is not helper:
            # One level only: credit the inner helper's direct checks.
            helper.strong += inner.base_strong
            helper.medium += inner.base_medium
            helper.weak += inner.base_weak


def _fold_all(index: HelperIndex) -> None:
    seen: set[int] = set()
    for defs in list(index._raw.values()):
        for helper in defs:
            if id(helper) not in seen:
                seen.add(id(helper))
                _fold_helper(index, helper)


def build_helper_index_full(root: Path,
                            config: Config | None = None) -> HelperIndex:
    """Index every assertion-carrying helper under the scan root.

    Conservative by design: a helper only earns credit if its body
    visibly contains expect/assert checks. Import resolution decides
    which same-named helper a test really calls; the name fallback
    credits the smallest definition, never the rosiest.
    """
    base = root if root.is_dir() else root.parent
    index = HelperIndex(base)
    for path in discover_helpers(root, config):
        _index_one_file(index, path)
    index.finish()
    _fold_all(index)
    return index


def build_helper_index(root: Path,
                       config: Config | None = None) -> dict[str, HelperFn]:
    """Back-compatible view: helper name -> smallest definition."""
    return build_helper_index_full(root, config).by_name


def _credit_helpers(tc: TestCase, body: str,
                    helpers: HelperIndex | dict[str, HelperFn] | None,
                    bindings: dict[str, ImportBinding] | None = None,
                    own_file: str | None = None,
                    language: str = "ts",
                    calls: list[tuple[str | None, str]] | None = None) -> None:
    if not helpers:
        return
    if calls is None:
        calls = [(recv or None, name)
                 for recv, name in _CALL_FULL_RE.findall(body)]
    instantiations = _instantiations(body, language)
    credits: dict[tuple, dict] = {}
    for receiver, name in calls:
        if name in _NON_HELPER_CALLS:
            continue
        if isinstance(helpers, HelperIndex):
            helper, source = _resolve_call(
                helpers, bindings or {}, receiver, name,
                instantiations, own_file)
        else:  # plain dict (older callers): name matching only
            helper, source = helpers.get(name), "name"
        if helper is None:
            continue
        tc.assertions += helper.assertions
        tc.strong += helper.strong
        tc.medium += helper.medium
        tc.weak += helper.weak
        tc.snapshot_assertions += helper.snapshot
        tc.mock_assertions += helper.mock
        tc.helper_assertions += helper.assertions
        if name not in tc.helper_calls:
            tc.helper_calls.append(name)
        key = (name, source, helper.path)
        entry = credits.setdefault(key, {
            "name": name, "source": source, "file": helper.path,
            "assertions": 0})
        entry["assertions"] += helper.assertions
    tc.helper_credits.extend(credits.values())



def scan_ts(source: str, rel: str, language: str,
            helpers: HelperIndex | dict[str, HelperFn] | None = None,
            abs_path: str | None = None,
            framework: str | None = None) -> FileResult:
    result = FileResult(
        path=rel, language=language,
        framework=framework or framework_for(Path(rel), source))
    code, comments = _split_comments(source)
    code_lines = _line_starts(code)
    comment_lines = _line_starts(comments)
    bindings: dict[str, ImportBinding] = {}
    if isinstance(helpers, HelperIndex) and abs_path:
        bindings = parse_imports(helpers, abs_path, source)

    for m in re.finditer(
            r"\bexpect\b.*\.\s*to[A-Z]\w*\s*\("
            r"|\.\s*(?:should|and)\s*\(\s*['\"]", comments):
        result.commented_assertions += 1
        result.findings.append(Finding(
            "commented_assertion", _line_at(comment_lines, m.start()),
            "a check is commented out, so it protects nothing"))
    for m in re.finditer(r"\bwaitForTimeout\s*\(", code):
        result.hard_sleeps += 1
        result.findings.append(Finding(
            "hard_sleep", _line_at(code_lines, m.start()),
            "hard sleep (waitForTimeout) — wait for the thing you need instead"))
    for m in re.finditer(r"\bcy\s*\.\s*wait\s*\(\s*\d", code):
        result.hard_sleeps += 1
        result.findings.append(Finding(
            "hard_sleep", _line_at(code_lines, m.start()),
            "hard sleep (cy.wait with a number) — wait for the thing "
            "you need instead, e.g. cy.wait('@alias')"))
    retries_m = re.search(r"\bretries\s*:", code)
    if retries_m:
        result.findings.append(Finding(
            "retries", _line_at(code_lines, retries_m.start()),
            "retries are configured — a test that passes on re-run is hiding "
            "flakiness; count those, do not just accept them"))

    matches = list(_TEST_RE.finditer(code))
    for idx, m in enumerate(matches):
        modifier = m.group(2)
        name = m.group(3) or m.group(4) or m.group(5) or "(unnamed test)"
        line = _line_at(code_lines, m.start())
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(code)
        body = code[m.start():end]
        tc = TestCase(name=name, line=line,
                      skipped=modifier in ("skip", "fixme")
                      or m.group(1) == "xit")
        if tc.skipped:
            result.skipped += 1
            result.findings.append(Finding(
                "skipped", line, f"test is skipped: {name}"))
        if modifier == "only":
            result.only_count += 1
            result.findings.append(Finding(
                "only", line, f".only left in: {name} — other tests in this "
                              "file are silently skipped"))
        found = _count_ts_assertions(body)
        tc.strong, tc.medium, tc.weak = found.strong, found.medium, found.weak
        tc.snapshot_assertions = found.snapshot
        tc.mock_assertions = found.mock
        tc.assertions = found.total
        _credit_helpers(tc, body, helpers, bindings=bindings,
                        own_file=abs_path, language="ts")
        result.tests.append(tc)
        if not tc.skipped and tc.assertions == 0:
            result.findings.append(Finding(
                "no_assertions", line,
                f"test checks nothing: {name}"))
        elif not tc.skipped and tc.strong == 0 and tc.medium == 0:
            result.findings.append(Finding(
                "weak_only", line,
                f"test only checks that things exist: {name}"))
        if not tc.skipped and tc.snapshot_assertions \
                and tc.snapshot_assertions >= tc.assertions:
            result.findings.append(Finding(
                "snapshot_only", line,
                f"test only takes a snapshot/photo: {name} — a "
                "snapshot can photograph the bug and guard it"))
        if not tc.skipped and tc.mock_assertions \
                and tc.mock_assertions >= tc.assertions:
            result.findings.append(Finding(
                "mock_only", line,
                f"test only checks the mock was called: {name} — "
                "that proves code talked to a fake, not that the "
                "result was right"))
    result.findings.sort(key=lambda f: (f.line, f.kind))
    return result


# -------------------------------------------------------------- Python scan

def scan_python(source: str, rel: str,
                helpers: HelperIndex | dict[str, HelperFn] | None = None,
                abs_path: str | None = None) -> FileResult:
    result = FileResult(path=rel, language="python", framework="Python")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        result.error = f"could not parse Python: {exc.msg} (line {exc.lineno})"
        return result
    bindings: dict[str, ImportBinding] = {}
    if isinstance(helpers, HelperIndex) and abs_path:
        bindings = parse_imports(helpers, abs_path, source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            dotted = ""
            if isinstance(func, ast.Attribute):
                dotted = func.attr
                if isinstance(func.value, ast.Name):
                    dotted = f"{func.value.id}.{func.attr}"
            if dotted in ("time.sleep", "sleep"):
                result.hard_sleeps += 1
                result.findings.append(Finding(
                    "hard_sleep", node.lineno,
                    "hard sleep (time.sleep) — wait for the thing you need instead"))
            if dotted in ("pytest.skip", "skip"):
                result.skipped += 1
                result.findings.append(Finding(
                    "skipped", node.lineno, "test is skipped (pytest.skip)"))
    funcs = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name.startswith("test")]
    for fn in sorted(funcs, key=lambda n: n.lineno):
        segment = ast.get_source_segment(source, fn) or ""
        skipped = any("skip" in ast.dump(d).lower() for d in fn.decorator_list)
        tc = TestCase(name=fn.name, line=fn.lineno, skipped=skipped)
        if skipped:
            result.skipped += 1
            result.findings.append(Finding(
                "skipped", fn.lineno, f"test is skipped: {fn.name}"))
        try:
            report = score_oracle(segment)
            tc.assertions = report.assertion_count
            tc.strong = report.exact_value_count
            tc.weak = report.weak_count
            tc.medium = max(0, report.assertion_count
                            - report.exact_value_count - report.weak_count)
        except SyntaxError:
            pass
        # unittest-style self.assertEqual(...) counts as a real check
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr.startswith("assert"):
                tc.assertions += 1
                tc.strong += 1
        if helpers:
            calls: list[tuple[str | None, str]] = []
            for node in ast.walk(fn):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        calls.append((None, node.func.id))
                    elif isinstance(node.func, ast.Attribute) \
                            and not node.func.attr.startswith("assert"):
                        receiver = node.func.value.id \
                            if isinstance(node.func.value, ast.Name) else None
                        calls.append((receiver, node.func.attr))
            _credit_helpers(tc, segment, helpers, bindings=bindings,
                            own_file=abs_path, language="python",
                            calls=calls)
        result.tests.append(tc)
        if not skipped and tc.assertions == 0:
            result.findings.append(Finding(
                "no_assertions", fn.lineno, f"test checks nothing: {fn.name}"))
        elif not skipped and tc.strong == 0 and tc.medium == 0:
            result.findings.append(Finding(
                "weak_only", fn.lineno,
                f"test only checks that things exist: {fn.name}"))
    result.findings.sort(key=lambda f: (f.line, f.kind))
    return result


# ------------------------------------------------------- Java / C# scanner
#
# Same plain idea, other languages: exact-result checks are strong,
# "it is displayed / it is true" is weak, Thread.sleep is a hard sleep,
# @Disabled / [Ignore] protects nothing. Selenium/TestNG/JUnit and
# REST Assured for Java; NUnit/xUnit/Playwright .NET for C#.

_JAVA_STRONG = {"assertEquals", "assertArrayEquals",
                "assertIterableEquals", "assertLinesMatch",
                "assertThrows", "assertThrowsExactly"}
_JAVA_MEDIUM = {"assertNotEquals", "assertSame", "assertNotSame",
                "assertNull", "assertDoesNotThrow", "fail"}
_CSHARP_STRONG = {"AreEqual", "Equal", "Throws", "ThrowsAsync",
                  "Contains", "ToHaveTextAsync", "ToContainTextAsync",
                  "ToHaveValueAsync", "ToHaveURLAsync", "ToHaveTitleAsync",
                  "ToHaveValuesAsync", "ToBeCheckedAsync"}
_CSHARP_MEDIUM = {"AreNotEqual", "NotEqual", "AreSame", "AreNotSame",
                  "IsNull", "Null", "DoesNotContain", "ToHaveCountAsync",
                  "ToHaveClassAsync", "ToBeHiddenAsync"}
_CSHARP_WEAK = {"IsTrue", "True", "IsFalse", "False", "IsNotNull",
                "NotNull", "ToBeVisibleAsync", "ToBeEnabledAsync",
                "ToBeDisabledAsync", "ToBeFocusedAsync",
                "ToBeEditableAsync", "ToBeEmptyAsync"}
_METHOD_KEYWORDS = {"if", "for", "while", "switch", "catch", "return",
                    "new", "synchronized", "lock", "using", "foreach",
                    "fixed", "checked", "unchecked", "sizeof", "typeof"}
# (?:annotations/attributes) modifiers return-type name(params) {
_METHOD_RE = re.compile(
    r"^[ \t]*(?:(?:@\w+(?:\([^)]*\))?|\[[^\]]+\])[ \t]*\n?[ \t]*)*"
    r"(?:public|private|protected|internal)?[ \t]*"
    r"(?:static[ \t]+|final[ \t]+|async[ \t]+|virtual[ \t]+|"
    r"override[ \t]+|sealed[ \t]+|abstract[ \t]+|synchronized[ \t]+|"
    r"partial[ \t]+|extern[ \t]+|unsafe[ \t]+|new[ \t]+)*"
    r"[\w<>\[\],?.]+(?:[ \t]+[\w<>\[\],?.]+)*?[ \t]+"
    r"([A-Za-z_]\w*)[ \t]*\([^;{}]*\)"
    r"(?:[ \t]*throws[ \t]+[\w, ]+)?\s*\{",
    re.M)


def _class_spans_brace(code: str) -> list[tuple[str, int, int]]:
    spans = []
    for m in re.finditer(
            r"\b(?:class|interface|record|struct)\s+([A-Za-z_]\w*)[^{;]*\{",
            code):
        brace = m.end() - 1
        body = _brace_body(code, brace)
        spans.append((m.group(1), brace, brace + 1 + len(body)))
    return spans


def _brace_methods(code: str) -> list[tuple[str, int, str, int]]:
    """(name, decl index, body, brace index) for each method-like block."""
    out = []
    seen: set[int] = set()
    for m in _METHOD_RE.finditer(code):
        name = m.group(1)
        if name in _METHOD_KEYWORDS:
            continue
        brace = m.end() - 1
        if brace in seen:
            continue
        seen.add(brace)
        out.append((name, m.start(), _brace_body(code, brace), brace))
    return out


def _arg_after(code: str, open_paren: int) -> str:
    arg, _ = _balanced(code, open_paren)
    return arg


def _count_java_assertions(body: str) -> AssertionCounts:
    counts = AssertionCounts()
    for m in re.finditer(r"\b(assert\w+)\s*\(", body):
        name = m.group(1)
        if name == "assertThat":
            subject = _arg_after(body, m.end() - 1)
            tail_start = m.end() - 1 + len(subject) + 2
            chain = re.match(r"\s*\.\s*(\w+)\s*\(", body[tail_start:])
            if chain:
                method = chain.group(1)
                if method in ("isTrue", "isFalse", "isNotNull",
                              "isVisible", "isEnabled", "isDisplayed"):
                    counts.weak += 1
                elif method in ("isNull", "isEmpty", "isNotEmpty",
                                "hasSize", "isNotEqualTo"):
                    counts.medium += 1
                else:  # isEqualTo, contains, hasText, startsWith...
                    counts.strong += 1
            elif re.search(r"\b(equalTo|containsString|hasItem|"
                           r"hasItems|is)\s*\(", subject):
                counts.strong += 1  # Hamcrest matcher
            elif "notNullValue" in subject:
                counts.weak += 1
            else:
                counts.medium += 1
        elif name in _JAVA_STRONG:
            counts.strong += 1
        elif name in _JAVA_MEDIUM:
            counts.medium += 1
        elif name in ("assertTrue", "assertFalse"):
            arg = _arg_after(body, m.end() - 1).strip().lower()
            if re.search(r"isdisplayed|isenabled|isvisible|isselected"
                         r"|^\s*(true|false)\s*$", arg):
                counts.weak += 1  # "the button is displayed" only
            elif re.search(r"==|!=|>=|<=|\.contains\(|\.equals\(|"
                           r"\.getText\(\)", arg):
                counts.medium += 1
            else:
                counts.weak += 1
        elif name == "assertNotNull":
            counts.weak += 1
        else:
            counts.medium += 1
    # REST Assured: status alone is medium, body value is strong.
    for _m in re.finditer(r"\.\s*statusCode\s*\(\s*\d", body):
        counts.medium += 1
    for m in re.finditer(r"\.\s*body\s*\(", body):
        arg = _arg_after(body, m.end() - 1)
        if re.search(r"equalTo|containsString|hasItem|hasItems|"
                     r"greaterThan|lessThan|notNullValue", arg):
            counts.strong += 1
        else:
            counts.medium += 1
    for _m in re.finditer(r"\.\s*header\s*\(", body):
        counts.medium += 1
    # Mockito verify(...): proves a fake was called, not the result.
    for _m in re.finditer(r"\bverify\s*\(", body):
        counts.mock += 1
        counts.medium += 1
    return counts


def _count_csharp_assertions(body: str) -> AssertionCounts:
    counts = AssertionCounts()
    for m in re.finditer(
            r"\b(?:Assert|CollectionAssert|StringAssert)\s*\.\s*(\w+)\s*\(",
            body):
        name = m.group(1)
        if name in _CSHARP_STRONG:
            counts.strong += 1
        elif name in _CSHARP_MEDIUM:
            counts.medium += 1
        elif name in _CSHARP_WEAK:
            arg = _arg_after(body, m.end() - 1)
            if name in ("IsTrue", "True") and re.search(
                    r"\.Contains\(|==|!=", arg):
                counts.medium += 1
            else:
                counts.weak += 1
        else:
            counts.medium += 1
    # Playwright .NET: Expect(locator).ToHaveTextAsync("...")
    for m in re.finditer(r"\bExpect\s*\(", body):
        subject = _arg_after(body, m.end() - 1)
        tail_start = m.end() - 1 + len(subject) + 2
        chain = re.match(r"\s*\.\s*(\w+)\s*\(", body[tail_start:])
        if not chain:
            continue
        method = chain.group(1)
        if method in _CSHARP_STRONG:
            counts.strong += 1
        elif method in _CSHARP_WEAK:
            counts.weak += 1
        else:
            counts.medium += 1
    # FluentAssertions: total.Should().Be(42)
    for m in re.finditer(r"\.\s*Should\s*\(\s*\)\s*\.\s*(\w+)\s*\(", body):
        method = m.group(1)
        if method in ("BeTrue", "BeFalse", "NotBeNull"):
            counts.weak += 1
        elif method in ("BeNull", "BeEmpty", "NotBeEmpty", "HaveCount"):
            counts.medium += 1
        else:  # Be, Contain, BeEquivalentTo, StartWith...
            counts.strong += 1
    for _m in re.finditer(r"\.\s*Verify\s*\(", body):
        counts.mock += 1
        counts.medium += 1
    return counts


def _count_brace_assertions(body: str, language: str) -> AssertionCounts:
    if language == "java":
        return _count_java_assertions(body)
    return _count_csharp_assertions(body)


def _index_brace_helpers(source: str, rel: str, index: HelperIndex,
                         abs_path: str, language: str) -> None:
    code, _ = _split_comments(source)
    spans = _class_spans_brace(code)
    class_names = {name for name, _s, _e in spans}
    for name, decl, body, brace in _brace_methods(code):
        if name in class_names or name in _NON_HELPER_CALLS:
            continue  # constructor or framework call
        found = _count_brace_assertions(body, language)
        if found.total == 0:
            continue
        owner = None
        for cls_name, start, end in spans:
            if start < brace < end:
                owner = cls_name
        calls = [c for c in _CALL_RE.findall(body)
                 if c not in _NON_HELPER_CALLS and c != name]
        index.add(HelperFn(
            name=name, path=rel, strong=found.strong,
            medium=found.medium, weak=found.weak,
            snapshot=found.snapshot, mock=found.mock,
            calls=calls, abs_path=abs_path, owner=owner, body=body))


def _parse_java_imports(index: HelperIndex, abs_path: str,
                        source: str) -> dict[str, ImportBinding]:
    """Java imports resolve by package path: com.example.pages.LoginPage
    -> .../com/example/pages/LoginPage.java among indexed files."""
    bindings: dict[str, ImportBinding] = {}
    code, _ = _split_comments(source)
    for m in re.finditer(
            r"\bimport\s+(?:static\s+)?([\w.]+)(?:\.\*)?\s*;", code):
        fqn = m.group(1)
        parts = fqn.split(".")
        if len(parts) < 2:
            continue
        class_name = parts[-1]
        suffix = "/" + "/".join(parts) + ".java"
        target = None
        for key in index.sources:
            if key.replace(os.sep, "/").endswith(suffix):
                target = key
                break
        if target is None:
            # Try the conventional Maven/Gradle layout near the file.
            guess = Path(abs_path)
            for parent in guess.parents:
                cand = parent.joinpath(*parts[:-1], class_name + ".java")
                if cand.is_file():
                    target = index.ensure_file(cand)
                    break
        bindings[class_name] = ImportBinding(
            class_name, "named", class_name, target)
    return bindings


_JAVA_TEST_ANN = ("Test", "ParameterizedTest", "RepeatedTest",
                  "TestFactory", "TestTemplate")
_CSHARP_TEST_ATTR = ("Fact", "Theory", "Test", "TestCase",
                     "TestCaseSource", "DataTestMethod", "TestMethod")


def scan_brace(source: str, rel: str, language: str,
               helpers: HelperIndex | dict[str, HelperFn] | None = None,
               abs_path: str | None = None) -> FileResult:
    """Java (Selenium/TestNG/JUnit/REST Assured) or C#
    (NUnit/xUnit/Playwright .NET) test file."""
    framework = "Java" if language == "java" else "C#"
    result = FileResult(path=rel, language=language, framework=framework)
    code, comments = _split_comments(source)
    code_lines = _line_starts(code)
    comment_lines = _line_starts(comments)
    bindings: dict[str, ImportBinding] = {}
    if isinstance(helpers, HelperIndex) and abs_path:
        bindings = parse_imports(helpers, abs_path, source)

    for m in re.finditer(r"\bassert\w*\s*\(|\bAssert\s*\.\s*\w+\s*\(",
                         comments):
        result.commented_assertions += 1
        result.findings.append(Finding(
            "commented_assertion", _line_at(comment_lines, m.start()),
            "a check is commented out, so it protects nothing"))
    sleep_res = [(r"\bThread\s*\.\s*sleep\s*\(", "Thread.sleep")]
    if language == "csharp":
        sleep_res = [(r"\bThread\s*\.\s*Sleep\s*\(", "Thread.Sleep"),
                     (r"\bTask\s*\.\s*Delay\s*\(", "Task.Delay")]
    for pattern, label in sleep_res:
        for m in re.finditer(pattern, code):
            result.hard_sleeps += 1
            result.findings.append(Finding(
                "hard_sleep", _line_at(code_lines, m.start()),
                f"hard sleep ({label}) — wait for the thing you "
                "need instead"))

    # Class-level skip: @Disabled / [Ignore] just before the class.
    class_skipped = bool(re.search(
        r"(?:@(?:Disabled|Ignore)|\[\s*(?:Ignore|Explicit)[^\]]*\])"
        r"(?:\s*\([^)]*\))?\s*(?:public\s+|internal\s+)?"
        r"(?:final\s+|sealed\s+|abstract\s+)?class\b", code))

    methods = _brace_methods(code)
    for name, decl, body, brace in methods:
        # Annotations/attributes immediately above the declaration.
        window = code[max(0, decl - 600):decl]
        tail = window[window.rfind("}") + 1:] if "}" in window else window
        tail += code[decl:brace]  # annotations are part of the match
        if language == "java":
            anns = re.findall(r"@(\w+)", tail)
            is_test = any(a in _JAVA_TEST_ANN for a in anns)
            skipped = class_skipped or any(
                a in ("Disabled", "Ignore") for a in anns)
        else:
            attrs = re.findall(r"\[\s*(\w+)", tail)
            is_test = any(a in _CSHARP_TEST_ATTR for a in attrs)
            skipped = class_skipped or "Ignore" in attrs \
                or bool(re.search(r"\bSkip\s*=", tail))
        if not is_test:
            continue
        line = _line_at(code_lines, decl)
        tc = TestCase(name=name, line=line, skipped=skipped)
        if skipped:
            result.skipped += 1
            result.findings.append(Finding(
                "skipped", line, f"test is skipped: {name}"))
        found = _count_brace_assertions(body, language)
        tc.strong, tc.medium, tc.weak = found.strong, found.medium, found.weak
        tc.snapshot_assertions = found.snapshot
        tc.mock_assertions = found.mock
        tc.assertions = found.total
        _credit_helpers(tc, body, helpers, bindings=bindings,
                        own_file=abs_path, language=language)
        result.tests.append(tc)
        if not skipped and tc.assertions == 0:
            result.findings.append(Finding(
                "no_assertions", line, f"test checks nothing: {name}"))
        elif not skipped and tc.strong == 0 and tc.medium == 0:
            result.findings.append(Finding(
                "weak_only", line,
                f"test only checks that things exist: {name}"))
        if not skipped and tc.mock_assertions \
                and tc.mock_assertions >= tc.assertions:
            result.findings.append(Finding(
                "mock_only", line,
                f"test only checks the mock was called: {name} — "
                "that proves code talked to a fake, not that the "
                "result was right"))
    result.tests.sort(key=lambda t: t.line)
    result.findings.sort(key=lambda f: (f.line, f.kind))
    return result


# ------------------------------------------------------------- BDD/Cucumber
#
# A scenario that never says what "correct" looks like (no Then step)
# protects nothing, however busy its Given/When steps are. Step
# definitions in TS/Java/Python earn assertion credit when their text
# pattern matches a scenario step.

@dataclass
class StepDef:
    pattern: str
    regex: re.Pattern
    path: str
    strong: int = 0
    medium: int = 0
    weak: int = 0

    @property
    def assertions(self) -> int:
        return self.strong + self.medium + self.weak


def _step_regex(pattern: str) -> re.Pattern:
    """Cucumber expression / plain text / regex literal -> regex."""
    text = pattern.strip()
    if len(text) >= 2 and text.startswith("/") and text.endswith("/"):
        try:
            return re.compile(text[1:-1])
        except re.error:
            text = text[1:-1]
    if text.startswith("^") and text.endswith("$") and "(" in text:
        try:
            return re.compile(text)
        except re.error:
            pass
    out, i = [], 0
    for m in re.finditer(r"\{(string|int|float|word|)\}", text):
        out.append(re.escape(text[i:m.start()]))
        kind = m.group(1)
        out.append({"string": r"(?:\"[^\"]*\"|'[^']*')",
                    "int": r"-?\d+", "float": r"-?[\d.]+",
                    "word": r"\S+", "": r".+?"}[kind])
        i = m.end()
    out.append(re.escape(text[i:]))
    return re.compile("^" + "".join(out) + "$")


def _step_defs_in_source(source: str, rel: str,
                         language: str) -> list[StepDef]:
    defs: list[StepDef] = []
    if language in ("typescript", "javascript"):
        code, _ = _split_comments(source)
        for m in re.finditer(
                r"\b(?:Given|When|Then|And|But|defineStep)\s*\(\s*"
                r"(?:'([^'\n]*)'|\"([^\"\n]*)\"|`([^`\n]*)`|(/[^/\n]+/))",
                code):
            pattern = next(g for g in m.groups() if g is not None)
            brace = code.find("{", m.end())
            body = _brace_body(code, brace) if brace != -1 else ""
            found = _count_ts_assertions(body)
            defs.append(StepDef(pattern, _step_regex(pattern), rel,
                                found.strong, found.medium, found.weak))
    elif language == "java":
        code, _ = _split_comments(source)
        for m in re.finditer(
                r"@(?:Given|When|Then|And|But)\s*\(\s*\"([^\"]*)\"\s*\)",
                code):
            pattern = m.group(1)
            brace = code.find("{", m.end())
            body = _brace_body(code, brace) if brace != -1 else ""
            found = _count_java_assertions(body)
            defs.append(StepDef(pattern, _step_regex(pattern), rel,
                                found.strong, found.medium, found.weak))
    elif language == "python":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return defs
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not dec.args:
                    continue
                func_name = dec.func.id if isinstance(dec.func, ast.Name) \
                    else getattr(dec.func, "attr", "")
                if func_name.lower() not in ("given", "when", "then",
                                             "and", "but", "step"):
                    continue
                arg = dec.args[0]
                if not (isinstance(arg, ast.Constant)
                        and isinstance(arg.value, str)):
                    continue
                segment = ast.get_source_segment(source, node) or ""
                strong = medium = weak = 0
                try:
                    report = score_oracle(segment)
                    strong = report.exact_value_count
                    weak = report.weak_count
                    medium = max(0, report.assertion_count - strong - weak)
                except SyntaxError:
                    pass
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) \
                            and isinstance(sub.func, ast.Attribute) \
                            and sub.func.attr.startswith("assert"):
                        strong += 1
                defs.append(StepDef(arg.value, _step_regex(arg.value),
                                    rel, strong, medium, weak))
    return defs


def build_step_index(root: Path,
                     config: Config | None = None) -> list[StepDef]:
    base = root if root.is_dir() else root.parent
    defs: list[StepDef] = []
    for path in discover_helpers(root, config):
        language = is_helper_file(path) or is_test_file(path)
        if language not in ("typescript", "javascript", "java",
                            "python"):
            continue
        try:
            source = _read(path)
            rel = path.relative_to(base).as_posix()
        except (OSError, ValueError):
            continue
        defs.extend(_step_defs_in_source(source, rel, language))
    return defs


_STEP_RE = re.compile(r"^(Given|When|Then|And|But|\*)\s+(.*\S)\s*$")


def scan_feature(source: str, rel: str,
                 step_defs: list[StepDef] | None = None) -> FileResult:
    result = FileResult(path=rel, language="gherkin",
                        framework="Cucumber")
    step_defs = step_defs or []
    background: list[tuple[str, str]] = []
    scenarios: list[dict] = []
    current: dict | None = None
    pending_tags: list[str] = []
    in_background = False
    for lineno, raw in enumerate(source.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            pending_tags += line.split()
            continue
        if line.lower().startswith("background:"):
            in_background, current = True, None
            continue
        m = re.match(r"Scenario(?: Outline)?\s*:\s*(.*)", line, re.I)
        if m:
            in_background = False
            current = {"name": m.group(1) or "(unnamed scenario)",
                       "line": lineno, "steps": list(background),
                       "tags": pending_tags}
            pending_tags = []
            scenarios.append(current)
            continue
        if re.match(r"(Feature|Rule|Examples?)\s*:", line, re.I) \
                or line.startswith("|") or line.startswith('"""'):
            continue
        sm = _STEP_RE.match(line)
        if sm:
            step = (sm.group(1), sm.group(2))
            if in_background:
                background.append(step)
            elif current is not None:
                current["steps"].append(step)
    for scenario in scenarios:
        skipped = any(tag.lower() in ("@ignore", "@skip", "@disabled")
                      for tag in scenario["tags"])
        tc = TestCase(name=scenario["name"], line=scenario["line"],
                      skipped=skipped)
        if skipped:
            result.skipped += 1
            result.findings.append(Finding(
                "skipped", scenario["line"],
                f"scenario is skipped: {scenario['name']}"))
        keyword = None
        has_then = False
        for step_keyword, text in scenario["steps"]:
            if step_keyword in ("Given", "When", "Then"):
                keyword = step_keyword
            effective = keyword or step_keyword
            if effective == "Then":
                has_then = True
            for step_def in step_defs:
                if step_def.regex.match(text):
                    if step_def.assertions:
                        tc.assertions += step_def.assertions
                        tc.strong += step_def.strong
                        tc.medium += step_def.medium
                        tc.weak += step_def.weak
                        tc.helper_assertions += step_def.assertions
                        if step_def.pattern not in tc.helper_calls:
                            tc.helper_calls.append(step_def.pattern)
                        tc.helper_credits.append({
                            "name": step_def.pattern, "source": "name",
                            "file": step_def.path,
                            "assertions": step_def.assertions})
                    break
        if not skipped and not has_then:
            result.findings.append(Finding(
                "no_then", scenario["line"],
                f"scenario never checks the outcome (no Then step): "
                f"{scenario['name']}"))
        elif not skipped and tc.assertions == 0:
            # A Then exists, but no step definition with a check was
            # found in the scanned folder: outcome stated, not verified.
            tc.assertions = 1
            tc.weak = 1
            result.findings.append(Finding(
                "weak_only", scenario["line"],
                f"scenario has a Then step, but no step definition "
                f"with a check was found for it: {scenario['name']}"))
        elif not skipped and tc.strong == 0 and tc.medium == 0 \
                and tc.assertions:
            result.findings.append(Finding(
                "weak_only", scenario["line"],
                f"scenario only checks that things exist: "
                f"{scenario['name']}"))
        if not skipped and not has_then and tc.assertions == 0:
            result.findings.append(Finding(
                "no_assertions", scenario["line"],
                f"scenario checks nothing: {scenario['name']}"))
        result.tests.append(tc)
    result.findings.sort(key=lambda f: (f.line, f.kind))
    return result



# ------------------------------------------------------------------- driver

def scan_path(root: str | Path,
              config: Config | None = None,
              only_files: list[Path] | None = None,
              scope: str | None = None) -> ScanResult:
    """Scan a suite. With only_files (diff mode), score just those test
    files — helpers/imports are still resolved against the whole tree."""
    root_path = Path(root)
    cfg = config or Config()
    result = ScanResult(root=str(root), risky_min=cfg.risky_min,
                        trustworthy_min=cfg.trustworthy_min, scope=scope)
    base = root_path if root_path.is_dir() else root_path.parent
    helpers = build_helper_index_full(root_path, cfg)
    step_defs = build_step_index(root_path, cfg)
    paths = discover(root_path, cfg) if only_files is None \
        else sorted(only_files, key=lambda p: p.as_posix())
    for path in paths:
        language = is_test_file(path) or "unknown"
        try:
            rel = path.relative_to(base).as_posix() if root_path.is_dir() \
                else path.name
        except ValueError:
            rel = path.as_posix()
        try:
            source = _read(path)
        except (OSError, ValueError) as exc:
            fr = FileResult(path=rel, language=language,
                            framework=framework_for(path), error=str(exc))
            result.files.append(fr)
            continue
        try:
            abs_path = str(path.resolve())
        except OSError:
            abs_path = None
        if language == "python":
            fr = scan_python(source, rel, helpers, abs_path=abs_path)
        elif language in ("java", "csharp"):
            fr = scan_brace(source, rel, language, helpers,
                            abs_path=abs_path)
        elif language == "gherkin":
            fr = scan_feature(source, rel, step_defs)
        else:
            fr = scan_ts(source, rel, language, helpers, abs_path=abs_path,
                         framework=framework_for(path, source))
        keywords = cfg.risk_keywords or DEFAULT_RISK_KEYWORDS
        matched = _risk_matches(rel, keywords)
        for t in fr.tests:
            for kw in _risk_matches(t.name, keywords):
                if kw not in matched:
                    matched.append(kw)
        fr.risk_keywords = matched
        result.files.append(fr)
    result.files.sort(key=lambda f: f.path)
    return result
