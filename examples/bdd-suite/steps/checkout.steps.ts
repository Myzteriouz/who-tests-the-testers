import { Given, When, Then } from '@cucumber/cucumber';
import { expect } from '@playwright/test';

Given('I have a basket worth £35.00', async function () {
  await this.page.goto('/basket');
});

When('I pay', async function () {
  await this.page.getByRole('button', { name: 'Pay now' }).click();
});

Then('the total charged is {string}', async function (total: string) {
  await expect(this.page.getByTestId('total')).toHaveText(total);
});

Then('the receipt total is exactly £42.00', async function () {
  await expect(this.page.getByTestId('receipt-total')).toHaveText('£42.00');
});

Then('I see {string}', async function (text: string) {
  await expect(this.page.getByText(text)).toBeVisible();
});
