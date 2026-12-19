# Who Tests the Testers?

**Your tests are green. But are they actually catching bugs?**

AI now writes tests for us. They look right, they pass, the dashboard is
happy — and sometimes they would stay green even if the feature broke.
A test that only checks "the button is visible" does not check that
anything worked.

This tool reads your test suite and answers one simple question:
**does this test check anything real?** You get one clear score, a band,
and the first things to fix — in plain language, with file and line
numbers.

By **Ankit Kumar Mistri** · https://ankitmistri.com

Not ready to run a tool yet? Take the free 3-minute
[AI Test Trust Scorecard](https://who-tests-the-testers.kit.com/78a14a9040)
— 10 simple questions, a Fragile / Risky / Trustworthy score, and the one
fix to make first.

## Quickstart (1 command)

```bash
pip install git+https://github.com/Myzteriouz/who-tests-the-testers.git
# (PyPI release coming; or: pip install -e . from a clone)
wttt scan tests/
```

Point it at the folder with your Playwright specs (`.spec.ts` / `.spec.js`),
Cypress specs (`.cy.ts` / `cypress/e2e/`), Python tests (`test_*.py`),
Java tests (`*Test.java` / `*IT.java`), C# tests (`*Tests.cs`) or
Cucumber features (`.feature`). Mixed suites are fine — every file is
labelled with its framework. You will get a report like:

```
## Trust score: 52/100 — 🟠 Risky

Mostly fine, with blind spots. There is real protection in places, but
bugs can slip through the gaps below.

## Fix these first
1. 1 test(s) check nothing at all — They run steps but never check the
   result... `login.spec.ts:25`
👀 Needs human eyes: `checkout.spec.ts`, `login.spec.ts` — money and
login flows a person should always review.
2. 4 test(s) only check that things exist — "Button is visible" is not
   the same as "it worked"...
```

Want a shareable page for your team?

```bash
wttt scan tests/ --format html --out trust-report.html
```

One self-contained HTML file. No external assets. Open it, print it,
send it to your lead.

## What the score means

| Score | Band | In plain words |
|------:|------|----------------|
| 0–39 | 🔴 Fragile | Green, but not safe. Tests can pass while the product is broken. |
| 40–74 | 🟠 Risky | Mostly fine, with blind spots bugs can slip through. |
| 75–100 | 🟢 Trustworthy | Green means green. Checks pin down real results. |

How it works: every test is scored by what it checks. Exact results
(this amount, this message, this URL) score high. "Something is visible"
scores low. Tests that check nothing score zero. Hard sleeps
(`waitForTimeout`), skipped tests, leftover `.only`, and commented-out
checks pull the score down, because each one quietly removes protection.

**Page objects and helpers count.** If your spec calls
`await loginPage.expectLoggedIn()`, the checks inside that method are
credited to the test — a spec with no `expect(...)` of its own is not
"checking nothing" when its page object does the checking. The report
tells you how many checks came via helpers. Credit follows your actual
imports (named, default, namespace, index files, Python imports too),
so if two helpers share a name, the one your test really imports is
the one credited — JSON reports mark each credit `"source": "import"`
or `"source": "name"` (the conservative fallback when an import
cannot be resolved, which credits the smallest same-named helper).

**Snapshots and mocks are not proof.** A test whose only check is a
snapshot/photo gets flagged — a snapshot can photograph the bug and
then guard it forever. Same for a test that only checks a mock was
called: that proves the code talked to a fake, not that the user got
the right result. Both still count, but neither counts as strong, and
the report tells you to add a check of a real result.

**Money, login and data get flagged.** Files touching payment,
checkout, auth, login, password, billing, invoice or data appear under
"👀 Needs human eyes" — however green they look, a person should review
changes there. Not every test deserves the same level of trust.

One honest test of any suite: break something on purpose — a price, a
calculation, a validation — and run the tests. If they stay green, they
were not protecting you. Like testing a smoke alarm with a match.

## Commands

| Command | What it does |
|---------|--------------|
| `wttt scan <path>` | Trust report for a folder/file of tests (Markdown) |
| `wttt scan <path> --format html\|json --out FILE` | Same report as a shareable HTML page or JSON |
| `wttt scan <path> --fail-under 60` | CI gate: exit non-zero if the score drops below 60 |
| `wttt scan <path> --history .wttt-history.json` | Save the score and show the trend vs last scan |
| `wttt checklist <path>` | "Break it on purpose" checklist: what to break, what must go red |
| `wttt flake <report.json>` | How flaky was that Playwright run? (JSON reporter output) |
| `wttt score-oracle <file.py>` | Score how strongly one Python test file checks results |
| `wttt heal-audit <heals.json>` | Audit self-healing repairs: are heals hiding bugs? |
| `wttt judge-kit` | Generate a 'test your AI reviewer' kit (12 deliberately bad tests + 3 good controls) |
| `wttt judge-eval <trap.json> <verdicts.json>` | Score the AI reviewer's verdicts against the kit's answer key |
| `wttt scan <path> --changed` | Scan only test files changed in git (add `--changed-base origin/main` for a PR) |
| `wttt scan <path> --format pr-comment` | Compact Markdown comment for a pull request |
| `wttt scan <path> --heals heals.json --flake-report report.json` | Fold heal masking + flake rate into the report |
| `wttt scan <path> --mutation stryker-report.json` | Fold a mutation report (Stryker JSON or PIT `mutations.xml`) into the report: did the tests catch deliberate bugs? |
| `wttt route <scores.json>` | Which tests need human eyes, and which can flow through? |
| `wttt scan <path> --format sarif --out results.sarif` | SARIF for GitHub code scanning (findings next to the code) |
| `wttt dashboard --history .wttt-history.json --out dashboard.html` | Trend page: is the suite getting more trustworthy? |
| `wttt doctor <path>` | Plain pass/fix checks: Python, config, git, test files |

### Break it on purpose

```bash
wttt checklist tests/ --out break-it-checklist.md
```

A green suite proves nothing until you have seen it go red. This picks
the tests that matter most (money/login/data first, then the weakest
checks) and gives you concrete steps for each: what to break, run just
that test, it must go red; undo, it must go green. Like testing a
smoke alarm with a match.

### Cypress suites work too

```bash
wttt scan cypress/e2e/
```

Cypress checks are read the way you write them:
`cy.get('[data-cy=total]').should('have.text', '₹1,499.00')` is strong,
`.should('be.visible')` is weak, `cy.wait(3000)` is a hard sleep (but
`cy.wait('@pay')` after an intercept is exactly right), and custom
commands (`cy.loginAs(...)`) earn credit for the checks inside them.
Chai style counts too: `expect(total).to.equal(1499)`. Every file in
the report is labelled Playwright, Cypress or Python.

Import aliases resolve as well: if your `tsconfig.json` /
`jsconfig.json` maps `@/*` to your source folder, a helper imported as
`@/helpers/assertions` is followed to the real file — comments and
trailing commas in the config are fine.

### Java, C# and Cucumber suites work too

```bash
wttt scan src/test/java/
wttt scan tests/            # C# *Tests.cs and .feature files included
```

Java (Selenium/TestNG/JUnit/REST Assured): `assertEquals("£42.00",
label.getText())` and AssertJ `assertThat(total).isEqualTo(42)` are
strong, `assertTrue(button.isDisplayed())` is weak, a REST Assured
`.statusCode(200)` on its own is only medium (add
`.body("total", equalTo("42.00"))` to pin the result down),
`Thread.sleep` is a hard sleep and `@Disabled` protects nothing.
Page-object helper methods earn credit, resolved through your imports.

C# (NUnit/xUnit/Playwright .NET): `Assert.AreEqual` /
`Assert.Equal` and `Expect(banner).ToHaveTextAsync("Order confirmed")`
are strong, `Assert.IsTrue(...)` and `ToBeVisibleAsync()` are weak,
`Task.Delay` / `Thread.Sleep` are hard sleeps, `[Ignore]` and
`[Fact(Skip = ...)]` are skipped tests.

Cucumber: every scenario is scored, and a scenario with **no Then
step** is flagged in plain words — it never checks the outcome, so it
passes even if the feature does the wrong thing. Step definitions in
TypeScript, Java and Python earn assertion credit when their text
pattern (`the total charged is {string}`) matches a scenario step.

### Deliberate bugs: mutation reports

```bash
wttt scan tests/ --mutation stryker-report.json
wttt scan src/test/java/ --mutation target/pit-reports/mutations.xml
```

Mutation testing plants small deliberate bugs and checks whether the
tests notice. Feed the report in (Stryker JSON or PIT XML) and the
trust report answers in plain words: "tests caught 3 of 6 deliberate
bugs" — with every survivor listed, and survivors in money/login/data
code pushed to the top of the fix list. A survivor is a real bug that
could ship on a green build.

### In VS Code

`editors/vscode/` holds a plain-JavaScript extension (no build step,
not published yet): **"Who Tests the Testers: Scan workspace"** shows
the trust score in the status bar and puts every finding inline in
the Problems panel. Open that folder in VS Code and press F5 to try
it; see its README for settings and sideloading.

### Track the trend

```bash
wttt scan tests/ --history .wttt-history.json
```

Each scan appends its score to a small JSON file you can commit. The
report then says it plainly: "Up 6 points since last scan" — or warns
you when the suite quietly slides backwards.

Want the picture? Turn the history into one shareable page:

```bash
wttt dashboard --history .wttt-history.json --out dashboard.html
```

Score over time with the Fragile/Risky/Trustworthy zones behind it,
the latest fixes, and recent scans. One self-contained HTML file.

### Config file (optional)

Drop a `wttt.toml` (or `.wttt.json`) in the folder you scan to set
things once. Command-line flags win over the file.

```toml
ignore = ["legacy/**", "generated/**"]   # leave these out of the scan
fail_under = 60                          # default CI gate
risk_keywords = ["payment", "checkout", "auth", "login", "wallet"]

[bands]                                  # score bands (defaults shown)
risky = 40
trustworthy = 75
```

### In a pull request

```bash
wttt scan tests/ --changed-base origin/main --format pr-comment
```

Only the test files in this change get scored (helpers and imports
still resolve against the whole tree), and the output is a compact
comment: score, band, trend, top 3 fixes, and how many files need
human eyes. `--changed` on its own covers staged, unstaged and
untracked files in your working tree.

### Test your AI reviewer

If AI reviews AI-written tests, someone still has to check the
reviewer:

```bash
wttt judge-kit
# show your reviewer judge-kit/blind_items.json (not the answer key),
# fill in judge-kit/verdicts.json, then:
wttt judge-eval judge-kit/trap_set.json judge-kit/verdicts.json
```

The kit holds 12 deliberately bad tests — visibility-only on a payment
page, asserting the mock, a snapshot of a bug, a heal that clicked
"Pay later" instead of "Pay now" — plus 3 good controls. A reviewer
that approves broken tests is a rubber stamp, not a reviewer: watch
the **false accepts**.

### Heals and flake, in the same report

```bash
wttt scan tests/ --heals heals.json --flake-report report.json
```

Self-healing that passed on a broken build (masking) and tests that
only passed after a re-run jump to the top of the fix list, because
those mean green is actively lying — not just weak in theory.

### Flaky runs

```bash
npx playwright test --reporter=json > report.json
wttt flake report.json
```

A test that passes on the third try is not passing. It is guessing.
This counts tests that only passed after a re-run and names the worst
offenders.

## Use it in GitHub Actions

Fail the build if the trust score drops below your bar:

```yaml
name: Test trust gate
on: [pull_request]
jobs:
  trust:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/Myzteriouz/who-tests-the-testers.git
      - run: wttt scan tests/ --fail-under 60
```

Start with a bar your suite already clears, then raise it as you fix
the top items. A gate nobody can pass just gets deleted.

Prefer findings next to the code? SARIF feeds GitHub code scanning:

```yaml
      - run: wttt scan tests/ --format sarif --out results.sarif
      - uses: github/codeql-action/upload-sarif@v3
        with: { sarif_file: results.sarif }
```

Each gap (checks nothing, snapshot-only, mock-only, hard sleep,
leftover `.only`…) becomes an annotation on the exact line.

Or catch it before the commit, with pre-commit:

```yaml
repos:
  - repo: https://github.com/Myzteriouz/who-tests-the-testers
    rev: v0.6.0
    hooks:
      - id: wttt-scan
        args: [--fail-under, "60"]
```

Prefer a comment over a gate? Post the changed-files report on the PR:

```yaml
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - run: pip install git+https://github.com/Myzteriouz/who-tests-the-testers.git
      - run: wttt scan tests/ --changed-base origin/main
               --format pr-comment > comment.md
      - run: gh pr comment ${{ github.event.pull_request.number }}
               --body-file comment.md
        env: { GH_TOKEN: "${{ github.token }}" }
```

## Examples

- `examples/playwright-suite/` — four specs: one strong, one
  visibility-only, one flaky-pattern (sleeps + a skip), and one that
  checks everything through a page object + helper (`pages/`,
  `helpers/`), plus a sample Playwright JSON report and an example
  `wttt.toml`.
- `examples/sample-report.md` / `examples/sample-report.html` — the
  report those specs produce (52/100, Risky; without helper credit
  the same suite would score 31, Fragile — the page-object spec would
  look like it checks nothing).
- `examples/cypress-suite/` — a Cypress payment spec with a custom
  command, an `@/` alias import (see its `tsconfig.json`), a weak
  visibility-only test, a `cy.wait(2000)` sleep and a snapshot-only
  test; `examples/sample-cypress-report.md` / `.html` is its report
  (58/100, Risky).
- `examples/sample-dashboard.html` — the trend dashboard page.
- `examples/java-suite/` — JUnit + REST Assured checkout tests with a
  page-object helper (`sample-java-report.md` / `.html`, 67/100 Risky).
- `examples/csharp-suite/` — NUnit + Playwright .NET checkout tests
  with a shared assertion helper (`sample-csharp-report.md` / `.html`,
  55/100 Risky).
- `examples/bdd-suite/` — Cucumber checkout scenarios + TypeScript
  step definitions, including one scenario with no Then step
  (`sample-bdd-report.md` / `.html`, 52/100 Risky).
- `examples/mutation/` — sample Stryker JSON and PIT XML reports;
  `examples/sample-mutation-report.md` folds the Stryker one into the
  Playwright report.

```bash
wttt scan examples/playwright-suite
wttt scan examples/cypress-suite
wttt scan examples/java-suite
wttt scan examples/csharp-suite
wttt scan examples/bdd-suite
wttt scan examples/playwright-suite --mutation examples/mutation/stryker-report.json
wttt checklist examples/playwright-suite
wttt flake examples/playwright-suite/playwright-report.json
wttt doctor examples/playwright-suite
```

## As a library

```python
from who_tests_the_testers import scan_path, render_md, analyse_flake_file

result = scan_path("tests/")
print(result.score, result.band)
print(render_md(result))
```

## Install from source

```bash
git clone https://github.com/Myzteriouz/who-tests-the-testers
cd who-tests-the-testers
pip install -e ".[dev]"
pytest -q
```

Python 3.10+. No runtime dependencies, no network calls.

## Roadmap

- Trend tracking per folder and per author (suite-level trend is in)
- Publish to PyPI so `pip install who-tests-the-testers` just works
- Heal-audit from real self-healing tool logs (JSON input is in)
- A hosted report you can link from a pull request

## Licence

MIT — see [LICENSE](LICENSE). Contributions welcome, see
[CONTRIBUTING.md](CONTRIBUTING.md).

*Generated reports carry one line of credit: "Generated by Who Tests
the Testers — ankitmistri.com". If the tool helps your team, that line
helps the next team find it.*
