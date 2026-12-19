// Who Tests the Testers — VS Code extension (plain JS, no build step).
//
// One command runs `wttt scan <path> --format json`, shows the trust
// score in the status bar, and puts every finding inline as a
// diagnostic, in plain language. Nothing is sent anywhere: the scan
// runs locally, on your machine, with your own wttt install.
'use strict';

const vscode = require('vscode');
const { execFile } = require('child_process');
const path = require('path');

let statusBar;
let diagnostics;
let output;

const SEVERITY = {
  no_assertions: vscode.DiagnosticSeverity.Error,
  no_then: vscode.DiagnosticSeverity.Error,
  only: vscode.DiagnosticSeverity.Error,
  weak_only: vscode.DiagnosticSeverity.Warning,
  snapshot_only: vscode.DiagnosticSeverity.Warning,
  mock_only: vscode.DiagnosticSeverity.Warning,
  hard_sleep: vscode.DiagnosticSeverity.Warning,
  commented_assertion: vscode.DiagnosticSeverity.Warning,
  skipped: vscode.DiagnosticSeverity.Information,
  retries: vscode.DiagnosticSeverity.Information,
};

const BAND_ICON = { Fragile: '$(error)', Risky: '$(warning)', Trustworthy: '$(check)' };

function config() {
  return vscode.workspace.getConfiguration('whoTestsTheTesters');
}

// "python3 -m who_tests_the_testers.cli" -> ["python3", ["-m", ...]]
// Quoted paths with spaces are kept together.
function splitCommand(command) {
  const parts = [];
  const re = /"([^"]+)"|'([^']+)'|(\S+)/g;
  let m;
  while ((m = re.exec(command)) !== null) {
    parts.push(m[1] || m[2] || m[3]);
  }
  return parts;
}

function runScan(scanTarget, workspaceRoot) {
  const cfg = config();
  const parts = splitCommand(cfg.get('command') || 'wttt');
  if (!parts.length) {
    return Promise.reject(new Error('whoTestsTheTesters.command is empty.'));
  }
  const args = parts.slice(1).concat(['scan', scanTarget, '--format', 'json']);
  return new Promise((resolve, reject) => {
    execFile(parts[0], args, { cwd: workspaceRoot, maxBuffer: 32 * 1024 * 1024 },
      (error, stdout, stderr) => {
        if (stdout && stdout.trim().startsWith('{')) {
          try {
            resolve(JSON.parse(stdout));
            return;
          } catch (e) {
            reject(new Error('Could not read the scan report: ' + e.message));
            return;
          }
        }
        const detail = (stderr || (error && error.message) || '').trim();
        reject(new Error(detail || 'The scan produced no report.'));
      });
  });
}

function showReport(report, workspaceRoot) {
  const score = Math.round(report.score);
  statusBar.text = `${BAND_ICON[report.band] || '$(beaker)'} Test trust: ${score}/100 ${report.band}`;
  statusBar.tooltip =
    `${report.band_meaning}\n` +
    `${report.total_tests} test(s), ${report.assertions} check(s) ` +
    `(${report.strong} strong, ${report.weak} weak).\n` +
    'Click to scan again.';
  statusBar.show();

  diagnostics.clear();
  const byFile = new Map();
  for (const file of report.files || []) {
    for (const finding of file.findings || []) {
      const uri = vscode.Uri.file(path.join(workspaceRoot, file.path));
      const line = Math.max(0, (finding.line || 1) - 1);
      const range = new vscode.Range(line, 0, line, 200);
      const diag = new vscode.Diagnostic(
        range,
        finding.detail,
        SEVERITY[finding.kind] || vscode.DiagnosticSeverity.Warning);
      diag.source = 'Who Tests the Testers';
      diag.code = finding.kind;
      if (!byFile.has(uri.toString())) {
        byFile.set(uri.toString(), { uri, items: [] });
      }
      byFile.get(uri.toString()).items.push(diag);
    }
  }
  for (const { uri, items } of byFile.values()) {
    diagnostics.set(uri, items);
  }

  output.clear();
  output.appendLine(`Trust score: ${score}/100 — ${report.band}`);
  output.appendLine(report.band_meaning);
  output.appendLine('');
  output.appendLine('Fix these first:');
  (report.top_fixes || []).forEach((fix, i) => {
    output.appendLine(`${i + 1}. ${fix.title} — ${fix.detail}`);
    (fix.examples || []).forEach((ex) => output.appendLine(`   - ${ex}`));
  });
  if ((report.risk_areas || []).length) {
    output.appendLine('');
    output.appendLine('Needs human eyes (money/login/data):');
    report.risk_areas.forEach((area) => output.appendLine(`- ${area.path}`));
  }
  if (report.mutation) {
    output.appendLine('');
    output.appendLine(
      `Deliberate bugs: tests caught ${report.mutation.caught} of ` +
      `${report.mutation.total} (${Math.round(report.mutation.score_percent)}%).`);
  }

  const failUnder = config().get('failUnder') || 0;
  if (failUnder > 0 && score < failUnder) {
    vscode.window.showWarningMessage(
      `Test trust ${score}/100 (${report.band}) is below your ${failUnder} bar. ` +
      'See the Problems panel for what to fix first.');
  } else {
    vscode.window.showInformationMessage(
      `Test trust: ${score}/100 — ${report.band}. ` +
      `${report.total_tests} test(s) scanned.`);
  }
}

async function scan(scanTarget) {
  const folders = vscode.workspace.workspaceFolders;
  if (!folders || !folders.length) {
    vscode.window.showErrorMessage('Open a folder first, then scan it.');
    return;
  }
  const root = folders[0].uri.fsPath;
  statusBar.text = '$(sync~spin) Scanning tests…';
  statusBar.show();
  try {
    const report = await runScan(scanTarget, root);
    showReport(report, root);
  } catch (error) {
    statusBar.text = '$(error) Test trust: scan failed';
    statusBar.tooltip = String(error.message || error);
    output.clear();
    output.appendLine('The scan did not run:');
    output.appendLine(String(error.message || error));
    output.appendLine('');
    output.appendLine('Is wttt installed? Try: pip install who-tests-the-testers');
    output.appendLine('Or set whoTestsTheTesters.command in Settings.');
    output.show(true);
    vscode.window.showErrorMessage(
      'Who Tests the Testers: scan failed. See the output panel for the plain reason.');
  }
}

function activate(context) {
  statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 90);
  statusBar.command = 'whoTestsTheTesters.scanWorkspace';
  statusBar.text = '$(beaker) Test trust: not scanned yet';
  statusBar.tooltip = 'Who Tests the Testers — click to scan your test suite.';
  statusBar.show();

  diagnostics = vscode.languages.createDiagnosticCollection('whoTestsTheTesters');
  output = vscode.window.createOutputChannel('Who Tests the Testers');

  context.subscriptions.push(
    statusBar,
    diagnostics,
    output,
    vscode.commands.registerCommand('whoTestsTheTesters.scanWorkspace', () => {
      scan(config().get('scanPath') || '.');
    }),
    vscode.commands.registerCommand('whoTestsTheTesters.scanCurrentFile', () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) {
        vscode.window.showErrorMessage('Open a test file first.');
        return;
      }
      scan(editor.document.uri.fsPath);
    }),
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
