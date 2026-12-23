using System.ComponentModel;
using System.Globalization;
using ModelContextProtocol.Server;
using PolicyService.Domain;

namespace PolicyService.Tools;

// Results are records, so the MCP SDK can publish a JSON schema for each tool's output.
// Agents receive typed data instead of free text.
//
// Money leaves this service as text ("15000.00"), never as a JSON number: a JSON number
// becomes a float in Python, and money must never be a float. Python reads it as Decimal.

public sealed record PolicyOnDate(
    bool Found,
    string PolicyNumber,
    string? Product,
    string? WordingVersion,
    string Status,              // "active", "not_in_force", "cancelled" or "unknown_policy"
    DateOnly? TermStart,
    DateOnly? TermEnd,
    DateOnly? PolicyStart,      // first day of the first term: a renewal does not reset it
    string? CustomerId);

public sealed record Limits(
    bool Found,
    string PolicyNumber,
    string? CoverLimit,
    string? Excess,
    string? GlassReplacementExcess,
    string? TheftOfPartsLimit,
    string Currency);

public sealed record PastClaimView(
    string Reference,
    string PolicyNumber,
    DateOnly IncidentDate,
    string Type,
    string AmountPaid);

public sealed record ClaimHistory(
    string PolicyNumber,
    int ClaimsInLast24Months,
    IReadOnlyList<PastClaimView> Claims);

public sealed record VehicleCheck(
    string PolicyNumber,
    bool Matches,
    string Reason);

/// <summary>
/// The four read-only MCP tools of the policy service. None of them changes data:
/// agents can look things up but never write (see the plan, "Agents cannot write business data").
/// </summary>
[McpServerToolType]
public sealed class PolicyTools(IPolicyStore store, TimeProvider clock)
{
    // Clause 4.4 of both invented wordings.
    private const decimal TheftOfPartsLimit = 3000m;

    [McpServerTool(Name = "get_policy", ReadOnly = true, Idempotent = true, UseStructuredContent = true)]
    [Description("Find a policy and the term that covers a given date. Returns the product, the " +
                 "wording version to use for that date, and whether the policy was in force.")]
    public PolicyOnDate GetPolicy(
        [Description("Policy number, for example POL-2026-0042")] string policyNumber,
        [Description("The incident date, ISO format YYYY-MM-DD")] DateOnly onDate)
    {
        var policy = store.FindPolicy(policyNumber);
        if (policy is null)
        {
            return new PolicyOnDate(false, policyNumber, null, null, "unknown_policy", null, null, null, null);
        }

        var term = TermOn(policy, onDate);
        var start = policy.Terms.Min(t => t.Start);
        if (policy.CancelledOn is { } cancelled && onDate >= cancelled)
        {
            return new PolicyOnDate(true, policy.Number, policy.Product, term?.WordingVersion,
                "cancelled", term?.Start, term?.End, start, policy.CustomerId);
        }

        return term is null
            ? new PolicyOnDate(true, policy.Number, policy.Product, null, "not_in_force", null, null,
                start, policy.CustomerId)
            : new PolicyOnDate(true, policy.Number, policy.Product, term.WordingVersion, "active",
                term.Start, term.End, start, policy.CustomerId);
    }

    [McpServerTool(Name = "get_limits", ReadOnly = true, Idempotent = true, UseStructuredContent = true)]
    [Description("Cover limit and excess amounts, in euro, for the policy term that covers a given date.")]
    public Limits GetLimits(
        [Description("Policy number")] string policyNumber,
        [Description("The incident date, ISO format YYYY-MM-DD")] DateOnly onDate)
    {
        var term = store.FindPolicy(policyNumber) is { } policy ? TermOn(policy, onDate) : null;
        return term is null
            ? new Limits(false, policyNumber, null, null, null, null, "EUR")
            : new Limits(true, policyNumber, Money(term.CoverLimit), Money(term.Excess),
                Money(term.GlassReplacementExcess), Money(TheftOfPartsLimit), "EUR");
    }

    [McpServerTool(Name = "get_claim_history", ReadOnly = true, Idempotent = true, UseStructuredContent = true)]
    [Description("Earlier claims for the same customer or the same car, newest first, with the " +
                 "number of claims in the last 24 months.")]
    public ClaimHistory GetClaimHistory([Description("Policy number")] string policyNumber)
    {
        var policy = store.FindPolicy(policyNumber);
        if (policy is null)
        {
            return new ClaimHistory(policyNumber, 0, []);
        }

        var claims = store.ClaimsForCustomerOrCar(policy.CustomerId, policy.Registration);
        var since = DateOnly.FromDateTime(clock.GetUtcNow().UtcDateTime).AddMonths(-24);
        var views = claims
            .Select(c => new PastClaimView(c.Reference, c.PolicyNumber, c.IncidentDate, c.Type, Money(c.AmountPaid)))
            .ToList();
        return new ClaimHistory(policy.Number, claims.Count(c => c.IncidentDate >= since), views);
    }

    [McpServerTool(Name = "check_vehicle", ReadOnly = true, Idempotent = true, UseStructuredContent = true)]
    [Description("Check whether a registration number matches the car insured by the policy.")]
    public VehicleCheck CheckVehicle(
        [Description("Policy number")] string policyNumber,
        [Description("Registration number as written in the claim")] string registration)
    {
        var policy = store.FindPolicy(policyNumber);
        if (policy is null)
        {
            return new VehicleCheck(policyNumber, false, "unknown policy");
        }

        return RegistrationNumber.AreSame(policy.Registration, registration)
            ? new VehicleCheck(policy.Number, true, "registration matches the insured car")
            : new VehicleCheck(policy.Number, false, "registration does not match the insured car");
    }

    private static string Money(decimal amount) =>
        amount.ToString("0.00", CultureInfo.InvariantCulture);

    private static PolicyTerm? TermOn(Policy policy, DateOnly date) =>
        policy.Terms.FirstOrDefault(t => t.Start <= date && date <= t.End);
}
