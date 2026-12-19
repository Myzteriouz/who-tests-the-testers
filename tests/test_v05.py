"""v0.5: tsconfig aliases, Cypress, SARIF, dashboard, snapshot/mock
flags, pre-commit hook, doctor."""
import json
from pathlib import Path

import pytest

from who_tests_the_testers import __version__
from who_tests_the_testers.cli import main
from who_tests_the_testers.dashboard import (DashboardError, load_history,
                                             render_dashboard)
from who_tests_the_testers.doctor import render_doctor, run_doctor
from who_tests_the_testers.history import record_history
from who_tests_the_testers.report import render_md, render_sarif
from who_tests_the_testers.scanner import framework_for, scan_path, scan_ts
from who_tests_the_testers.tsconfig import find_tsconfig, parse_jsonc

REPO = Path(__file__).resolve().parent.parent


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------- tsconfig aliases

def test_parse_jsonc_comments_and_trailing_commas():
    data = parse_jsonc(
        '{\n  // a comment with "quotes" and http://example.com\n'
        '  "compilerOptions": {\n'
        '    "baseUrl": ".", /* block */\n'
        '    "paths": { "@/*": ["src/*",], },\n'
        '  },\n}\n')
    assert data["compilerOptions"]["paths"]["@/*"] == ["src/*"]


def test_alias_import_credits_helper(tmp_path):
    write(tmp_path, "tsconfig.json", """{
      // aliases
      "compilerOptions": {
        "baseUrl": ".",
        "paths": { "@/*": ["./*"], },
      },
    }""")
    write(tmp_path, "helpers/assertions.ts",
          "import { expect } from '@playwright/test';\n"
          "export async function assertTotal(page) {\n"
          "  await expect(page.getByTestId('total'))"
          ".toHaveText('₹1,499.00');\n}\n")
    write(tmp_path, "checkout.spec.ts",
          "import { test } from '@playwright/test';\n"
          "import { assertTotal } from '@/helpers/assertions';\n"
          "test('total is exact', async ({ page }) => {\n"
          "  await assertTotal(page);\n});\n")
    result = scan_path(tmp_path)
    tc = result.files[0].tests[0]
    assert tc.assertions == 1 and tc.strong == 1
    assert tc.helper_credits[0]["source"] == "import"
    assert tc.helper_credits[0]["file"] == "helpers/assertions.ts"


def test_alias_exact_and_longest_prefix(tmp_path):
    write(tmp_path, "jsconfig.json", json.dumps({"compilerOptions": {
        "baseUrl": "src",
        "paths": {"@helpers": ["helpers/index.ts"],
                  "@/*": ["wrong/*"],
                  "@/helpers/*": ["helpers/*"]}}}))
    write(tmp_path, "src/helpers/assertions.ts",
          "export function checkIt() { cy.get('#t')"
          ".should('have.text', 'Done'); }\n")
    write(tmp_path, "src/wrong/helpers/assertions.ts",
          "export function checkIt() { cy.get('#t')"
          ".should('be.visible'); }\n")
    write(tmp_path, "a.cy.ts",
          "import { checkIt } from '@/helpers/assertions';\n"
          "it('works', () => { checkIt(); });\n")
    tc = scan_path(tmp_path).files[0].tests[0]
    # Longest prefix (@/helpers/*) wins over @/*: strong, not weak.
    assert tc.strong == 1 and tc.weak == 0


def test_baseurl_bare_import_and_extends(tmp_path):
    write(tmp_path, "tsconfig.base.json", json.dumps(
        {"compilerOptions": {"baseUrl": ".",
                             "paths": {"@/*": ["./*"]}}}))
    write(tmp_path, "tsconfig.json",
          json.dumps({"extends": "./tsconfig.base.json"}))
    write(tmp_path, "helpers/checks.ts",
          "export function checkTotal() { cy.get('#t')"
          ".should('have.text', '₹42'); }\n")
    write(tmp_path, "a.cy.ts",
          "import { checkTotal } from 'helpers/checks';\n"
          "it('total', () => { checkTotal(); });\n")
    config = find_tsconfig(tmp_path)
    assert config is not None and "@/*" in config.paths
    tc = scan_path(tmp_path).files[0].tests[0]
    assert tc.strong == 1
    assert tc.helper_credits[0]["source"] == "import"


def test_broken_tsconfig_does_not_crash_scan(tmp_path):
    write(tmp_path, "tsconfig.json", "{ not json at all")
    write(tmp_path, "a.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('x', async ({ page }) => {\n"
          "  await expect(page.getByText('Hi')).toBeVisible();\n});\n")
    result = scan_path(tmp_path)
    assert result.total_tests == 1


# ------------------------------------------------------------------- Cypress

CYPRESS_STRONG = """
describe('checkout', () => {
  it('charges the exact total', () => {
    cy.intercept('POST', '/api/pay').as('pay');
    cy.get('[data-cy=pay]').click();
    cy.wait('@pay').its('response.statusCode').should('eq', 200);
    cy.get('[data-cy=total]').should('have.text', '₹1,499.00');
    cy.contains('Order confirmed');
    expect(total).to.equal(1499);
  });
});
"""

CYPRESS_WEAK = """
describe('checkout', () => {
  it('shows the button', () => {
    cy.visit('/checkout');
    cy.wait(3000);
    cy.get('[data-cy=pay]').should('be.visible');
  });
  it.skip('skipped one', () => { cy.get('#x').should('exist'); });
  xit('also skipped', () => { cy.get('#y').should('exist'); });
});
"""


def test_cypress_strong_chains():
    fr = scan_ts(CYPRESS_STRONG, "checkout.cy.ts", "typescript")
    assert fr.framework == "Cypress"
    tc = fr.tests[0]
    # eq 200, have.text, chai equal = strong; cy.contains = medium.
    # cy.wait('@pay') is an alias wait, not a hard sleep.
    assert tc.strong == 3 and tc.medium == 1 and tc.weak == 0
    assert fr.hard_sleeps == 0


def test_cypress_weak_sleep_and_skips():
    fr = scan_ts(CYPRESS_WEAK, "checkout.cy.ts", "typescript")
    assert fr.hard_sleeps == 1
    assert fr.skipped == 2
    weak = fr.tests[0]
    assert weak.weak == 1 and weak.strong == 0
    kinds = {f.kind for f in fr.findings}
    assert {"hard_sleep", "skipped", "weak_only"} <= kinds


def test_cypress_discovery_and_framework_labels(tmp_path):
    write(tmp_path, "cypress/e2e/login.ts",
          "it('logs in', () => { cy.get('#welcome')"
          ".should('have.text', 'Welcome'); });\n")
    write(tmp_path, "cypress/support/commands.ts",
          "Cypress.Commands.add('loginAs', () => {\n"
          "  cy.get('#welcome').should('have.text', 'Welcome');\n});\n")
    write(tmp_path, "pay.cy.ts",
          "it('pays', () => { cy.loginAs(); });\n")
    write(tmp_path, "home.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('home', async ({ page }) => {\n"
          "  await expect(page).toHaveURL('/home');\n});\n")
    write(tmp_path, "test_api.py",
          "def test_total():\n    assert total() == 42\n")
    result = scan_path(tmp_path)
    by_path = {f.path: f for f in result.files}
    assert by_path["cypress/e2e/login.ts"].framework == "Cypress"
    assert by_path["pay.cy.ts"].framework == "Cypress"
    assert by_path["home.spec.ts"].framework == "Playwright"
    assert by_path["test_api.py"].framework == "Python"
    # Custom command credit: cy.loginAs() checks the welcome text.
    assert by_path["pay.cy.ts"].tests[0].strong == 1
    md = render_md(result)
    assert "| Framework |" in md and "Cypress" in md
    data = result.to_dict()
    assert {f["framework"] for f in data["files"]} == {
        "Cypress", "Playwright", "Python"}


def test_framework_for_content_detection(tmp_path):
    spec = write(tmp_path, "thing.spec.ts",
                 "it('x', () => { cy.visit('/'); });\n")
    assert framework_for(spec, spec.read_text()) == "Cypress"


def test_cypress_example_suite():
    result = scan_path(REPO / "examples" / "cypress-suite")
    assert result.files[0].framework == "Cypress"
    assert result.band == "Risky"
    titles = [fix["title"] for fix in result.top_fixes()]
    assert any("snapshot" in t for t in titles)
    assert any("cy.wait" in t for t in titles)


# --------------------------------------------------------- snapshot and mock

def test_snapshot_only_flagged():
    src = ("import { test, expect } from '@playwright/test';\n"
           "test('looks right', async ({ page }) => {\n"
           "  await expect(page).toHaveScreenshot();\n});\n"
           "test('real check plus photo', async ({ page }) => {\n"
           "  await expect(page.getByTestId('total'))"
           ".toHaveText('₹42');\n"
           "  await expect(page).toHaveScreenshot();\n});\n")
    fr = scan_ts(src, "a.spec.ts", "typescript")
    assert fr.tests[0].snapshot_assertions == 1
    assert fr.tests[0].medium == 1  # weak-medium, not strong
    kinds = [(f.kind, f.line) for f in fr.findings]
    assert ("snapshot_only", 2) in kinds
    assert not any(kind == "snapshot_only" and line == 5
                   for kind, line in kinds)


def test_mock_only_flagged():
    src = ("import { test, expect } from '@playwright/test';\n"
           "test('calls the api', async () => {\n"
           "  expect(api.pay).toHaveBeenCalledWith(1499);\n});\n"
           "test('result is right', async ({ page }) => {\n"
           "  expect(api.pay).toHaveBeenCalled();\n"
           "  await expect(page.getByText('Paid')).toBeVisible();\n"
           "  await expect(page.getByTestId('total'))"
           ".toHaveText('₹1,499');\n});\n")
    fr = scan_ts(src, "a.spec.ts", "typescript")
    assert fr.tests[0].mock_assertions == 1
    assert any(f.kind == "mock_only" for f in fr.findings)
    result_titles = [fix["title"] for fix in
                     scan_path_result(fr).top_fixes()]
    assert any("only check the mock" in t for t in result_titles)


def scan_path_result(file_result):
    from who_tests_the_testers.scanner import ScanResult
    result = ScanResult(root=".")
    result.files = [file_result]
    return result


def test_snapshot_fix_wording_plain(tmp_path):
    write(tmp_path, "a.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('photo', async ({ page }) => {\n"
          "  await expect(page).toHaveScreenshot();\n});\n")
    fixes = scan_path(tmp_path).top_fixes()
    snap = next(f for f in fixes if "snapshot" in f["title"])
    assert "photograph the bug" in snap["detail"]


# --------------------------------------------------------------------- SARIF

def test_sarif_structure(tmp_path):
    write(tmp_path, "login.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('checks nothing', async ({ page }) => {\n"
          "  await page.goto('/login');\n});\n"
          "test.only('only one', async ({ page }) => {\n"
          "  await page.waitForTimeout(1000);\n"
          "  await expect(page.getByText('Hi')).toBeVisible();\n});\n")
    sarif = json.loads(render_sarif(scan_path(tmp_path)))
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "Who Tests the Testers"
    assert driver["version"] == __version__ == "0.6.0"
    rule_ids = {rule["id"] for rule in driver["rules"]}
    assert rule_ids
    for res in run["results"]:
        assert res["ruleId"] in rule_ids
        assert res["level"] in ("error", "warning", "note", "none")
        loc = res["locations"][0]["physicalLocation"]
        assert loc["artifactLocation"]["uri"] == "login.spec.ts"
        assert loc["region"]["startLine"] >= 1
        assert res["message"]["text"]
        assert res["partialFingerprints"]["wttt/v1"]
    assert {"no_assertions", "only", "hard_sleep"} <= rule_ids
    assert run["properties"]["band"] in (
        "Fragile", "Risky", "Trustworthy")
    assert "trustScore" in run["properties"]


def test_sarif_cli(tmp_path, capsys):
    write(tmp_path, "a.cy.ts",
          "it('weak', () => { cy.get('#x').should('be.visible'); });\n")
    assert main(["scan", str(tmp_path), "--format", "sarif"]) == 0
    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["results"]


# ----------------------------------------------------------------- dashboard

def _entries():
    return [
        {"date": "2026-12-01T09:00:00+00:00", "score": 31.0,
         "band": "Fragile", "tests": 10, "weak": 8, "sleeps": 3},
        {"date": "2026-12-08T09:00:00+00:00", "score": 52.0,
         "band": "Risky", "tests": 12, "weak": 4, "sleeps": 1},
        {"date": "2026-12-15T09:00:00+00:00", "score": 78.0,
         "band": "Trustworthy", "tests": 14, "weak": 1, "sleeps": 0,
         "top_fixes": ["1 test(s) only check that things exist"]},
    ]


def test_dashboard_chart_zones_and_fixes():
    page = render_dashboard(_entries())
    assert "<svg" in page and "<polyline" in page
    for label in ("Fragile", "Risky", "Trustworthy"):
        assert label in page
    assert "78" in page and "Up 26 points" in page
    assert "only check that things exist" in page
    assert "http://" not in page.replace(
        "https://ankitmistri.com", "")  # self-contained


def test_dashboard_empty_and_single():
    empty = render_dashboard([])
    assert "No scans recorded yet" in empty
    assert "wttt scan" in empty
    single = render_dashboard(_entries()[:1])
    assert "Only one scan so far" in single
    assert "<circle" in single


def test_dashboard_cli_and_history_top_fixes(tmp_path, capsys):
    write(tmp_path, "a.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('weak', async ({ page }) => {\n"
          "  await expect(page.getByText('Hi')).toBeVisible();\n});\n")
    history = tmp_path / ".wttt-history.json"
    result = scan_path(tmp_path)
    record_history(history, result)
    record_history(history, result)
    entries = load_history(history)
    assert len(entries) == 2
    assert entries[-1]["top_fixes"]  # new key recorded
    out = tmp_path / "dashboard.html"
    assert main(["dashboard", "--history", str(history),
                 "--out", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert "Trust score over time" in page
    # Old history without top_fixes still renders (backward compatible).
    old = tmp_path / "old.json"
    old.write_text(json.dumps([{"date": "2026-01-01", "score": 50}]),
                   encoding="utf-8")
    assert "Only one scan" in render_dashboard(load_history(old))
    # Missing file -> empty dashboard, not a crash.
    assert main(["dashboard", "--history",
                 str(tmp_path / "missing.json"),
                 "--out", str(out)]) == 0
    assert "No scans recorded yet" in out.read_text(encoding="utf-8")
    # Corrupt file -> clear error.
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(DashboardError):
        load_history(bad)
    assert main(["dashboard", "--history", str(bad)]) == 2


# ------------------------------------------------------------- pre-commit

def test_precommit_hook_config():
    text = (REPO / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    # Simple structure check (no YAML dependency): a list with one
    # hook carrying the keys pre-commit requires.
    assert text.lstrip().startswith("#") or "- id:" in text
    for key in ("- id: wttt-scan", "name:", "entry: wttt scan",
                "--changed", "language: python",
                "pass_filenames: false"):
        assert key in text, key


# -------------------------------------------------------------------- doctor

def test_doctor_happy_path(tmp_path):
    write(tmp_path, "a.cy.ts",
          "it('x', () => { cy.get('#t').should('have.text', 'Hi'); });\n")
    write(tmp_path, "tsconfig.json",
          '{"compilerOptions": {"baseUrl": ".",'
          ' "paths": {"@/*": ["./*"]}}}')
    checks = run_doctor(tmp_path)
    assert all(check.ok for check in checks)
    text = render_doctor(checks)
    assert "✅" in text and "All good" in text
    assert "@/*" in text


def test_doctor_problems_have_fixes(tmp_path):
    checks = run_doctor(tmp_path / "does-not-exist")
    assert not all(check.ok for check in checks)
    assert any(check.fix for check in checks if not check.ok)
    empty = tmp_path / "empty"
    empty.mkdir()
    checks = run_doctor(empty)
    test_check = next(c for c in checks if c.label == "Test files")
    assert not test_check.ok and test_check.fix
    write(tmp_path, "wttt.toml", "fail_under = 'high'\n")
    write(tmp_path, "a.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('x', async ({ page }) => {\n"
          "  await expect(page).toHaveURL('/');\n});\n")
    checks = run_doctor(tmp_path)
    config_check = next(c for c in checks if c.label == "Config file")
    assert not config_check.ok and config_check.fix
    assert "❌" in render_doctor(checks)


def test_doctor_cli(tmp_path, capsys):
    write(tmp_path, "a.spec.ts",
          "import { test, expect } from '@playwright/test';\n"
          "test('x', async ({ page }) => {\n"
          "  await expect(page).toHaveURL('/');\n});\n")
    assert main(["doctor", str(tmp_path)]) == 0
    assert "doctor" in capsys.readouterr().out
    assert main(["doctor", str(tmp_path / "missing")]) == 1
