def test_cart_total():
    assert cart_total([100, 50]) == 157.5  # exact oracle

def test_cart_positive():
    assert cart_total([100]) > 0  # weak oracle — flagged by wttt
