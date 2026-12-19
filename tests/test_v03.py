"""v0.3: helper credit, config, history, checklist, risk areas."""
import json

import pytest

from who_tests_the_testers.checklist import render_checklist
from who_tests_the_testers.cli import main
from who_tests_the_testers.config import Config, ConfigError, load_config
from who_tests_the_testers.history import record_history
from who_tests_the_testers.report import render_html, render_md
from who_tests_the_testers.scanner import build_helper_index, scan_path

PAGE_OBJECT = """
import { expect } from '@playwright/test';
export class LoginPage {
  async expectLoggedIn(email) {
    await expect(this.page).toHaveURL(/\\/dashboard/);
    await expect(this.page.getByTestId('user-email')).toHaveText(email);
  }
  async justClicks() {
    await this.page.getByRole('button').click();
  }
}
"""

SPEC_USING_HELPER = """
import { test } from '@playwright/test';
test('user logs in', async ({ page }) => {
  const loginPage = new LoginPage(page);
  await loginPage.expectLoggedIn('qa@example.com');
});
test('clicks around', async ({ page }) => {
  const loginPage = new LoginPage(page);
  await loginPage.justClicks();
});
"""


def _suite(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


# ------------------------------------------------------------ helper credit

def test_page_object_checks_credited_to_test(tmp_path):
    _suite(tmp_path, {"pages/login-page.ts": PAGE_OBJECT,
                      "account.spec.ts": SPEC_USING_HELPER})
    result = scan_path(tmp_path)
    tests = {t.name: t for f in result.files for t in f.tests}
    assert tests["user logs in"].assertions == 2
    assert tests["user logs in"].helper_assertions == 2
    assert tests["user logs in"].helper_calls == ["expectLoggedIn"]
    # a helper with no checks inside earns no credit (conservative)
    assert tests["clicks around"].assertions == 0
    assert result.helper_assertions == 2
    assert "came via helpers/page objects" in render_md(result)
    assert "came via helpers/page objects" in render_html(result)


def test_unknown_call_gets_no_credit(tmp_path):
    _suite(tmp_path, {"a.spec.ts": """
import { test } from '@playwright/test';
test('mystery', async ({ page }) => { await something.verifyAll(); });
"""})
    result = scan_path(tmp_path)
    assert result.files[0].tests[0].assertions == 0


def test_duplicate_helper_names_credit_smallest(tmp_path):
    _suite(tmp_path, {
        "a/helpers.ts": "export async function checkIt(p) {\n"
                        "  await expect(p).toHaveURL(/x/);\n}\n",
        "b/helpers.ts": "export async function checkIt(p) {\n"
                        "  await expect(p).toHaveURL(/x/);\n"
                        "  await expect(p).toHaveTitle('Hi');\n"
                        "  await expect(p).toHaveTitle('Yo');\n}\n",
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    index = build_helper_index(tmp_path)
    assert index["checkIt"].assertions == 1


def test_helper_calling_helper_folds_in(tmp_path):
    _suite(tmp_path, {
        "helpers.ts": """
export async function innerCheck(p) { await expect(p).toHaveURL(/x/); }
export async function outerCheck(p) {
  await expect(p).toHaveTitle('Home');
  await innerCheck(p);
}
""",
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "test('t', async ({ page }) => { await outerCheck(page); });\n",
    })
    result = scan_path(tmp_path)
    assert result.files[0].tests[0].assertions == 2


def test_python_helper_credit(tmp_path):
    _suite(tmp_path, {
        "helpers.py": "def assert_total(cart, expected):\n"
                      "    assert cart.total == expected\n",
        "test_cart.py": "from helpers import assert_total\n\n"
                        "def test_cart_total(cart):\n"
                        "    assert_total(cart, 1499)\n",
    })
    result = scan_path(tmp_path)
    test = result.files[0].tests[0]
    assert test.assertions >= 1
    assert test.helper_assertions >= 1
    assert "assert_total" in test.helper_calls


def test_single_file_scan_finds_sibling_page_object(tmp_path):
    _suite(tmp_path, {"login-page.ts": PAGE_OBJECT,
                      "account.spec.ts": SPEC_USING_HELPER})
    result = scan_path(tmp_path / "account.spec.ts")
    assert result.helper_assertions == 2


# ------------------------------------------------------------------- config

def test_config_toml_ignore_risk_bands_fail_under(tmp_path):
    _suite(tmp_path, {
        "wttt.toml": 'ignore = ["legacy/**"]\nfail_under = 99\n'
                     'risk_keywords = ["wallet"]\n'
                     "[bands]\nrisky = 10\ntrustworthy = 20\n",
        "legacy/old.spec.ts": "import { test, expect } from '@playwright/test';\n"
                              "test('old', async ({page}) => {"
                              " await expect(page).toHaveURL(/x/); });\n",
        "wallet.spec.ts": "import { test, expect } from '@playwright/test';\n"
                          "test('wallet pays', async ({page}) => {"
                          " await expect(page.getByRole('button')).toBeVisible(); });\n",
    })
    cfg = load_config(tmp_path)
    assert cfg.fail_under == 99
    result = scan_path(tmp_path, cfg)
    assert [f.path for f in result.files] == ["wallet.spec.ts"]
    assert result.files[0].risk_keywords == ["wallet"]
    assert result.band == "Trustworthy"  # custom bands applied
    # config fail_under gates the CLI; CLI flag overrides it
    assert main(["scan", str(tmp_path)]) == 1
    assert main(["scan", str(tmp_path), "--fail-under", "0"]) == 0


def test_config_json_and_cli_ignore_override(tmp_path, capsys):
    _suite(tmp_path, {
        ".wttt.json": json.dumps({"ignore": ["skipme.spec.ts"]}),
        "skipme.spec.ts": "import { test, expect } from '@playwright/test';\n"
                          "test('a', async ({page}) => {"
                          " await expect(page).toHaveURL(/x/); });\n",
        "keep.spec.ts": "import { test, expect } from '@playwright/test';\n"
                        "test('b', async ({page}) => {"
                        " await expect(page).toHaveURL(/y/); });\n",
    })
    assert main(["scan", str(tmp_path), "--format", "json"]) == 0
    assert "skipme" not in capsys.readouterr().out
    # CLI --ignore replaces config list, so skipme is back, keep is out
    assert main(["scan", str(tmp_path), "--format", "json",
                 "--ignore", "keep.spec.ts"]) == 0
    out = capsys.readouterr().out
    assert "skipme.spec.ts" in out and "keep.spec.ts" not in out


def test_bad_config_clear_errors(tmp_path):
    _suite(tmp_path, {"wttt.toml": "ignore = [unclosed\n"})
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(tmp_path)
    _suite(tmp_path, {"wttt.toml": 'nonsense_key = 1\n'})
    with pytest.raises(ConfigError, match="unknown setting"):
        load_config(tmp_path)
    _suite(tmp_path, {"wttt.toml": "fail_under = 500\n"})
    with pytest.raises(ConfigError, match="between 0 and 100"):
        load_config(tmp_path)
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path, explicit=str(tmp_path / "nope.toml"))
    assert main(["scan", str(tmp_path)]) == 2


def test_config_ignored_globs():
    cfg = Config(ignore=["legacy/**", "*.snap.spec.ts", "generated"])
    assert cfg.ignored("legacy/old.spec.ts")
    assert cfg.ignored("a/b.snap.spec.ts")
    assert cfg.ignored("generated/x.spec.ts")
    assert not cfg.ignored("tests/login.spec.ts")


# ------------------------------------------------------------------ history

def _result(tmp_path, strong=True):
    body = ("await expect(page).toHaveURL(/x/);" if strong
            else "await expect(page.getByRole('button')).toBeVisible();")
    _suite(tmp_path, {"a.spec.ts":
                      "import { test, expect } from '@playwright/test';\n"
                      f"test('t', async ({{page}}) => {{ {body} }});\n"})
    return scan_path(tmp_path)


def test_history_first_run_then_delta(tmp_path):
    hist = tmp_path / ".wttt-history.json"
    weak = _result(tmp_path / "weak", strong=False)
    first = record_history(hist, weak)
    assert first["delta"] is None
    assert "First scan saved" in first["message"]
    strong = _result(tmp_path / "strong", strong=True)
    second = record_history(hist, strong)
    assert second["delta"] > 0
    assert "Up" in second["message"] and "since last scan" in second["message"]
    entries = json.loads(hist.read_text())
    assert len(entries) == 2
    assert set(entries[0]) >= {"date", "score", "band", "tests",
                               "weak", "sleeps"}


def test_history_corrupt_file_recovers(tmp_path):
    hist = tmp_path / "h.json"
    hist.write_text("{not json", encoding="utf-8")
    summary = record_history(hist, _result(tmp_path / "s"))
    assert "warning" in summary
    assert json.loads(hist.read_text())[0]["score"] > 0


def test_history_shows_in_reports(tmp_path, capsys):
    _suite(tmp_path, {"a.spec.ts":
                      "import { test, expect } from '@playwright/test';\n"
                      "test('t', async ({page}) => {"
                      " await expect(page).toHaveURL(/x/); });\n"})
    hist = str(tmp_path / "h.json")
    assert main(["scan", str(tmp_path), "--history", hist]) == 0
    assert "First scan saved" in capsys.readouterr().out
    assert main(["scan", str(tmp_path), "--history", hist,
                 "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["history"]["delta"] == 0
    assert "Same score" in data["history"]["message"]


# ------------------------------------------------------- checklist + risk

def test_risk_areas_flagged_even_when_strong(tmp_path):
    _suite(tmp_path, {
        "checkout.spec.ts": "import { test, expect } from '@playwright/test';\n"
                            "test('payment total exact', async ({page}) => {"
                            " await expect(page).toHaveURL(/x/); });\n",
        "about.spec.ts": "import { test, expect } from '@playwright/test';\n"
                         "test('about page', async ({page}) => {"
                         " await expect(page).toHaveURL(/y/); });\n",
    })
    result = scan_path(tmp_path)
    areas = result.risk_areas()
    assert [a["path"] for a in areas] == ["checkout.spec.ts"]
    assert "checkout" in areas[0]["keywords"]
    md = render_md(result)
    assert "Needs human eyes" in md and "checkout.spec.ts" in md
    assert "Needs human eyes" in render_html(result)


def test_checklist_prioritises_risk_and_weak(tmp_path, capsys):
    _suite(tmp_path, {
        "login.spec.ts": "import { test, expect } from '@playwright/test';\n"
                         "test('user can log in', async ({page}) => {"
                         " await page.goto('/login'); });\n",
        "about.spec.ts": "import { test, expect } from '@playwright/test';\n"
                         "test('about page title', async ({page}) => {"
                         " await expect(page).toHaveTitle('About'); });\n",
    })
    result = scan_path(tmp_path)
    text = render_checklist(result)
    assert text.index("user can log in") < text.index("about page title")
    assert "wrong password" in text
    assert "- [ ] **Break it:**" in text
    assert "must go **red**" in text
    assert main(["checklist", str(tmp_path), "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "user can log in" in out and "about page title" not in out
