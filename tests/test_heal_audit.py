from who_tests_the_testers.heal_audit import HealRecord, audit_heals, classify_heal

def test_correct_heal():
    assert classify_heal(HealRecord("t1", True, False, True)) == "correct"

def test_masking_heal():
    assert classify_heal(HealRecord("t2", True, True, True)) == "masking"

def test_benign_heal_assertion_changed():
    assert classify_heal(HealRecord("t3", True, False, True, True)) == "benign"

def test_broken_heal():
    assert classify_heal(HealRecord("t4", True, False, False)) == "broken_heal"

def test_rates():
    records = [
        HealRecord("a", True, False, True),
        HealRecord("b", True, True, True),
        HealRecord("c", True, False, True, True),
        HealRecord("d", False),
    ]
    out = audit_heals(records)
    assert out["heal_rate"] == 0.75
    assert out["masking_rate"] == round(1/3, 4)
