# Changelog

## 0.6.0 — 2026-12-19

The "every stack" release: Java, C# and Cucumber suites scan like the
rest, mutation reports answer "did the tests catch deliberate bugs?",
and the score can live in your editor.

### Added
- **Java support** (Selenium/TestNG/JUnit/REST Assured):
  `*Test.java` / `*Tests.java` / `*IT.java` discovery;
  `assertEquals` and AssertJ `assertThat(...).isEqualTo(...)` strong,
  `assertTrue(button.isDisplayed())` weak, REST Assured
  `.statusCode(200)` alone medium vs `.body("total", equalTo(...))`
  strong, Hamcrest matchers, Mockito `verify(...)` as a mock check,
  `Thread.sleep` hard-sleep flag, `@Disabled`/`@Ignore` skip flag,
  and page-object helper credit resolved through Java imports
  (package path → file). Framework label: Java.
- **C# support** (NUnit/xUnit/Playwright .NET): `*Tests.cs`
  discovery; `Assert.AreEqual`/`Assert.Equal` and
  `Expect(...).ToHaveTextAsync(...)` strong, `Assert.IsTrue` /
  `ToBeVisibleAsync()` weak, FluentAssertions `.Should().Be(...)`,
  `Task.Delay`/`Thread.Sleep` flags, `[Ignore]` /
  `[Fact(Skip = ...)]` skips, shared assertion-helper credit.
  Framework label: C#.
- **Mutation report import** — `wttt scan --mutation FILE` reads
  Stryker JSON and PIT `mutations.xml`, folds "tests caught X of Y
  deliberate bugs" into Markdown/HTML/JSON/PR-comment reports,
  lists survivors, pushes survivors in money/login/data code to the
  top of the fix list, and emits SARIF `survived_mutant` results.
  Bad/missing files get a plain error, exit 2.
- **BDD/Cucumber**: `.feature` scenarios are scored; a scenario with
  no Then step is flagged ("never checks the outcome") in findings,
  top fixes and SARIF (`no_then`); step definitions in TypeScript,
  Java and Python earn assertion credit when their text pattern
  (Cucumber expressions like `{string}`/`{int}`, plain text, or
  regex) matches a scenario step; `@ignore` scenarios count as
  skipped; Background steps count for every scenario.
  Framework label: Cucumber.
- **VS Code extension scaffold** in `editors/vscode/` (plain JS, no
  build step, not published): "Who Tests the Testers: Scan
  workspace" / "Scan current file" commands run
  `wttt scan --format json`, show the score/band in the status bar,
  publish findings as inline diagnostics, and print top fixes to an
  output channel. Settings for command, scan path and a warn-under
  bar. `node --check` clean.
- Examples: `examples/java-suite/` (67/100 Risky),
  `examples/csharp-suite/` (55/100 Risky), `examples/bdd-suite/`
  (52/100 Risky), `examples/mutation/` (Stryker + PIT samples) with
  sample reports for each, including a mutation-folded report.
- Mixed suites label every file Playwright / Cypress / Python /
  Java / C# / Cucumber in Markdown, HTML and JSON.

### Changed
- Version 0.6.0. Still stdlib-only, no network calls, nothing
  published yet — local improvement release.

## 0.5.0 — 2026-12-19

The "everyday suites" release: Cypress, import aliases, code-scanning
output, and a trend page you can share.

### Added
- **Cypress support.** `*.cy.ts/js` specs and `cypress/e2e/` folders
  are scanned: `cy.get(...).should('have.text', ...)` is strong,
  `.should('be.visible')` is weak, `cy.contains(...)` pins down real
  text, intercept + `cy.wait('@alias')` assertions count,
  `cy.wait(3000)` is flagged as a hard sleep, `.only`/`.skip`/`xit`
  are caught, Chai `expect(x).to.equal(y)` counts, and custom
  commands (`Cypress.Commands.add('loginAs', ...)`) earn helper
  credit. Every file in the report is labelled with its framework
  (Playwright / Cypress / Python) in Markdown, HTML and JSON.
- **tsconfig/jsconfig path aliases.** `compilerOptions.paths` +
  `baseUrl` are read leniently (comments and trailing commas OK,
  `extends` a relative config works, longest prefix wins), so helpers
  imported as `@/helpers/assertions` resolve to the real file for
  helper credit. Bare baseUrl imports resolve too.
- **SARIF output** — `wttt scan --format sarif` emits valid SARIF
  2.1.0 (rules per gap type, file:line locations, trust score in run
  properties) for GitHub code scanning.
- **Trend dashboard** — `wttt dashboard --history .wttt-history.json
  --out dashboard.html`: one self-contained HTML page with an inline
  SVG score-over-time chart, Fragile/Risky/Trustworthy zones, latest
  fixes and recent scans. Empty and single-scan histories explain
  themselves. History entries now also record top-fix titles (older
  history files still work).
- **Snapshot & mock abuse flags.** Snapshot/photo checks
  (`toMatchSnapshot`, `toHaveScreenshot`, `matchImageSnapshot`) and
  mock-call checks (`toHaveBeenCalled*`, `should('have.been.called')`)
  count as medium, never strong; a test with only those is flagged
  in plain words — a snapshot can photograph the bug, and checking a
  mock proves code talked to a fake, not that the result was right.
- **Pre-commit hook** — `.pre-commit-hooks.yaml` (`wttt-scan`):
  scans changed test files and fails below your `--fail-under` bar.
- **`wttt doctor [path]`** — plain pass/fix checks for Python
  version, config validity, tsconfig aliases, git availability and
  whether the path actually holds tests.
- Examples: `examples/cypress-suite/` (custom command, `@/` alias,
  weak/sleep/snapshot patterns) with sample reports, plus
  `examples/sample-dashboard.html`.

### Changed
- Version 0.5.0. Still stdlib-only, no network calls, nothing
  published yet — local improvement release.

## 0.4.0 — 2026-12-19

The "pull request" release: credit follows real imports, the report
fits in a PR comment, and you can test your AI reviewer.

### Added
- **Import-aware helper resolution.** Helper credit now follows the
  test file's actual imports: TS/JS named (with aliases), default
  (including default-exported page-object classes), and namespace
  imports; extensionless paths, `index` files, `./helpers.js` →
  `helpers.ts`, and re-export chains; Python `from x import y`,
  `import x`, relative imports, and submodule imports. Same-named
  helpers in different files credit the imported one. Name matching
  remains only as a fallback when an import cannot be resolved
  (packages, path aliases), still crediting the smallest definition.
  JSON reports mark every credit with `"source": "import"` or
  `"source": "name"`, plus the helper's file.
- **`wttt judge-kit`** — generates a "test your AI reviewer" kit:
  12 deliberately bad tests (weak oracle on payment, wrong expected
  value, asserting the mock, snapshot-of-bug, healed onto the wrong
  element, retry-masked flake, no assertions, tautology, commented-out
  check, skipped critical test, error-page-counts-as-success,
  happy-path-only) plus 3 good controls, with blind items, a hidden
  answer key, a verdicts template compatible with `wttt judge-eval`,
  and plain-language scoring notes (false accept = rubber stamp).
  Refuses to overwrite a non-empty folder without `--force`.
  `judge-eval` now ignores placeholder verdicts.
- **Diff mode** — `wttt scan --changed` scores only test files
  changed in git (staged, unstaged, untracked); `--changed-base REF`
  diffs against a ref such as `origin/main`. Helpers/imports still
  resolve against the whole tree, and the report states its scope.
  Clear errors when not in a repo or the ref does not exist.
- **PR comment format** — `--format pr-comment`: compact Markdown
  (score, band, trend, heal/flake warnings, top 3 fixes,
  needs-human-eyes count), capped at 4000 characters.
- **Heal + flake in the scan report** — `--heals heals.json` and
  `--flake-report report.json` fold masking rate and flake rate into
  Markdown/HTML/JSON/PR-comment reports with plain verdicts; bad
  masking or flake jumps to the top of the fix list. Bad input files
  produce clear errors, not crashes.
- **Robustness** — BOM and CRLF files scan correctly; minified and
  very-long-line specs do not hang; a generated 500-spec tree scans
  in well under a second locally (test-guarded).

### Changed
- Version 0.4.0. Still stdlib-only, no network calls, nothing
  published yet — local improvement release.

## 0.3.0 — 2026-12-19

The "real suites" release: page objects, config, trends, and a
checklist for proving your tests can actually go red.

### Added
- **Helper / page-object credit.** Scanning a folder now also indexes
  non-test TypeScript/JavaScript and Python files for functions and
  methods that contain checks. When a test calls one
  (`await loginPage.expectLoggedIn()`, `assert_total(...)`), those
  checks are credited to the test, so specs that check through a page
  object are no longer flagged as "checks nothing". Conservative by
  design: helpers without visible checks earn nothing, duplicate names
  credit the smallest definition, one level of helper-calling-helper
  is folded in. Reports note how many checks came via helpers.
- **Config file** — `wttt.toml` or `.wttt.json` in the scanned folder
  (or `--config FILE`): `ignore` globs, default `fail_under` gate,
  `risk_keywords`, and score-band thresholds. CLI flags
  (`--fail-under`, `--ignore`) override config. Clear errors on bad
  config instead of silent surprises.
- **Trend history** — `wttt scan --history .wttt-history.json`
  appends {date, score, band, tests, weak, sleeps} and the report
  says "Up 6 points since last scan" (or warns on a slide) in
  Markdown, HTML and JSON. First run and corrupt history handled
  gracefully.
- **`wttt checklist <path>`** — plain-language "break it on purpose"
  checklist (Markdown): money/login/data tests first, then the
  weakest checks, each with concrete steps — what to break, it must
  go red, undo, it must go green.
- **"Needs human eyes" risk flagging** — files touching payment,
  checkout, auth, login, password, billing, invoice or data are
  listed in every report, even when their score is high.
- Examples: page object (`pages/login-page.ts`), shared helper
  (`helpers/assertions.ts`), a spec that checks only through them
  (`account.spec.ts`), and an example `wttt.toml`. Sample reports
  regenerated: example suite 52/100 Risky (31/100 Fragile without
  helper credit).

### Changed
- Commented-out check detection no longer fires on prose mentioning
  `expect(...)` in a comment; it needs a matcher call.
- Version 0.3.0. Still stdlib-only, no network calls, nothing
  published yet — local improvement release.

## 0.2.0 — 2026-12-19

The "one command" release: point it at your suite, get a clear answer.

### Added
- `wttt scan <path>` — scans Playwright TypeScript/JavaScript specs and
  Python tests, scores what each test actually checks, and reports a
  0–100 trust score with a Fragile / Risky / Trustworthy band, a
  file-by-file table, and the top 5 fixes in plain language with
  file:line references. Flags tests that check nothing, visibility-only
  tests, hard sleeps (`waitForTimeout` / `time.sleep`), skipped tests,
  leftover `.only`, and commented-out checks.
- Report formats: `--format md|html|json` with `--out FILE`. The HTML
  report is a single self-contained, print-friendly file.
- `wttt scan --fail-under <score>` — CI gate that exits non-zero when
  the trust score drops below your bar (GitHub Actions snippet in README).
- `wttt flake <report.json>` — reads Playwright JSON reporter output,
  computes the flake rate (passed only after a re-run), names the
  flakiest tests, and gives a plain-language verdict.
- Examples: `examples/playwright-suite/` (strong, weak and
  flaky-pattern specs + sample JSON report) and generated
  `examples/sample-report.md` / `.html`.
- Robustness: skips `node_modules`/build folders, caps huge files,
  handles binary/unreadable files, empty folders and unicode with
  clear messages and exit codes. No network calls, no new dependencies.

### Changed
- README rewritten in plain language with a 1-command quickstart.
- Existing commands (`score-oracle`, `heal-audit`, `judge-eval`,
  `route`) unchanged; friendlier error messages.

## 0.1.0

- Oracle-strength scoring for Python tests, heal audit, LLM-judge
  evaluation, and trust routing, with the `wttt` CLI.
