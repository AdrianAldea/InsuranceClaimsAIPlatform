namespace PolicyService.Domain;

/// <summary>A customer. Invented data only.</summary>
public sealed record Customer(string Id, string Name);

/// <summary>
/// One yearly term of a policy. The wording version is fixed when the term starts,
/// so a claim is always judged by the wording the customer bought, even if a newer
/// wording was published during the term.
/// </summary>
public sealed record PolicyTerm(
    DateOnly Start,
    DateOnly End,               // inclusive: the last day of cover
    string WordingVersion,      // for example "COMP-2026", matches data/policies/*.md
    decimal CoverLimit,
    decimal Excess,
    decimal GlassReplacementExcess);

/// <summary>A car policy with its yearly terms.</summary>
public sealed record Policy(
    string Number,
    string CustomerId,
    string Product,
    string Registration,
    string Vin,
    IReadOnlyList<PolicyTerm> Terms,
    DateOnly? CancelledOn = null);

/// <summary>An earlier claim on the same customer or car, for the fraud step.</summary>
public sealed record PastClaim(
    string Reference,
    string PolicyNumber,
    string CustomerId,
    string Registration,
    DateOnly IncidentDate,
    string Type,
    decimal AmountPaid);
