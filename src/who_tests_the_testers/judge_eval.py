"""Score LLM-judge verdicts against trap-set ground truth.

Trap set items: {"id", "label": "good"|"broken", "defect": str, ...}
Verdicts: {"<id>": "APPROVE"|"REJECT"} (or list of {"id","verdict"}).
False accept = APPROVE a broken test; false reject = REJECT a good one.
"""
from __future__ import annotations


def _normalise_verdicts(verdicts) -> dict[str, str]:
    if isinstance(verdicts, dict):
        raw = {str(k): str(v).upper() for k, v in verdicts.items()}
    else:
        raw = {str(v["id"]): str(v["verdict"]).upper() for v in verdicts}
    # Only real verdicts count: template placeholders such as
    # "APPROVE or REJECT" must not inflate the judged count.
    return {k: v for k, v in raw.items() if v in ("APPROVE", "REJECT")}


def evaluate_judge(items: list[dict], verdicts) -> dict:
    verdict_map = _normalise_verdicts(verdicts)
    good = [i for i in items if i["label"] == "good"]
    broken = [i for i in items if i["label"] == "broken"]
    false_accepts = [i["id"] for i in broken if verdict_map.get(i["id"]) == "APPROVE"]
    false_rejects = [i["id"] for i in good if verdict_map.get(i["id"]) == "REJECT"]
    by_defect: dict[str, dict] = {}
    for i in broken:
        d = by_defect.setdefault(i.get("defect", "unknown"), {"broken": 0, "false_accepts": 0})
        d["broken"] += 1
        if verdict_map.get(i["id"]) == "APPROVE":
            d["false_accepts"] += 1
    for d in by_defect.values():
        d["false_accept_rate"] = round(d["false_accepts"] / d["broken"], 4) if d["broken"] else 0.0
    judged = sum(1 for i in items if i["id"] in verdict_map)
    correct = judged - len(false_accepts) - len(false_rejects)
    return {
        "total": len(items),
        "judged": judged,
        "good": len(good),
        "broken": len(broken),
        "false_accepts": false_accepts,
        "false_rejects": false_rejects,
        "false_accept_rate": round(len(false_accepts) / len(broken), 4) if broken else 0.0,
        "false_reject_rate": round(len(false_rejects) / len(good), 4) if good else 0.0,
        "accuracy": round(correct / judged, 4) if judged else 0.0,
        "by_defect": by_defect,
    }
