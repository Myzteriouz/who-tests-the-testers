# Who Tests the Testers — VS Code extension

**Your tests are green. But are they actually catching bugs?**

One command scans your test suite (Playwright, Cypress, Python, Java,
C#, Cucumber) and shows a plain-language trust score in the status
bar, with every finding inline in the Problems panel: tests that check
nothing, "button is visible" checks, hard sleeps, skipped tests,
scenarios with no Then step.

Everything runs locally with your own `wttt` install. Nothing is sent
anywhere.

## Try it (sideload, not published yet)

1. Install the scanner:
   ```bash
   pip install git+https://github.com/Myzteriouz/who-tests-the-testers.git
# (PyPI release coming; or: pip install -e . from a clone)
   ```
2. Open this folder (`editors/vscode`) in VS Code and press **F5**
   (Run Extension). A new VS Code window opens with the extension loaded.
   - Or copy this folder into `~/.vscode/extensions/` and restart VS Code.
3. Open your project, then run **“Who Tests the Testers: Scan
   workspace”** from the Command Palette (or click the status-bar item).
4. Read the score, then the Problems panel: fix the top items first.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `whoTestsTheTesters.command` | `wttt` | How to run the scanner, e.g. `python3 -m who_tests_the_testers.cli` |
| `whoTestsTheTesters.scanPath` | `.` | Folder to scan, relative to the workspace root (e.g. `tests`) |
| `whoTestsTheTesters.failUnder` | `0` | Warn when the trust score is below this number |

## Commands

- **Who Tests the Testers: Scan workspace** — scan `scanPath`.
- **Who Tests the Testers: Scan current file** — scan just the open file.

Plain JavaScript, no build step, no dependencies. `node --check
extension.js` syntax-checks it.
