from who_tests_the_testers.trust_routing import route_test

STRONG = {d: 0.95 for d in ("oracle_validity", "traceability", "spec_alignment",
                             "mutation_adequacy", "hallucination_resistance", "reproducibility")}

def test_auto_accept():
    assert route_test(STRONG)["route"] == "auto-accept"

def test_fatal_gate_rejects():
    scores = dict(STRONG, oracle_validity=0.1)
    out = route_test(scores)
    assert out["route"] == "reject" and "fatal gate" in out["reasons"][0]

def test_mid_scores_human_review():
    scores = {d: 0.6 for d in STRONG}
    assert route_test(scores)["route"] == "human-review"

def test_missing_scores_human_review():
    assert route_test({"oracle_validity": 0.9})["route"] == "human-review"
