"""Heal-audit: classify self-healing repairs and compute masking rate.

A heal is replayed against a broken build (must FAIL) and a fixed
build (must PASS):
- correct:  fails on broken, passes on fixed, assertions unchanged
- benign:   fails on broken, passes on fixed, assertions changed
            (needs review, but still detects the fault)
- masking:  passes on the broken build — the heal hid a regression
- broken_heal: fails on the fixed build too (heal did not repair)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class HealError(ValueError):
    """Plain-language error when a heals file cannot be read."""


@dataclass
class HealRecord:
    test_id: str
    healed: bool
    passes_on_broken: bool | None = None
    passes_on_fixed: bool | None = None
    assertion_changed: bool = False


def classify_heal(record: HealRecord) -> str:
    if not record.healed:
        return "not_healed"
    if record.passes_on_broken:
        return "masking"
    if record.passes_on_fixed is False:
        return "broken_heal"
    if record.passes_on_broken is False and record.passes_on_fixed:
        return "benign" if record.assertion_changed else "correct"
    return "unclassified"


def audit_heals(records: list[HealRecord]) -> dict:
    counts: dict[str, int] = {}
    per_test = {}
    for r in records:
        label = classify_heal(r)
        per_test[r.test_id] = label
        counts[label] = counts.get(label, 0) + 1
    healed = sum(1 for r in records if r.healed)
    total = len(records)
    return {
        "total": total,
        "healed": healed,
        "heal_rate": round(healed / total, 4) if total else 0.0,
        "masking_rate": round(counts.get("masking", 0) / healed, 4) if healed else 0.0,
        "counts": counts,
        "per_test": per_test,
    }


def audit_from_dicts(items: list[dict]) -> dict:
    return audit_heals([HealRecord(**{k: v for k, v in i.items()
                                       if k in HealRecord.__dataclass_fields__}) for i in items])


def summarise_heals(audit: dict) -> dict:
    """Report-ready heal summary with a plain-language verdict."""
    counts = audit.get("counts", {})
    masking = counts.get("masking", 0)
    healed = audit.get("healed", 0)
    masking_tests = [tid for tid, label in
                     audit.get("per_test", {}).items()
                     if label == "masking"]
    if not healed:
        verdict = ("No self-heals recorded. Either healing is off, or "
                   "nobody is logging it — a heal nobody sees is a bug "
                   "nobody filed.")
    elif not masking:
        verdict = (f"{healed} heal(s), none hid a bug. Healing is "
                   "helping, not hiding — keep showing every heal in "
                   "the report so it stays that way.")
    else:
        verdict = (f"{masking} of {healed} heal(s) passed on a broken "
                   "build — the heal hid a real bug and the suite "
                   "stayed green. That is the dangerous kind of green.")
    return {
        "total": audit.get("total", 0),
        "healed": healed,
        "heal_rate_percent": round(100.0 * audit.get("heal_rate", 0.0), 1),
        "masking": masking,
        "masking_rate_percent": round(
            100.0 * audit.get("masking_rate", 0.0), 1),
        "masking_tests": masking_tests,
        "counts": counts,
        "verdict": verdict,
    }


def load_heals_file(path: str | Path) -> dict:
    """Read a heals JSON file and return the report-ready summary.
    Accepts a list of records or {"records": [...]}."""
    p = Path(path)
    if not p.is_file():
        raise HealError(f"Heals file not found: {path}")
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig",
                                      errors="replace"))
    except json.JSONDecodeError as exc:
        raise HealError(
            f"Could not read {path} as JSON ({exc.msg} at line "
            f"{exc.lineno}). Expected a list of heal records, each "
            "with test_id and healed.") from exc
    items = data.get("records") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise HealError(
            f"{path} does not contain heal records. Expected a JSON "
            "list like [{\"test_id\": \"login\", \"healed\": true, "
            "\"passes_on_broken\": false, \"passes_on_fixed\": true}].")
    for i, item in enumerate(items):
        if not isinstance(item, dict) or "test_id" not in item \
                or "healed" not in item:
            raise HealError(
                f"Heal record #{i + 1} in {path} is missing test_id "
                "or healed. Each record needs at least those two.")
    return summarise_heals(audit_from_dicts(items))
