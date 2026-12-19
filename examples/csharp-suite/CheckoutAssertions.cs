using NUnit.Framework;

namespace Example.Tests;

public static class CheckoutAssertions
{
    public static void ExpectTotal(string expected)
    {
        Assert.AreEqual(expected, TotalLabel.Text);
    }
}
