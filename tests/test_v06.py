"""v0.6: Java, C#, mutation import, Cucumber, VS Code scaffold."""
import json
from pathlib import Path

import pytest

from who_tests_the_testers.cli import main
from who_tests_the_testers.mutation import (
    MutationError, analyse_mutation_file)
from who_tests_the_testers.report import (
    render_html, render_md, render_pr_comment, render_sarif)
from who_tests_the_testers.scanner import (
    framework_for, is_test_file, scan_brace, scan_feature, scan_path)

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def _write(tmp_path, rel, text):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ------------------------------------------------------------------- Java

def test_java_discovery_and_framework(tmp_path):
    assert is_test_file(Path("CheckoutTest.java")) == "java"
    assert is_test_file(Path("CheckoutTests.java")) == "java"
    assert is_test_file(Path("CheckoutIT.java")) == "java"
    assert is_test_file(Path("Credit.java")) is None
    assert is_test_file(Path("CheckoutPage.java")) is None
    assert framework_for(Path("CheckoutTest.java")) == "Java"


def test_java_assertion_strengths():
    src = """
class T {
    @Test void strong() { assertEquals("£42.00", label.getText()); }
    @Test void weak() { assertTrue(button.isDisplayed()); }
    @Test void medium() { assertTrue(total == 42); }
    @Test void assertj() { assertThat(total).isEqualTo(42); }
    @Test void assertjWeak() { assertThat(button.isDisplayed()).isTrue(); }
    @Test void hamcrest() { assertThat(total, equalTo(42)); }
    @Test void nothing() { page.open(); }
}
"""
    result = scan_brace(src, "T.java", "java")
    by_name = {t.name: t for t in result.tests}
    assert by_name["strong"].strong == 1
    assert by_name["weak"].weak == 1
    assert by_name["medium"].medium == 1
    assert by_name["assertj"].strong == 1
    assert by_name["assertjWeak"].weak == 1
    assert by_name["hamcrest"].strong == 1
    assert by_name["nothing"].assertions == 0
    assert result.framework == "Java"


def test_java_rest_assured_status_vs_body():
    src = """
class ApiTest {
    @Test void statusOnly() {
        given().when().get("/orders/7").then().statusCode(200);
    }
    @Test void bodyValue() {
        given().when().get("/orders/7").then()
            .statusCode(200).body("total", equalTo("42.00"));
    }
}
"""
    result = scan_brace(src, "ApiTest.java", "java")
    by_name = {t.name: t for t in result.tests}
    assert by_name["statusOnly"].medium == 1
    assert by_name["statusOnly"].strong == 0
    assert by_name["bodyValue"].strong == 1


def test_java_sleep_disabled_and_mock():
    src = """
class T {
    @Test void slow() throws Exception {
        Thread.sleep(2000);
        assertEquals(1, 1);
    }
    @Disabled @Test void off() { assertEquals(1, 1); }
    @Test void mockOnly() { verify(repo).save(order); }
}
"""
    result = scan_brace(src, "T.java", "java")
    assert result.hard_sleeps == 1
    assert result.skipped == 1
    kinds = {f.kind for f in result.findings}
    assert {"hard_sleep", "skipped", "mock_only"} <= kinds


def test_java_example_suite_helper_credit_via_import():
    result = scan_path(EXAMPLES / "java-suite")
    assert result.files[0].framework == "Java"
    first = result.files[0].tests[0]
    assert first.helper_assertions == 1
    assert first.helper_credits[0]["source"] == "import"
    assert 40 <= result.score < 75  # Risky, like the other examples


# --------------------------------------------------------------------- C#

def test_csharp_discovery_and_framework():
    assert is_test_file(Path("CheckoutTests.cs")) == "csharp"
    assert is_test_file(Path("CheckoutTest.cs")) == "csharp"
    assert is_test_file(Path("CheckoutPage.cs")) is None
    assert framework_for(Path("CheckoutTests.cs")) == "C#"


def test_csharp_assertion_strengths():
    src = """
public class T
{
    [Test] public void Strong() { Assert.AreEqual("£42.00", Label.Text); }
    [Test] public void Weak() { Assert.IsTrue(Button.IsVisible); }
    [Fact] public void Xunit() { Assert.Equal(42, Total); }
    [Test] public async Task PlaywrightStrong()
    {
        await Expect(Banner).ToHaveTextAsync("Order confirmed");
    }
    [Test] public async Task PlaywrightWeak()
    {
        await Expect(Button).ToBeVisibleAsync();
    }
    [Test] public void Fluent() { Total.Should().Be(42); }
}
"""
    result = scan_brace(src, "T.cs", "csharp")
    by_name = {t.name: t for t in result.tests}
    assert by_name["Strong"].strong == 1
    assert by_name["Weak"].weak == 1
    assert by_name["Xunit"].strong == 1
    assert by_name["PlaywrightStrong"].strong == 1
    assert by_name["PlaywrightWeak"].weak == 1
    assert by_name["Fluent"].strong == 1
    assert result.framework == "C#"


def test_csharp_delay_ignore_and_skip():
    src = """
public class T
{
    [Test] public async Task Slow()
    {
        await Task.Delay(2000);
        Assert.AreEqual(1, 1);
    }
    [Ignore("later")] [Test] public void Off() { Assert.AreEqual(1, 1); }
    [Fact(Skip = "later")] public void AlsoOff() { Assert.Equal(1, 1); }
}
"""
    result = scan_brace(src, "T.cs", "csharp")
    assert result.hard_sleeps == 1
    assert result.skipped == 2


def test_csharp_example_suite_helper_credit():
    result = scan_path(EXAMPLES / "csharp-suite")
    assert result.files[0].framework == "C#"
    assert result.helper_assertions == 1
    assert 40 <= result.score < 75


# --------------------------------------------------------------- mutation

def test_stryker_import_plain_verdict():
    summary = analyse_mutation_file(
        EXAMPLES / "mutation" / "stryker-report.json")
    assert summary["tool"] == "Stryker"
    assert summary["caught"] == 3  # 2 killed + 1 timeout
    assert summary["survived"] == 2
    assert summary["no_coverage"] == 1
    assert summary["score_percent"] == 50.0
    assert "caught 3 of 6 deliberate bugs" in summary["verdict"]
    assert summary["risk_survived"]  # payment.ts survivors flagged
    assert "payment.ts:42" in summary["risk_survived"][0]


def test_pit_import_plain_verdict():
    summary = analyse_mutation_file(EXAMPLES / "mutation" / "mutations.xml")
    assert summary["tool"] == "PIT"
    assert summary["caught"] == 1
    assert summary["survived"] == 1
    assert summary["no_coverage"] == 1
    assert "PaymentService.java:42" in summary["risk_survived"][0]


def test_mutation_bad_files_clear_errors(tmp_path):
    with pytest.raises(MutationError, match="not found"):
        analyse_mutation_file(tmp_path / "nope.json")
    bad = _write(tmp_path, "bad.json", "{not json")
    with pytest.raises(MutationError, match="neither Stryker"):
        analyse_mutation_file(bad)
    wrong = _write(tmp_path, "wrong.json", '{"hello": 1}')
    with pytest.raises(MutationError, match="does not look like"):
        analyse_mutation_file(wrong)
    bad_xml = _write(tmp_path, "bad.xml", "<mutations><oops")
    with pytest.raises(MutationError, match="not readable XML"):
        analyse_mutation_file(bad_xml)


def test_mutation_folds_into_report_and_top_fixes(tmp_path, capsys):
    rc = main(["scan", str(EXAMPLES / "playwright-suite"),
               "--mutation",
               str(EXAMPLES / "mutation" / "stryker-report.json")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Deliberate bugs: did the tests catch them?" in out
    assert "deliberate bug(s) survived" in out
    result = scan_path(EXAMPLES / "playwright-suite")
    result.mutation = analyse_mutation_file(
        EXAMPLES / "mutation" / "stryker-report.json")
    assert "deliberate bugs" in render_html(result)
    assert "deliberate bugs" in render_pr_comment(result)
    sarif = json.loads(render_sarif(result))
    rules = {r["id"] for r in
             sarif["runs"][0]["tool"]["driver"]["rules"]}
    assert "survived_mutant" in rules
    assert result.to_dict()["mutation"]["score_percent"] == 50.0


def test_mutation_cli_bad_file_exit_2(capsys):
    rc = main(["scan", str(EXAMPLES / "playwright-suite"),
               "--mutation", "no-such-report.json"])
    assert rc == 2
    assert "mutation report not found" in capsys.readouterr().err


# ---------------------------------------------------------------- Cucumber

def test_feature_discovery_and_framework():
    assert is_test_file(Path("checkout.feature")) == "gherkin"
    assert framework_for(Path("checkout.feature")) == "Cucumber"


def test_feature_no_then_flagged():
    src = """Feature: Shop
  Scenario: Browsing
    Given I open the shop
    When I click around
"""
    result = scan_feature(src, "shop.feature", [])
    assert result.framework == "Cucumber"
    assert {f.kind for f in result.findings} >= {"no_then",
                                                 "no_assertions"}
    assert result.tests[0].assertions == 0


def test_feature_step_def_credit_ts():
    result = scan_path(EXAMPLES / "bdd-suite")
    assert result.files[0].framework == "Cucumber"
    good = result.files[0].tests[0]
    assert good.assertions >= 2
    assert good.helper_assertions == good.assertions
    kinds = {f.kind for f in result.files[0].findings}
    assert "no_then" in kinds
    assert result.files[0].skipped == 1  # @ignore scenario


def test_feature_step_defs_java_and_python(tmp_path):
    _write(tmp_path, "features/pay.feature", """Feature: Pay
  Scenario: Total is right
    Given a basket
    When I pay
    Then the total is "42.00"
    And the receipt says done
""")
    _write(tmp_path, "steps/PaySteps.java", """
public class PaySteps {
    @Then("the total is {string}")
    public void totalIs(String total) {
        assertEquals(total, label.getText());
    }
}
""")
    _write(tmp_path, "steps/receipt_steps.py", '''
from behave import then

@then("the receipt says done")
def receipt_done(context):
    assert context.receipt == "done"
''')
    result = scan_path(tmp_path)
    feature = [f for f in result.files
               if f.framework == "Cucumber"][0]
    scenario = feature.tests[0]
    assert scenario.strong >= 1  # Java assertEquals via step def
    assert scenario.assertions >= 2  # + Python step def
    assert "no_then" not in {f.kind for f in feature.findings}


def test_feature_then_without_step_def_is_weak():
    src = """Feature: Pay
  Scenario: Total
    Given a basket
    Then the total is right
"""
    result = scan_feature(src, "pay.feature", [])
    assert result.tests[0].weak == 1
    assert result.tests[0].assertions == 1


def test_no_then_top_fix_plain_words():
    result = scan_path(EXAMPLES / "bdd-suite")
    titles = [fix["title"] for fix in result.top_fixes()]
    assert any("never check the outcome" in t for t in titles)
    assert "never check the outcome" in render_md(result)


# ------------------------------------------------------------ VS Code ext

def test_vscode_extension_scaffold():
    ext = ROOT / "editors" / "vscode"
    package = json.loads((ext / "package.json").read_text())
    commands = [c["command"] for c in
                package["contributes"]["commands"]]
    assert "whoTestsTheTesters.scanWorkspace" in commands
    assert package["main"] == "./extension.js"
    assert package["version"] == "0.6.0"
    js = (ext / "extension.js").read_text()
    assert "scanWorkspace" in js
    assert "--format" in js and "json" in js
    assert "createDiagnosticCollection" in js
    assert "createStatusBarItem" in js
    assert (ext / "README.md").is_file()


# ------------------------------------------------------------- mixed suite

def test_mixed_framework_labels_everywhere(tmp_path):
    _write(tmp_path, "a.spec.ts",
           "import { test, expect } from '@playwright/test';\n"
           "test('x', async ({ page }) => {"
           " await expect(page).toHaveURL('/done'); });\n")
    _write(tmp_path, "CheckoutTest.java",
           "class CheckoutTest { @Test void x() {"
           " assertEquals(42, total); } }\n")
    _write(tmp_path, "CheckoutTests.cs",
           "public class CheckoutTests { [Test] public void X()"
           " { Assert.AreEqual(42, Total); } }\n")
    _write(tmp_path, "pay.feature",
           "Feature: Pay\n  Scenario: Total\n"
           "    Then the total is right\n")
    result = scan_path(tmp_path)
    frameworks = {f.framework for f in result.files}
    assert frameworks == {"Playwright", "Java", "C#", "Cucumber"}
    md = render_md(result)
    for label in ("Playwright", "Java", "C#", "Cucumber"):
        assert label in md
