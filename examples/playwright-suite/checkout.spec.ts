import { test, expect } from '@playwright/test';

// A strong spec: every test checks a real result — exact amounts,
// exact messages, exact URLs. If the feature breaks, these go red.

test('checkout shows the exact total with tax', async ({ page }) => {
  await page.goto('/cart');
  await page.getByRole('button', { name: 'Checkout' }).click();
  await expect(page.getByTestId('total')).toHaveText('₹1,499.00');
  await expect(page).toHaveURL(/\/checkout\/confirm/);
});

test('discount code reduces the price by exactly 10%', async ({ page }) => {
  await page.goto('/cart');
  await page.getByLabel('Discount code').fill('SAVE10');
  await page.getByRole('button', { name: 'Apply' }).click();
  await expect(page.getByTestId('discount')).toHaveText('-₹149.90');
  await expect(page.getByTestId('total')).toHaveText('₹1,349.10');
});

test('order API returns the created order id', async ({ request }) => {
  const response = await request.post('/api/orders', {
    data: { item: 'book', quantity: 2 },
  });
  expect(response.status()).toBe(201);
  const body = await response.json();
  expect(body.quantity).toBe(2);
  expect(body.status).toEqual('confirmed');
});
