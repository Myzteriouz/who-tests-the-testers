import { expect, type Page } from '@playwright/test';

// Shared helper checks. Tests that call these get credit for the
// exact-value checks inside, even though the spec itself has no
// expect(...) of its own.
export async function assertCartTotal(page: Page, total: string) {
  await expect(page.getByTestId('cart-total')).toHaveText(total);
  await expect(page.getByTestId('checkout-button')).toBeEnabled();
}
