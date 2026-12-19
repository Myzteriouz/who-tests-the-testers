import { assertOrderTotal } from '@/support/assertions';

describe('payment', () => {
  it('charges the exact total and confirms the order', () => {
    cy.intercept('POST', '/api/pay').as('pay');
    cy.loginAs('qa@example.com');
    cy.visit('/checkout');
    cy.get('[data-cy=pay-now]').click();
    cy.wait('@pay').its('response.statusCode').should('eq', 200);
    assertOrderTotal();
  });

  it('shows the pay button', () => {
    // Weak on purpose: the button can be visible while payment is
    // completely broken. Plus a hard sleep instead of waiting for
    // the thing the test actually needs.
    cy.visit('/checkout');
    cy.wait(2000);
    cy.get('[data-cy=pay-now]').should('be.visible');
  });

  it('looks right', () => {
    // Snapshot only: if the page breaks and someone updates the
    // snapshot, this test will guard the bug forever.
    cy.visit('/checkout');
    cy.matchImageSnapshot();
  });
});
