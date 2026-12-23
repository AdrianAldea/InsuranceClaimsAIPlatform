using Microsoft.Extensions.Time.Testing;
using PolicyService.Domain;
using PolicyService.Tools;

namespace PolicyService.Tests;

/// <summary>Tests the four MCP tools directly, using the real seed file.</summary>
public sealed class PolicyToolsTests
{
    private static readonly string SeedFile = Path.Combine(AppContext.BaseDirectory, "Data", "seed.json");

    // A fixed "today" so the 24-month window gives the same answer on every run.
    private readonly PolicyTools _tools = new(
        InMemoryPolicyStore.FromFile(SeedFile),
        new FakeTimeProvider(new DateTimeOffset(2026, 12, 20, 12, 0, 0, TimeSpan.Zero)));

    [Fact]
    public void Ana_incident_in_November_2026_uses_the_2026_wording()
    {
        var result = _tools.GetPolicy("POL-2026-0042", new DateOnly(2026, 11, 14));

        Assert.Equal("active", result.Status);
        Assert.Equal("COMP-2026", result.WordingVersion);
        Assert.Equal(new DateOnly(2026, 3, 1), result.TermStart);
    }

    [Fact]
    public void A_renewal_does_not_reset_the_policy_start()
    {
        // The fraud score looks at new policies. Ana renewed on 1 March 2026.
        var result = _tools.GetPolicy("POL-2026-0042", new DateOnly(2026, 3, 5));

        Assert.Equal(new DateOnly(2026, 3, 1), result.TermStart);
        Assert.Equal(new DateOnly(2025, 3, 1), result.PolicyStart);
    }

    [Fact]
    public void Term_bought_in_2025_keeps_the_2025_wording_after_new_year()
    {
        // Mihai's term runs June 2025 to May 2026. A February 2026 incident must use
        // the wording he bought, not the 2026 wording published in January.
        var result = _tools.GetPolicy("POL-2025-0117", new DateOnly(2026, 2, 10));

        Assert.Equal("COMP-2025", result.WordingVersion);
    }

    [Theory]
    [InlineData("2026-02-28", "COMP-2025")]  // last day of the first term
    [InlineData("2026-03-01", "COMP-2026")]  // first day of the second term
    public void Changeover_day_matches_exactly_one_term(string date, string expected)
    {
        var result = _tools.GetPolicy("POL-2026-0042", DateOnly.Parse(date));

        Assert.Equal(expected, result.WordingVersion);
    }

    [Fact]
    public void Incident_outside_every_term_is_not_in_force()
    {
        var result = _tools.GetPolicy("POL-2026-0042", new DateOnly(2024, 1, 1));

        Assert.Equal("not_in_force", result.Status);
        Assert.Null(result.WordingVersion);
    }

    [Fact]
    public void Incident_after_cancellation_is_reported_as_cancelled()
    {
        var result = _tools.GetPolicy("POL-2025-0009", new DateOnly(2026, 7, 15));

        Assert.Equal("cancelled", result.Status);
    }

    [Fact]
    public void Unknown_policy_is_reported_not_thrown()
    {
        var result = _tools.GetPolicy("POL-0000-0000", new DateOnly(2026, 1, 1));

        Assert.False(result.Found);
        Assert.Equal("unknown_policy", result.Status);
    }

    [Fact]
    public void Limits_come_from_the_term_on_the_incident_date()
    {
        var result = _tools.GetLimits("POL-2026-0042", new DateOnly(2026, 11, 14));

        Assert.Equal("15000.00", result.CoverLimit);
        Assert.Equal("200.00", result.Excess);
        Assert.Equal("3000.00", result.TheftOfPartsLimit);
        Assert.Equal("EUR", result.Currency);
    }

    [Fact]
    public void Claim_history_counts_the_last_24_months()
    {
        var result = _tools.GetClaimHistory("POL-2026-0203");

        Assert.Equal(3, result.Claims.Count);
        Assert.Equal(3, result.ClaimsInLast24Months);
        Assert.Equal("CLM-0901", result.Claims[0].Reference);  // newest first
    }

    [Fact]
    public void Old_claims_are_listed_but_not_counted()
    {
        var result = _tools.GetClaimHistory("POL-2026-0042");

        Assert.Single(result.Claims);
        Assert.Equal(0, result.ClaimsInLast24Months);
    }

    [Theory]
    [InlineData("B 123 ANA", true)]
    [InlineData("b123ana", true)]
    [InlineData("B 124 ANA", false)]
    public void Vehicle_check_ignores_spaces_and_case(string registration, bool matches)
    {
        Assert.Equal(matches, _tools.CheckVehicle("POL-2026-0042", registration).Matches);
    }
}
