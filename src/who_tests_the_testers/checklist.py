"""`wttt checklist` — the "break it on purpose" checklist.

A green suite proves nothing until you have seen it go red. This turns
a scan into concrete steps: pick the tests that matter most (money,
login, data — and the ones that check nothing), break one thing each,
and confirm the test notices. Like testing a smoke alarm with a match.
"""
from __future__ import annotations

from .report import FOOTER
from .scanner import ScanResult

_BREAK_IDEAS = [
    (("payment", "checkout", "billing", "invoice", "price", "total",
      "discount", "cart", "order"),
     "Change the money: add a small amount to the total, or stop the "
     "discount from applying. The test should go red on the exact amount."),
    (("login", "auth", "password", "sign in", "session", "token"),
     "Let a wrong password in (or skip the session check). The test "
     "should go red — if it stays green, anyone could walk in."),
    (("search", "filter", "list", "results"),
     "Return the wrong results, or none at all. The test should go red "
     "on what it shows, not just that something showed."),
    (("profile", "account", "data", "user", "record", "save", "update"),
     "Show another user's data, or save the wrong value. The test "
     "should go red on the actual saved/shown value."),
    (("delete", "remove"),
     "Make delete silently do nothing. The test should go red when the "
     "thing is still there."),
    (("email", "notification", "message"),
     "Stop the email/message from being sent. The test should go red."),
]
_GENERIC_BREAK = ("Break the one thing this test is named after: change "
                  "the displayed value, remove a validation, or make the "
                  "action silently do nothing. The test should go red.")


def _break_idea(path: str, name: str) -> str:
    haystack = f"{path} {name}".lower()
    for keywords, idea in _BREAK_IDEAS:
        if any(k in haystack for k in keywords):
            return idea
    return _GENERIC_BREAK


def _why(path: str, test, risk_keywords: list[str]) -> str:
    reasons = []
    if risk_keywords:
        reasons.append("needs human eyes ("
                       + ", ".join(risk_keywords) + ")")
    if test.assertions == 0:
        reasons.append("checks nothing at all right now")
    elif test.strong == 0 and test.medium == 0:
        reasons.append("only checks that things exist")
    elif test.strong == 0:
        reasons.append("no check pins down an exact result")
    else:
        reasons.append("important flow — prove it can go red")
    return "; ".join(reasons)


def render_checklist(result: ScanResult, limit: int = 8) -> str:
    candidates = []
    for f in result.files:
        for t in f.tests:
            if t.skipped:
                continue
            risk = 1 if f.risk_keywords else 0
            candidates.append((-risk, t.score, f.path, t.line, f, t))
    candidates.sort(key=lambda c: (c[0], c[1], c[2], c[3]))
    picked = candidates[:limit]

    lines = [
        "# Break it on purpose — your checklist",
        "",
        f"Suite trust score: **{result.score:.0f}/100 ({result.band})**. "
        "A green suite proves nothing until you have seen it go red. "
        "Work through these one at a time — money/login/data tests "
        "first, then the weakest checks.",
        "",
        "**Safety first:** do this on a branch or test environment, "
        "never production. One break at a time, and undo it before "
        "moving on.",
        "",
    ]
    if not picked:
        lines += ["No running tests found to check. Add a test first, "
                  "then come back.", "", f"*{FOOTER}*", ""]
        return "\n".join(lines)
    for i, (_, _, path, line, f, t) in enumerate(picked, 1):
        lines += [
            f"## {i}. `{path}:{line}` — {t.name}",
            "",
            f"Why this one: {_why(path, t, f.risk_keywords)}.",
            "",
            f"- [ ] **Break it:** {_break_idea(path, t.name)}",
            "- [ ] **Run just this test.** It must go **red**. "
            "If it stays green, the test was not protecting you — "
            "strengthen its check to an exact result (this amount, "
            "this message, this URL) and repeat.",
            "- [ ] **Undo the break** and run it again. It must go "
            "**green**. Red-then-green is the proof.",
            "- [ ] Note the result: ☐ caught it  ☐ stayed green (fix "
            "needed)  ☐ flaky (passed on re-run)",
            "",
        ]
    lines += [
        "## When you are done",
        "",
        "Re-run `wttt scan` on the suite. Every test you fixed should "
        "lift the score — and now the green actually means something.",
        "",
        f"*{FOOTER}*",
        "",
    ]
    return "\n".join(lines)
