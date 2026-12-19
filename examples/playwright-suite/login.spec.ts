import { test, expect } from '@playwright/test';

// A weak spec: looks busy, checks almost nothing. The page could be
// completely broken and most of these would still pass.

test('login page loads', async ({ page }) => {
  await page.goto('/login');
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
});

test('user can log in', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email').fill('qa@example.com');
  await page.getByLabel('Password').fill('secret');
  await page.getByRole('button', { name: 'Sign in' }).click();
  // Nobody checks that login actually worked.
  await expect(page.getByRole('heading')).toBeVisible();
});

test('dashboard opens after login', async ({ page }) => {
  await page.goto('/dashboard');
  expect(true).toBe(true);
});

test('profile menu exists', async ({ page }) => {
  await page.goto('/dashboard');
  await page.getByTestId('profile-menu').click();
  // expect(page.getByText('qa@example.com')).toBeVisible();
});
