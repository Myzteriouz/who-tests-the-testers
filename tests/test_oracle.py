from who_tests_the_testers.oracle import score_oracle

def test_exact_value_scores_high():
    r = score_oracle("def test_total():\n    assert total([100, 50]) == 157.5\n")
    assert r.score == 1.0 and r.exact_value_count == 1

def test_weak_oracle_flagged():
    r = score_oracle("def test_total():\n    assert total([100]) > 0\n")
    assert r.score == 0.0 and r.weak_count == 1
    assert any(f.kind == "weak_oracle" for f in r.findings)

def test_tautology_detected():
    r = score_oracle("def test_sort():\n    x = sort([3,1])\n    assert x == x\n")
    assert any(f.kind == "tautology" for f in r.findings)

def test_no_assertions():
    r = score_oracle("def test_login():\n    login('a', 'b')\n")
    assert r.score == 0.0 and r.assertion_count == 0

def test_mock_signal():
    src = "def test_pay(mocker):\n    mocker.patch('pay.charge', return_value=True)\n    assert charge(card) == True\n"
    r = score_oracle(src)
    assert any(f.kind == "mock_signal" for f in r.findings)

def test_mixed_assertions_partial_score():
    src = "def test_x():\n    assert f() == 2\n    assert g() is not None\n"
    r = score_oracle(src)
    assert r.assertion_count == 2 and 0 < r.score < 1
