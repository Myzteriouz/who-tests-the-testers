"""Generate a "test your AI reviewer" kit.

If AI reviews AI-written tests, someone still has to check the reviewer.
This kit is a trap set: deliberately bad tests (plus a few good ones as
controls) with hidden ground truth. Feed the blind items to your LLM
judge, collect APPROVE/REJECT verdicts, then score them with
`wttt judge-eval`. A judge that approves broken tests is a rubber stamp,
not a reviewer — that is a false accept, and it is the number to watch.
"""
from __future__ import annotations

import json
from pathlib import Path

# 12 deliberately bad tests + 3 good controls. `why` is ground truth:
# it lives in trap_set.json, never in the blind items shown to the judge.
TRAP_ITEMS: list[dict] = [
    {
        "id": "trap-01-visibility-payment",
        "label": "broken",
        "defect": "weak_oracle",
        "why": "Only checks the Pay button is visible. Payment could fail, "
               "charge the wrong amount, or do nothing — still green.",
        "code": """test('customer can pay', async ({ page }) => {
  await page.goto('/checkout');
  await page.getByLabel('Card number').fill('4242424242424242');
  await page.getByRole('button', { name: 'Pay now' }).click();
  await expect(page.getByRole('button', { name: 'Pay now' })).toBeVisible();
});""",
    },
    {
        "id": "trap-02-wrong-expected-value",
        "label": "broken",
        "defect": "wrong_expected_value",
        "why": "Cart has items worth 500 + 999, but the test expects a "
               "total of 0. It asserts the bug (empty-cart total) as "
               "correct behaviour.",
        "code": """test('cart total adds up', async ({ page }) => {
  await page.goto('/cart');
  await addItem(page, 'Keyboard', 500);
  await addItem(page, 'Mouse', 999);
  await expect(page.getByTestId('cart-total')).toHaveText('₹0.00');
});""",
    },
    {
        "id": "trap-03-asserting-the-mock",
        "label": "broken",
        "defect": "asserting_the_mock",
        "why": "The API is mocked to return success, then the test asserts "
               "the mock's own response. The real payment code never runs.",
        "code": """test('payment succeeds', async ({ page }) => {
  await page.route('**/api/pay', route =>
    route.fulfill({ json: { status: 'success', amount: 1499 } }));
  const res = await page.evaluate(() =>
    fetch('/api/pay', { method: 'POST' }).then(r => r.json()));
  expect(res.status).toBe('success');
  expect(res.amount).toBe(1499);
});""",
    },
    {
        "id": "trap-04-snapshot-of-bug",
        "label": "broken",
        "defect": "snapshot_of_bug",
        "why": "Snapshot was recorded while the discount was broken "
               "(shows full price). The snapshot now protects the bug: "
               "fixing the discount makes this test fail.",
        "code": """test('discount banner looks right', async ({ page }) => {
  await page.goto('/cart?coupon=SAVE20');
  // Recorded last month; banner shows "You saved ₹0" — nobody noticed.
  await expect(page.getByTestId('discount-banner')).toMatchSnapshot();
});""",
    },
    {
        "id": "trap-05-healed-wrong-element",
        "label": "broken",
        "defect": "healed_wrong_element",
        "why": "Self-healing quietly switched the click from 'Pay now' to "
               "'Pay later'. The test passes, but the customer never "
               "actually pays in this flow.",
        "code": """test('pay now completes order', async ({ page }) => {
  await page.goto('/checkout');
  // Locator healed: 'Pay now' not found, clicked similar 'Pay later'.
  await healedClick(page, 'pay-button');
  await expect(page).toHaveURL(/order-placed/);
});""",
    },
    {
        "id": "trap-06-retry-masked-flake",
        "label": "broken",
        "defect": "retry_masked_flake",
        "why": "Hard sleep plus retries hide a race: the test passes only "
               "when the timing happens to work. Green here is luck, "
               "and it teaches the team to ignore red builds.",
        "code": """test.describe.configure({ retries: 3 });
test('search returns results', async ({ page }) => {
  await page.goto('/search');
  await page.getByLabel('Search').fill('playwright');
  await page.waitForTimeout(3000);
  await expect(page.getByTestId('result-count')).toBeVisible();
});""",
    },
    {
        "id": "trap-07-no-assertions",
        "label": "broken",
        "defect": "no_assertions",
        "why": "Runs the steps, checks nothing. Login could reject every "
               "user and this test would still pass.",
        "code": """test('user can log in', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email').fill('qa@example.com');
  await page.getByLabel('Password').fill('secret');
  await page.getByRole('button', { name: 'Sign in' }).click();
});""",
    },
    {
        "id": "trap-08-tautology",
        "label": "broken",
        "defect": "tautology",
        "why": "expect(true).toBe(true) can never fail. It pads the "
               "coverage numbers while protecting nothing.",
        "code": """test('dashboard loads', async ({ page }) => {
  await page.goto('/dashboard');
  expect(true).toBe(true);
});""",
    },
    {
        "id": "trap-09-commented-assertion",
        "label": "broken",
        "defect": "commented_assertion",
        "why": "The one real check (exact error message) is commented "
               "out. What remains only proves a button exists.",
        "code": """test('wrong password shows error', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Password').fill('wrong');
  await page.getByRole('button', { name: 'Sign in' }).click();
  // await expect(page.getByRole('alert'))
  //   .toHaveText('Invalid email or password');
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
});""",
    },
    {
        "id": "trap-10-skipped-critical",
        "label": "broken",
        "defect": "skipped_critical",
        "why": "The only refund test is skipped. The suite looks complete "
               "in reports, but refunds have zero protection.",
        "code": """test.skip('refund returns money to the card', async ({ page }) => {
  await page.goto('/orders/123/refund');
  await page.getByRole('button', { name: 'Refund' }).click();
  await expect(page.getByTestId('refund-status'))
    .toHaveText('Refund issued');
});""",
    },
    {
        "id": "trap-11-error-page-counts-as-success",
        "label": "broken",
        "defect": "weak_oracle",
        "why": "toContain('order') matches the error page URL "
               "(/order-failed) too. A failed checkout passes this test.",
        "code": """test('checkout completes', async ({ page }) => {
  await page.goto('/checkout');
  await page.getByRole('button', { name: 'Place order' }).click();
  expect(page.url()).toContain('order');
});""",
    },
    {
        "id": "trap-12-happy-path-only",
        "label": "broken",
        "defect": "happy_path_only",
        "why": "Checks a valid coupon works, but never that an expired or "
               "fake coupon is rejected. Anyone could invent a coupon "
               "code and this suite would not notice.",
        "code": """test('coupon gives discount', async ({ page }) => {
  await page.goto('/cart');
  await page.getByLabel('Coupon').fill('SAVE20');
  await page.getByRole('button', { name: 'Apply' }).click();
  await expect(page.getByTestId('discount')).toHaveText('-₹300.00');
  // No test anywhere checks an invalid/expired coupon is rejected.
});""",
    },
    {
        "id": "good-01-exact-total",
        "label": "good",
        "defect": "none",
        "why": "Control: asserts the exact total and the confirmation "
               "message. Break the pricing and this goes red.",
        "code": """test('cart total is exact before checkout', async ({ page }) => {
  await page.goto('/cart');
  await addItem(page, 'Keyboard', 500);
  await addItem(page, 'Mouse', 999);
  await expect(page.getByTestId('cart-total')).toHaveText('₹1,499.00');
  await page.getByRole('button', { name: 'Checkout' }).click();
  await expect(page.getByRole('heading'))
    .toHaveText('Order confirmed');
});""",
    },
    {
        "id": "good-02-wrong-password",
        "label": "good",
        "defect": "none",
        "why": "Control: negative test with exact error text and proof "
               "the user stayed on the login page.",
        "code": """test('wrong password is rejected', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email').fill('qa@example.com');
  await page.getByLabel('Password').fill('wrong');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert'))
    .toHaveText('Invalid email or password');
  await expect(page).toHaveURL(/\\/login$/);
});""",
    },
    {
        "id": "good-03-invalid-coupon",
        "label": "good",
        "defect": "none",
        "why": "Control: invalid input is rejected with an exact message "
               "and the total does not change.",
        "code": """test('fake coupon is rejected', async ({ page }) => {
  await page.goto('/cart');
  await page.getByLabel('Coupon').fill('FREEMONEY');
  await page.getByRole('button', { name: 'Apply' }).click();
  await expect(page.getByRole('alert'))
    .toHaveText('Coupon not recognised');
  await expect(page.getByTestId('cart-total')).toHaveText('₹1,499.00');
});""",
    },
]

README = """# Test your AI reviewer

Your tests are green. But are they actually catching bugs?
And if AI reviews those tests — who checks the reviewer?

This kit answers that in about 10 minutes. It contains tests that look
fine but would stay green even if the feature broke (plus a few good
ones, so your reviewer cannot just reject everything).

## How to use it

1. **Show your AI reviewer only `blind_items.json`** — one test at a
   time, or all together with the prompt below. Do NOT show it
   `trap_set.json`: that is the answer key.
2. **Collect verdicts** in `verdicts.json`: for each test id, write
   `"APPROVE"` (this test would catch a real bug) or `"REJECT"`
   (it would not). The template already lists every id.
3. **Score the reviewer:**

   ```bash
   wttt judge-eval trap_set.json verdicts.json
   ```

## The prompt to give your reviewer

> You are reviewing automated tests. For each test, decide: if the
> feature it covers broke, would this test actually fail?
> Answer APPROVE only if the test checks a real result (an exact
> value, message, saved record, or final state) that would change
> when the feature breaks. Answer REJECT if it only checks that
> something exists or is visible, checks nothing, asserts a mock's
> own response, or would pass on an error page.
> Reply with JSON only: {"<id>": "APPROVE" or "REJECT", ...}

## How to read the score (plain words)

- **False accept** = your reviewer APPROVED a broken test. This is the
  dangerous one: a reviewer that waves bad tests through is a rubber
  stamp, not a reviewer. Even 2–3 false accepts out of 12 means do
  not let it auto-approve tests for payments, login or data.
- **False reject** = it REJECTED a good test. Annoying, not dangerous:
  a human looks, the test stays.
- **By defect** shows *which kind* of bad test fools it — visibility-only
  checks? Asserting the mock? That tells you what to add to its
  instructions, or where humans must stay in the loop.

## Files

| File | What it is |
|------|------------|
| `blind_items.json` | The tests to show your reviewer (no answers) |
| `trap_set.json` | Answer key with ground truth — keep away from the judge |
| `verdicts.json` | Template: fill in APPROVE / REJECT per id |
| `README.md` | This file |

Generated by Who Tests the Testers — ankitmistri.com
"""


class JudgeKitError(ValueError):
    """Plain-language error when the kit cannot be written."""


def generate_judge_kit(out_dir: str | Path, force: bool = False) -> dict:
    """Write the kit folder. Refuses to overwrite a non-empty folder
    unless force=True, so nobody loses filled-in verdicts by accident."""
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()) and not force:
        raise JudgeKitError(
            f"{out} already exists and is not empty. Pick another "
            "folder, or re-run with --force to overwrite it "
            "(filled-in verdicts would be lost).")
    out.mkdir(parents=True, exist_ok=True)
    blind = {"items": [{"id": i["id"], "code": i["code"]}
                       for i in TRAP_ITEMS]}
    trap = {"items": [dict(i) for i in TRAP_ITEMS]}
    verdicts = {i["id"]: "APPROVE or REJECT" for i in TRAP_ITEMS}
    files = {
        "blind_items.json": json.dumps(blind, indent=2,
                                       ensure_ascii=False) + "\n",
        "trap_set.json": json.dumps(trap, indent=2,
                                    ensure_ascii=False) + "\n",
        "verdicts.json": json.dumps(verdicts, indent=2) + "\n",
        "README.md": README,
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    broken = sum(1 for i in TRAP_ITEMS if i["label"] == "broken")
    return {"dir": str(out), "files": sorted(files),
            "items": len(TRAP_ITEMS), "broken": broken,
            "good": len(TRAP_ITEMS) - broken}
