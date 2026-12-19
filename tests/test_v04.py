"""v0.4: import-aware helpers, judge-kit, diff mode, PR comments,
heal/flake in reports, robustness/perf."""
import json
import subprocess
import time

import pytest

from who_tests_the_testers.cli import main
from who_tests_the_testers.diff import DiffError, changed_test_files
from who_tests_the_testers.judge_eval import evaluate_judge
from who_tests_the_testers.judge_kit import (JudgeKitError, TRAP_ITEMS,
                                             generate_judge_kit)
from who_tests_the_testers.report import (PR_COMMENT_LIMIT, render_html,
                                          render_md, render_pr_comment)
from who_tests_the_testers.scanner import scan_path


def _suite(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            p.write_bytes(text)
        else:
            p.write_text(text, encoding="utf-8")
    return tmp_path


def _only_test(result):
    tests = [t for f in result.files for t in f.tests]
    assert len(tests) == 1
    return tests[0]


# ------------------------------------------- import-aware helper credit

STRONG_HELPER = """import { expect } from '@playwright/test';
export async function checkIt(page) {
  await expect(page).toHaveURL(/dashboard/);
  await expect(page.getByTestId('email')).toHaveText('qa@example.com');
  await expect(page).toHaveTitle('Home');
}
"""
WEAK_HELPER = """import { expect } from '@playwright/test';
export async function checkIt(page) {
  await expect(page.getByRole('button')).toBeVisible();
}
"""


def test_same_named_helpers_credit_the_imported_one(tmp_path):
    # a/ has the strong checkIt, b/ the weak one. Name-only matching
    # would credit the smallest (weak). The import must win.
    _suite(tmp_path, {
        "a/helpers.ts": STRONG_HELPER,
        "b/helpers.ts": WEAK_HELPER,
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { checkIt } from './a/helpers';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 3
    assert tc.strong == 3
    assert tc.helper_credits == [{
        "name": "checkIt", "source": "import",
        "file": "a/helpers.ts", "assertions": 3}]


def test_import_alias_and_extensionless_and_index(tmp_path):
    _suite(tmp_path, {
        "pages/index.ts": STRONG_HELPER.replace("checkIt", "verifyHome"),
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { verifyHome as checkHome } from './pages';\n"
                     "test('t', async ({ page }) => { await checkHome(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 3
    assert tc.helper_credits[0]["source"] == "import"
    assert tc.helper_credits[0]["file"] == "pages/index.ts"


def test_js_specifier_resolves_to_ts_file(tmp_path):
    _suite(tmp_path, {
        "helpers.ts": STRONG_HELPER,
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { checkIt } from './helpers.js';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 3
    assert tc.helper_credits[0]["source"] == "import"


def test_namespace_import(tmp_path):
    _suite(tmp_path, {
        "helpers.ts": STRONG_HELPER,
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import * as checks from './helpers';\n"
                     "test('t', async ({ page }) => { await checks.checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 3
    assert tc.helper_credits[0]["source"] == "import"


def test_default_export_class_page_object(tmp_path):
    _suite(tmp_path, {
        "pages/login.ts": """import { expect } from '@playwright/test';
export default class LoginPage {
  async expectLoggedIn(email) {
    await expect(this.page).toHaveURL(/dashboard/);
    await expect(this.page.getByTestId('email')).toHaveText('qa@example.com');
  }
}
""",
        "b/helpers.ts": """import { expect } from '@playwright/test';
export class OtherPage {
  async expectLoggedIn(email) {
    await expect(this.page.getByRole('button')).toBeVisible();
  }
}
""",
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import LoginPage from './pages/login';\n"
                     "test('t', async ({ page }) => {\n"
                     "  const loginPage = new LoginPage(page);\n"
                     "  await loginPage.expectLoggedIn('qa@example.com');\n"
                     "});\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 2
    assert tc.strong == 2
    assert tc.helper_credits[0]["source"] == "import"
    assert tc.helper_credits[0]["file"] == "pages/login.ts"


def test_reexport_chain_resolves(tmp_path):
    _suite(tmp_path, {
        "deep/checks.ts": STRONG_HELPER,
        "helpers/index.ts": "export { checkIt } from '../deep/checks';\n",
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { checkIt } from './helpers';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 3
    assert tc.helper_credits[0]["source"] == "import"


def test_imported_file_without_checks_blocks_name_fallback(tmp_path):
    # The imported checkIt has no checks; a same-named strong helper
    # elsewhere must NOT be credited — that is not what the test calls.
    _suite(tmp_path, {
        "a/helpers.ts": "export async function checkIt(page) {\n"
                        "  await page.goto('/home');\n}\n",
        "b/helpers.ts": STRONG_HELPER,
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { checkIt } from './a/helpers';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 0
    assert tc.helper_credits == []


def test_unresolved_import_falls_back_to_name(tmp_path):
    _suite(tmp_path, {
        "helpers.ts": WEAK_HELPER,
        "a.spec.ts": "import { test } from '@playwright/test';\n"
                     "import { checkIt } from '@acme/checks';\n"
                     "test('t', async ({ page }) => { await checkIt(page); });\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.assertions == 1
    assert tc.helper_credits[0]["source"] == "name"


def test_python_imports_resolve_same_named_helpers(tmp_path):
    _suite(tmp_path, {
        "a/helpers.py": "def check_total(cart):\n"
                        "    assert cart.total == 1499\n"
                        "    assert cart.items == 2\n",
        "b/helpers.py": "def check_total(cart):\n"
                        "    assert cart is not None\n",
        "test_cart.py": "from a.helpers import check_total\n\n"
                        "def test_cart(cart):\n"
                        "    check_total(cart)\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.helper_assertions == 2
    assert tc.helper_credits[0]["source"] == "import"
    assert tc.helper_credits[0]["file"] == "a/helpers.py"


def test_python_module_and_class_imports(tmp_path):
    _suite(tmp_path, {
        "checks.py": "class CartChecks:\n"
                     "    def total_is_exact(self, cart):\n"
                     "        assert cart.total == 1499\n\n"
                     "def check_items(cart):\n"
                     "    assert cart.items == 2\n",
        "test_cart.py": "import checks\n"
                        "from checks import CartChecks\n\n"
                        "def test_cart(cart):\n"
                        "    checks.check_items(cart)\n"
                        "    page = CartChecks()\n"
                        "    page.total_is_exact(cart)\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.helper_assertions == 2
    assert {c["source"] for c in tc.helper_credits} == {"import"}


def test_python_relative_import(tmp_path):
    _suite(tmp_path, {
        "pkg/__init__.py": "",
        "pkg/helpers.py": "def check_total(cart):\n"
                          "    assert cart.total == 1499\n",
        "pkg/test_cart.py": "from .helpers import check_total\n\n"
                            "def test_cart(cart):\n"
                            "    check_total(cart)\n",
    })
    tc = _only_test(scan_path(tmp_path))
    assert tc.helper_assertions == 1
    assert tc.helper_credits[0]["source"] == "import"


# --------------------------------------------------------------- judge-kit

def test_judge_kit_contents(tmp_path):
    out = tmp_path / "kit"
    info = generate_judge_kit(out)
    assert info["broken"] == 12
    assert info["good"] == 3
    blind = json.loads((out / "blind_items.json").read_text())
    trap = json.loads((out / "trap_set.json").read_text())
    verdicts = json.loads((out / "verdicts.json").read_text())
    # Blind items must not leak ground truth.
    assert all(set(i) == {"id", "code"} for i in blind["items"])
    assert {i["id"] for i in blind["items"]} == set(verdicts)
    defects = {i["defect"] for i in trap["items"] if i["label"] == "broken"}
    assert {"weak_oracle", "wrong_expected_value", "asserting_the_mock",
            "snapshot_of_bug", "healed_wrong_element",
            "retry_masked_flake"} <= defects
    readme = (out / "README.md").read_text()
    assert "rubber" in readme and "false accept" in readme.lower()


def test_judge_kit_scoring_round_trip(tmp_path):
    out = tmp_path / "kit"
    generate_judge_kit(out)
    trap = json.loads((out / "trap_set.json").read_text())["items"]
    # Template placeholders do not count as judged.
    template = json.loads((out / "verdicts.json").read_text())
    assert evaluate_judge(trap, template)["judged"] == 0
    # A perfect judge: reject broken, approve good.
    perfect = {i["id"]: ("REJECT" if i["label"] == "broken" else "APPROVE")
               for i in trap}
    result = evaluate_judge(trap, perfect)
    assert result["false_accepts"] == []
    assert result["accuracy"] == 1.0
    # A rubber stamp approves everything.
    stamp = {i["id"]: "APPROVE" for i in trap}
    result = evaluate_judge(trap, stamp)
    assert len(result["false_accepts"]) == 12
    assert result["false_accept_rate"] == 1.0


def test_judge_kit_refuses_overwrite_and_cli(tmp_path, capsys):
    out = tmp_path / "kit"
    assert main(["judge-kit", "--out", str(out)]) == 0
    assert "rubber stamp" in capsys.readouterr().out
    assert main(["judge-kit", "--out", str(out)]) == 2
    assert main(["judge-kit", "--out", str(out), "--force"]) == 0
    with pytest.raises(JudgeKitError):
        generate_judge_kit(out)


# ---------------------------------------------------------------- diff mode

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


SPEC = ("import { test, expect } from '@playwright/test';\n"
        "test('t', async ({ page }) => {\n"
        "  await expect(page).toHaveURL(/home/);\n});\n")


def _repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "qa@example.com")
    _git(tmp_path, "config", "user.name", "QA")
    _suite(tmp_path, {"tests/a.spec.ts": SPEC, "tests/b.spec.ts": SPEC,
                      "README.md": "hi\n"})
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    return tmp_path


def test_changed_files_only(tmp_path):
    repo = _repo(tmp_path)
    (repo / "tests/a.spec.ts").write_text(SPEC + "// changed\n")
    (repo / "tests/new.spec.ts").write_text(SPEC)  # untracked counts
    (repo / "README.md").write_text("changed but not a test\n")
    found = [p.name for p in changed_test_files(repo / "tests")]
    assert found == ["a.spec.ts", "new.spec.ts"]


def test_changed_base_ref(tmp_path):
    repo = _repo(tmp_path)
    (repo / "tests/b.spec.ts").write_text(SPEC + "// changed\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "change b")
    found = [p.name for p in
             changed_test_files(repo / "tests", base="HEAD~1")]
    assert found == ["b.spec.ts"]
    with pytest.raises(DiffError):
        changed_test_files(repo / "tests", base="no-such-ref")


def test_changed_not_a_repo_and_cli(tmp_path, capsys):
    _suite(tmp_path, {"a.spec.ts": SPEC})
    with pytest.raises(DiffError):
        changed_test_files(tmp_path)
    assert main(["scan", str(tmp_path), "--changed"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_scan_changed_cli_reports_scope(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "tests/a.spec.ts").write_text(SPEC + "// changed\n")
    assert main(["scan", str(repo / "tests"), "--changed"]) == 0
    out = capsys.readouterr().out
    assert "changed files only" in out
    assert "a.spec.ts" in out and "b.spec.ts" not in out
    # Nothing changed in a clean tree: clear message, exit 2.
    _git(repo, "checkout", "--", ".")
    assert main(["scan", str(repo / "tests"), "--changed"]) == 2
    assert "No changed test files" in capsys.readouterr().err


# ------------------------------------------------------------- PR comments

def test_pr_comment_compact_and_capped(tmp_path):
    files = {f"tests/f{i}.spec.ts": SPEC for i in range(30)}
    files["tests/login.spec.ts"] = (
        "import { test } from '@playwright/test';\n"
        "test('login works', async ({ page }) => { await page.goto('/'); });\n")
    _suite(tmp_path, files)
    result = scan_path(tmp_path / "tests")
    result.scope = "changed files only (git diff vs origin/main)"
    text = render_pr_comment(result)
    assert len(text) <= PR_COMMENT_LIMIT
    assert "Test trust:" in text and "/100" in text
    assert "Fix these first" in text
    assert "Needs human eyes" in text and "login.spec.ts" in text
    assert "changed files only" in text
    assert "ankitmistri.com" in text
    # Top 3 fixes only: no 4th numbered item.
    assert "\n4. " not in text


def test_pr_comment_cli(tmp_path, capsys):
    _suite(tmp_path, {"a.spec.ts": SPEC})
    assert main(["scan", str(tmp_path),
                 "--format", "pr-comment"]) == 0
    assert "Test trust:" in capsys.readouterr().out


# ---------------------------------------------- heal/flake in scan reports

HEALS = [
    {"test_id": "checkout", "healed": True,
     "passes_on_broken": False, "passes_on_fixed": True},
    {"test_id": "pay-button", "healed": True,
     "passes_on_broken": True, "passes_on_fixed": True},
]
FLAKE_REPORT = {"suites": [{"title": "a.spec.ts", "specs": [
    {"title": f"t{i}", "file": "a.spec.ts", "line": i + 1,
     "tests": [{"status": "flaky" if i == 0 else "expected",
                "results": [{"status": "failed", "retry": 0},
                            {"status": "passed", "retry": 1}]
                if i == 0 else [{"status": "passed", "retry": 0}]}]}
    for i in range(4)]}]}


def test_heal_and_flake_fold_into_reports(tmp_path, capsys):
    _suite(tmp_path, {
        "tests/a.spec.ts": SPEC,
        "heals.json": json.dumps(HEALS),
        "report.json": json.dumps(FLAKE_REPORT),
    })
    assert main(["scan", str(tmp_path / "tests"),
                 "--heals", str(tmp_path / "heals.json"),
                 "--flake-report", str(tmp_path / "report.json"),
                 "--format", "json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["heals"]["masking"] == 1
    assert d["heals"]["masking_rate_percent"] == 50.0
    assert d["flake"]["flake_rate_percent"] == 25.0
    # Bad masking + flake jump to the top of the fix list.
    assert "hid a real bug" in d["top_fixes"][0]["title"]
    assert "Flake rate" in d["top_fixes"][1]["title"]

    result = scan_path(tmp_path / "tests")
    from who_tests_the_testers.heal_audit import load_heals_file
    from who_tests_the_testers.flake import analyse_flake_file
    result.heals = load_heals_file(tmp_path / "heals.json")
    result.flake = analyse_flake_file(tmp_path / "report.json")
    for text in (render_md(result), render_html(result),
                 render_pr_comment(result)):
        assert "hid a bug" in text or "hid a real bug" in text
        assert "25.0%" in text


def test_bad_heal_flake_inputs_are_clear_errors(tmp_path, capsys):
    _suite(tmp_path, {"tests/a.spec.ts": SPEC,
                      "heals.json": "not json",
                      "report.json": "{}"})
    assert main(["scan", str(tmp_path / "tests"),
                 "--heals", str(tmp_path / "heals.json")]) == 2
    assert "Could not read" in capsys.readouterr().err
    assert main(["scan", str(tmp_path / "tests"),
                 "--heals", str(tmp_path / "missing.json")]) == 2
    assert main(["scan", str(tmp_path / "tests"),
                 "--flake-report", str(tmp_path / "report.json")]) == 2
    assert "Playwright JSON" in capsys.readouterr().err


# -------------------------------------------------------- robustness / perf

def test_500_spec_files_scan_fast(tmp_path):
    files = {}
    for i in range(500):
        files[f"tests/group{i % 20}/spec{i}.spec.ts"] = (
            "import { test, expect } from '@playwright/test';\n"
            f"test('case {i}', async ({{ page }}) => {{\n"
            "  await page.goto('/home');\n"
            "  await expect(page).toHaveURL(/home/);\n"
            "  await expect(page.getByTestId('total'))"
            ".toHaveText('₹1,499.00');\n});\n")
    _suite(tmp_path, files)
    start = time.perf_counter()
    result = scan_path(tmp_path / "tests")
    elapsed = time.perf_counter() - start
    assert len(result.files) == 500
    assert result.total_tests == 500
    assert elapsed < 10.0, f"500-file scan took {elapsed:.1f}s"


def test_crlf_bom_long_lines_and_minified(tmp_path):
    crlf = SPEC.replace("\n", "\r\n")
    minified = ("import{test,expect}from'@playwright/test';"
                "test('min',async({page})=>{await page.goto('/');"
                "await expect(page).toHaveURL(/home/);});"
                + "x" * 200_000)  # one very long line, no hang
    _suite(tmp_path, {
        "crlf.spec.ts": b"\xef\xbb\xbf" + crlf.encode("utf-8"),
        "min.spec.js": minified,
        "test_bom.py": b"\xef\xbb\xbfdef test_x():\n    assert 1 == 1\n",
    })
    result = scan_path(tmp_path)
    by_path = {f.path: f for f in result.files}
    assert by_path["crlf.spec.ts"].tests[0].assertions == 1
    assert by_path["min.spec.js"].tests[0].assertions == 1
    assert by_path["test_bom.py"].error is None
    assert by_path["test_bom.py"].tests[0].assertions >= 1
