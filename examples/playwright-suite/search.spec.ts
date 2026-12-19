import { test, expect } from '@playwright/test';

// A flaky-pattern spec: hard sleeps, a skipped test, and checks that
// would pass with almost any result.

test('search returns results', async ({ page }) => {
  await page.goto('/search');
  await page.getByPlaceholder('Search').fill('playwright');
  await page.waitForTimeout(3000);
  await expect(page.getByTestId('results')).toBeVisible();
});

test('search filters by price', async ({ page }) => {
  await page.goto('/search');
  await page.getByLabel('Max price').fill('1000');
  await page.waitForTimeout(5000);
  const count = await page.getByTestId('result-card').count();
  expect(count).toBeGreaterThan(0);
});

test.skip('search handles empty query', async ({ page }) => {
  await page.goto('/search');
  await expect(page.getByText('Type something to search')).toBeVisible();
});
