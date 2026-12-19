from who_tests_the_testers.judge_eval import evaluate_judge

ITEMS = [
    {"id": "1", "label": "good", "defect": "none"},
    {"id": "2", "label": "broken", "defect": "weak_oracle"},
    {"id": "3", "label": "broken", "defect": "weak_oracle"},
    {"id": "4", "label": "broken", "defect": "tautology"},
]

def test_false_accept_rate():
    out = evaluate_judge(ITEMS, {"1": "APPROVE", "2": "APPROVE", "3": "REJECT", "4": "REJECT"})
    assert out["false_accept_rate"] == round(1/3, 4)
    assert out["false_reject_rate"] == 0.0
    assert out["by_defect"]["weak_oracle"]["false_accept_rate"] == 0.5

def test_perfect_judge():
    out = evaluate_judge(ITEMS, {"1": "APPROVE", "2": "REJECT", "3": "REJECT", "4": "REJECT"})
    assert out["accuracy"] == 1.0

def test_list_verdicts():
    out = evaluate_judge(ITEMS, [{"id": "1", "verdict": "REJECT"}])
    assert out["false_reject_rate"] == 1.0
