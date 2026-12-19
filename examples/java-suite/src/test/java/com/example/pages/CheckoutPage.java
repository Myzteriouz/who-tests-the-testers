package com.example.pages;

import static org.junit.jupiter.api.Assertions.assertEquals;

public class CheckoutPage {
    public void expectTotal(String expected) {
        assertEquals(expected, totalLabel.getText());
    }
}
