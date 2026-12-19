// Cypress custom command. Tests that call cy.loginAs(...) get credit
// for the real check inside — the exact welcome text, not just
// "something is visible".
Cypress.Commands.add('loginAs', (email: string) => {
  cy.visit('/login');
  cy.get('[data-cy=email]').type(email);
  cy.get('[data-cy=password]').type('secret');
  cy.get('[data-cy=sign-in]').click();
  cy.get('[data-cy=welcome]').should('have.text', `Welcome, ${email}`);
});
