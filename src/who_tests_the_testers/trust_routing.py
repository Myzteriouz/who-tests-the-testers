"""Trust routing: auto-accept / human-review / reject generated tests.

Dimension scores (0..1): oracle_validity, traceability,
spec_alignment, mutation_adequacy, hallucination_resistance,
reproducibility. Fatal-flaw gates: any gated dimension below its
floor rejects regardless of the aggregate. Aggregate is a geometric
mean so one weak dimension cannot be averaged away.
"""
from __future__ import annotations

import math

DIMENSIONS = (
    "oracle_validity", "traceability", "spec_alignment",
    "mutation_adequacy", "hallucination_resistance", "reproducibility",
)
GATES = {"oracle_validity": 0.3, "hallucination_resistance": 0.3, "reproducibility": 0.2}
AUTO_ACCEPT = 0.8
HUMAN_REVIEW = 0.5


def route_test(scores: dict) -> dict:
    missing = [d for d in DIMENSIONS if d not in scores]
    if missing:
        return {"route": "human-review", "trust_index": None,
                "reasons": [f"missing dimension scores: {', '.join(missing)}"]}
    reasons = []
    for dim, floor in GATES.items():
        if scores[dim] < floor:
            reasons.append(f"fatal gate: {dim}={scores[dim]} < {floor}")
    if reasons:
        return {"route": "reject", "trust_index": 0.0, "reasons": reasons}
    values = [max(min(float(scores[d]), 1.0), 0.0) for d in DIMENSIONS]
    index = math.exp(sum(math.log(max(v, 1e-9)) for v in values) / len(values))
    if index >= AUTO_ACCEPT:
        route = "auto-accept"
    elif index >= HUMAN_REVIEW:
        route = "human-review"
    else:
        route = "reject"
    weakest = DIMENSIONS[values.index(min(values))]
    reasons.append(f"trust_index={index:.3f}; weakest dimension: {weakest}")
    return {"route": route, "trust_index": round(index, 4), "reasons": reasons}


def route_many(items: list[dict]) -> list[dict]:
    return [{"id": i.get("id"), **route_test(i.get("scores", i))} for i in items]
