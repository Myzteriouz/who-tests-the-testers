import { test } from '@playwright/test';
import { LoginPage } from './pages/login-page';
import { assertCartTotal } from './helpers/assertions';

// This spec has no expect(...) of its own — every check lives in the
// page object / helper. Older scanners called tests like these
// "checks nothing". `wttt scan` follows the calls and credits them.
test('user lands on dashboard with their email after login', async ({ page }) => {
  const loginPage = new LoginPage(page);
  await loginPage.goto();
  await loginPage.login('qa@example.com', 'secret');
  await loginPage.expectLoggedIn('qa@example.com');
});

test('wrong password shows an exact error and stays on login', async ({ page }) => {
  const loginPage = new LoginPage(page);
  await loginPage.goto();
  await loginPage.login('qa@example.com', 'wrong');
  await loginPage.expectLoginError('Invalid email or password');
});

test('cart total is exact before checkout', async ({ page }) => {
  await page.goto('/cart');
  await assertCartTotal(page, '₹1,499.00');
});
