import json
from who_tests_the_testers.cli import main

def test_cli_score_oracle(tmp_path, capsys):
    f = tmp_path / "test_sample.py"
    f.write_text("def test_x():\n    assert f() == 2\n")
    assert main(["score-oracle", str(f)]) == 0
    assert json.loads(capsys.readouterr().out)["score"] == 1.0

def test_cli_route(tmp_path, capsys):
    f = tmp_path / "scores.json"
    f.write_text(json.dumps({d: 0.95 for d in ("oracle_validity", "traceability",
        "spec_alignment", "mutation_adequacy", "hallucination_resistance", "reproducibility")}))
    assert main(["route", str(f)]) == 0
    assert json.loads(capsys.readouterr().out)["route"] == "auto-accept"

def test_cli_judge_eval(tmp_path, capsys):
    trap = tmp_path / "trap.json"; verdicts = tmp_path / "v.json"
    trap.write_text(json.dumps({"items": [{"id": "1", "label": "broken", "defect": "weak_oracle"}]}))
    verdicts.write_text(json.dumps({"1": "APPROVE"}))
    assert main(["judge-eval", str(trap), str(verdicts)]) == 0
    assert json.loads(capsys.readouterr().out)["false_accept_rate"] == 1.0

def test_cli_heal_audit(tmp_path, capsys):
    f = tmp_path / "heals.json"
    f.write_text(json.dumps([{"test_id": "a", "healed": True,
                               "passes_on_broken": True, "passes_on_fixed": True}]))
    assert main(["heal-audit", str(f)]) == 0
    assert json.loads(capsys.readouterr().out)["masking_rate"] == 1.0
