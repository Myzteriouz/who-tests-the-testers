import { expect, type Page } from '@playwright/test';

// A page object: the real checks live here, not in the spec.
// `wttt scan` credits these checks to any test that calls them,
// so a spec using this page object is not flagged as "checks nothing".
export class LoginPage {
  constructor(private page: Page) {}

  async goto() {
    await this.page.goto('/login');
  }

  async login(email: string, password: string) {
    await this.page.getByLabel('Email').fill(email);
    await this.page.getByLabel('Password').fill(password);
    await this.page.getByRole('button', { name: 'Sign in' }).click();
  }

  async expectLoggedIn(email: string) {
    await expect(this.page).toHaveURL(/\/dashboard/);
    await expect(this.page.getByTestId('user-email')).toHaveText(email);
  }

  async expectLoginError(message: string) {
    await expect(this.page.getByRole('alert')).toHaveText(message);
    await expect(this.page).toHaveURL(/\/login/);
  }
}
