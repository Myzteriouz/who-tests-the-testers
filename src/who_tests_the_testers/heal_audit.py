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

from dataclasses import dataclass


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
