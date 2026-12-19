package com.example;

import com.example.pages.CheckoutPage;
import org.junit.jupiter.api.Disabled;
import org.junit.jupiter.api.Test;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.equalTo;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CheckoutTest {

    @Test
    void totalIncludesTax() {
        CheckoutPage page = new CheckoutPage();
        page.open();
        page.expectTotal("£42.00");
        assertEquals("Order confirmed", banner.getText());
    }

    @Test
    void payButtonIsThere() throws Exception {
        Thread.sleep(3000);
        assertTrue(payButton.isDisplayed());
    }

    @Test
    void apiReturnsTheOrderTotal() {
        given().when().get("/orders/7").then()
            .statusCode(200)
            .body("total", equalTo("42.00"));
    }

    @Disabled("flaky since March")
    @Test
    void refundFlow() {
        assertEquals("Refunded", banner.getText());
    }
}
