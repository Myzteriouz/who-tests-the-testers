"""Who Tests the Testers — toolkit for trusting AI-generated tests."""
from .heal_audit import HealRecord, audit_from_dicts, audit_heals, classify_heal
from .judge_eval import evaluate_judge
from .oracle import OracleReport, score_file, score_oracle
from .trust_routing import route_many, route_test

__version__ = "0.1.0"
__all__ = [
    "HealRecord", "OracleReport", "audit_from_dicts", "audit_heals",
    "classify_heal", "evaluate_judge", "route_many", "route_test",
    "score_file", "score_oracle", "__version__",
]
