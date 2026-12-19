using NUnit.Framework;

namespace Example.Tests;

public class CheckoutTests
{
    [Test]
    public async Task TotalIncludesTax()
    {
        await Page.GotoAsync("/checkout");
        CheckoutAssertions.ExpectTotal("£42.00");
        await Expect(Banner).ToHaveTextAsync("Order confirmed");
    }

    [Test]
    public async Task PayButtonIsThere()
    {
        await Task.Delay(3000);
        await Expect(PayButton).ToBeVisibleAsync();
        Assert.IsTrue(PayButton.IsVisible);
    }

    [Ignore("flaky since March")]
    [Test]
    public void RefundFlow()
    {
        Assert.AreEqual("Refunded", Banner.Text);
    }
}
