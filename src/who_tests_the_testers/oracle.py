"""Oracle-strength scoring for Python test code (AST-based).

Scores how strongly a test's assertions pin down expected behaviour:
exact-value assertions score high; weak checks (``assert x > 0``,
``assert x is not None``), tautologies (``assert x == x``) and
mocked-system-under-test signals score low / are flagged.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class Finding:
    kind: str
    line: int
    detail: str


@dataclass
class OracleReport:
    score: float  # 0..1
    assertion_count: int
    exact_value_count: int
    weak_count: int
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "score": round(self.score, 4),
            "assertion_count": self.assertion_count,
            "exact_value_count": self.exact_value_count,
            "weak_count": self.weak_count,
            "findings": [vars(f) for f in self.findings],
        }


def _is_constant(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant)


def _dump(node: ast.AST) -> str:
    return ast.dump(node)


def _classify_assert(node: ast.Assert, findings: list[Finding]) -> str:
    """Return 'exact', 'weak', 'tautology' or 'other'."""
    test = node.test
    line = getattr(node, "lineno", 0)
    # Tautology: x == x, x in [True, False] style handled below
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, right = test.left, test.comparators[0]
        op = test.ops[0]
        if isinstance(op, ast.Eq) and _dump(left) == _dump(right):
            findings.append(Finding("tautology", line, "asserts a value equals itself"))
            return "tautology"
        if isinstance(op, ast.In) and isinstance(right, ast.List):
            vals = {e.value for e in right.elts if isinstance(e, ast.Constant)}
            if vals >= {True, False}:
                findings.append(Finding("tautology", line, "asserts membership in [True, False]"))
                return "tautology"
        if isinstance(op, ast.Eq) and (_is_constant(left) or _is_constant(right)):
            return "exact"
        if isinstance(op, (ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.NotEq)):
            findings.append(Finding("weak_oracle", line, "inequality assertion does not pin the expected value"))
            return "weak"
        if isinstance(op, (ast.Is, ast.IsNot)) and _is_constant(right) and right.value is None:
            findings.append(Finding("weak_oracle", line, "only checks value is/is-not None"))
            return "weak"
        if isinstance(op, ast.Eq):
            return "exact"
    if isinstance(test, ast.Call):
        # assert len(x) >= 0 style is a Compare; bare call = truthiness
        findings.append(Finding("weak_oracle", line, "bare truthiness assertion"))
        return "weak"
    if isinstance(test, ast.Name) or isinstance(test, ast.Attribute):
        findings.append(Finding("weak_oracle", line, "bare truthiness assertion"))
        return "weak"
    if isinstance(test, ast.BoolOp):
        kinds = [_classify_assert(ast.Assert(test=v, msg=None), []) for v in test.values]
        if "exact" in kinds:
            return "exact"
        findings.append(Finding("weak_oracle", line, "compound assertion without an exact-value check"))
        return "weak"
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "other"
    return "other"


def score_oracle(source: str) -> OracleReport:
    """Score the oracle strength of Python test source code."""
    tree = ast.parse(source)
    findings: list[Finding] = []
    exact = weak = total = 0
    mock_signals = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            total += 1
            kind = _classify_assert(node, findings)
            if kind == "exact":
                exact += 1
            elif kind in ("weak", "tautology"):
                weak += 1
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name in ("patch", "MagicMock", "Mock", "mock"):
                mock_signals += 1
                findings.append(Finding("mock_signal", node.lineno,
                                        f"mocking call '{name}' — verify the system under test is not mocked away"))
    if total == 0:
        findings.append(Finding("no_assertions", 0, "no assert statements found"))
        return OracleReport(0.0, 0, 0, 0, findings)
    # Exact assertions earn full credit, 'other' half, weak/tautology none.
    other = total - exact - weak
    score = (exact + 0.5 * other) / total
    if mock_signals and exact == 0:
        score *= 0.5
    return OracleReport(min(score, 1.0), total, exact, weak, findings)


def score_file(path: str) -> OracleReport:
    with open(path, encoding="utf-8") as fh:
        return score_oracle(fh.read())
