Feature: Checkout

  Scenario: Paying shows the right total
    Given I have a basket worth £35.00
    When I pay
    Then the total charged is "£42.00"
    And I see "Order confirmed"

  Scenario: Receipt matches the basket
    Given I have a basket worth £35.00
    When I pay
    Then the receipt total is exactly £42.00

  Scenario: Browsing the shop
    Given I open the shop
    When I click around the categories

  @ignore
  Scenario: Refund flow
    Given I paid yesterday
    When I ask for a refund
    Then I see "Refunded"
