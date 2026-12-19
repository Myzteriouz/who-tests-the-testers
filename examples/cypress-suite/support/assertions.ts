// Shared check, imported through the @/ alias (see tsconfig.json).
export function assertOrderTotal() {
  cy.get('[data-cy=order-total]').should('have.text', '₹1,499.00');
  cy.contains('Order confirmed').should('be.visible');
}
