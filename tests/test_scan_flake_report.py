import json

import pytest

from who_tests_the_testers.cli import main
from who_tests_the_testers.flake import FlakeError, analyse_flake
from who_tests_the_testers.report import render_html, render_json, render_md
from who_tests_the_testers.scanner import band_for, scan_path, scan_ts

STRONG = """
import { test, expect } from '@playwright/test';
test('total is exact', async ({ page }) => {
  await expect(page.getByTestId('total')).toHaveText('₹1,499.00');
  expect(response.status()).toBe(201);
});
"""

WEAK = """
import { test, expect } from '@playwright/test';
test('page loads', async ({ page }) => {
  await expect(page.getByRole('button')).toBeVisible();
});
test('checks nothing', async ({ page }) => {
  await page.goto('/x');
});
test('tautology', async () => { expect(true).toBe(true); });
"""


def write(tmp_path, name, text):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_strong_classification():
    fr = scan_ts(STRONG, "a.spec.ts", "typescript")
    assert fr.tests[0].strong == 2
    assert fr.score == 100


def test_weak_zero_and_tautology():
    fr = scan_ts(WEAK, "a.spec.ts", "typescript")
    kinds = {f.kind for f in fr.findings}
    assert "weak_only" in kinds and "no_assertions" in kinds
    assert fr.tests[0].weak == 1
    assert fr.tests[2].weak == 1  # expect(true) is weak, not strong


def test_sleeps_skips_only_commented():
    src = """
    test('a', async ({ page }) => {
      await page.waitForTimeout(2000);
      // expect(page.getByText('hi')).toBeVisible();
      await expect(page.getByText('hi')).toBeVisible();
    });
    test.skip('b', async () => {});
    test.only('c', async () => { expect(1).toBe(1); });
    """
    fr = scan_ts(src, "a.spec.ts", "typescript")
    assert fr.hard_sleeps == 1
    assert fr.skipped == 1
    assert fr.only_count == 1
    assert fr.commented_assertions == 1


def test_medium_visible_with_text():
    src = "test('a', async ({page}) => { await expect(page.getByText('Welcome')).toBeVisible(); });"
    fr = scan_ts(src, "a.spec.ts", "typescript")
    assert fr.tests[0].medium == 1


def test_bands():
    assert band_for(0) == "Fragile"
    assert band_for(39.9) == "Fragile"
    assert band_for(40) == "Risky"
    assert band_for(74.9) == "Risky"
    assert band_for(75) == "Trustworthy"
    assert band_for(100) == "Trustworthy"


def test_scan_dir_skips_node_modules_and_python(tmp_path):
    write(tmp_path, "checkout.spec.ts", STRONG)
    write(tmp_path, "node_modules/pkg/x.spec.ts", WEAK)
    write(tmp_path, "test_math.py",
          "def test_add():\n    assert 1 + 1 == 2\n\n"
          "def test_weak():\n    assert True\n")
    result = scan_path(tmp_path)
    assert [f.path for f in result.files] == ["checkout.spec.ts", "test_math.py"]
    assert result.total_tests == 3
    assert 0 <= result.score <= 100
    assert result.top_fixes()


def test_scan_empty_dir_cli(tmp_path, capsys):
    assert main(["scan", str(tmp_path)]) == 2
    assert "No test files found" in capsys.readouterr().err


def test_scan_missing_path_cli(capsys):
    assert main(["scan", "/no/such/path/xyz"]) == 2


def test_reports_contain_score_band_fixes(tmp_path):
    write(tmp_path, "login.spec.ts", WEAK)
    result = scan_path(tmp_path)
    md = render_md(result)
    assert "Trust score" in md and result.band in md and "Fix these first" in md
    html = render_html(result)
    assert result.band in html and "Fix these first" in html
    assert "ankitmistri.com" in html
    assert "http://" not in html.split("ankitmistri.com")[0][-200:]
    data = json.loads(render_json(result))
    assert data["band"] == result.band and data["top_fixes"]


def test_cli_scan_and_fail_under(tmp_path, capsys):
    write(tmp_path, "login.spec.ts", WEAK)
    assert main(["scan", str(tmp_path)]) == 0
    assert "Fragile" in capsys.readouterr().out
    assert main(["scan", str(tmp_path), "--fail-under", "60"]) == 1
    capsys.readouterr()
    write(tmp_path, "checkout.spec.ts", STRONG)
    assert main(["scan", str(tmp_path), "--fail-under", "10"]) == 0


def test_cli_scan_html_out(tmp_path):
    write(tmp_path, "a.spec.ts", STRONG)
    out = tmp_path / "report.html"
    assert main(["scan", str(tmp_path), "--format", "html",
                 "--out", str(out)]) == 0
    assert "Trustworthy" in out.read_text(encoding="utf-8")


FLAKE_DATA = {"suites": [{"title": "s.spec.ts", "specs": [
    {"title": "ok", "file": "s.spec.ts", "line": 1,
     "tests": [{"status": "expected",
                "results": [{"status": "passed", "retry": 0}]}]},
    {"title": "flaky one", "file": "s.spec.ts", "line": 5,
     "tests": [{"status": "flaky",
                "results": [{"status": "failed", "retry": 0},
                            {"status": "passed", "retry": 1}]}]},
    {"title": "skip me", "file": "s.spec.ts", "line": 9,
     "tests": [{"status": "skipped",
                "results": [{"status": "skipped", "retry": 0}]}]},
]}]}


def test_flake_analysis():
    r = analyse_flake(FLAKE_DATA)
    assert r["flaky"] == 1 and r["ran"] == 2
    assert r["flake_rate_percent"] == 50.0
    assert r["flakiest"][0]["title"] == "flaky one"
    assert "flaky" in r["verdict"].lower()


def test_flake_bad_input():
    with pytest.raises(FlakeError):
        analyse_flake({"nope": 1})
    with pytest.raises(FlakeError):
        analyse_flake({"suites": []})


def test_cli_flake(tmp_path, capsys):
    p = write(tmp_path, "report.json", json.dumps(FLAKE_DATA))
    assert main(["flake", str(p)]) == 0
    assert "Flake rate" in capsys.readouterr().out
    assert main(["flake", str(tmp_path / "missing.json")]) == 2
    bad = write(tmp_path, "bad.json", "{not json")
    assert main(["flake", str(bad)]) == 2


def test_binary_file_handled(tmp_path):
    p = tmp_path / "x.spec.ts"
    p.write_bytes(b"\x00\x01\x02binary")
    result = scan_path(tmp_path)
    assert result.files[0].error
