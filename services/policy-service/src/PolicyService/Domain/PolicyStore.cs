using System.Text.Json;
using System.Text.Json.Serialization;

namespace PolicyService.Domain;

/// <summary>
/// Read access to policy data. The interface lets week 5 replace the in-memory store
/// with a database without touching the MCP tools (ports and adapters).
/// </summary>
public interface IPolicyStore
{
    Policy? FindPolicy(string policyNumber);
    Customer? FindCustomer(string customerId);
    IReadOnlyList<PastClaim> ClaimsForCustomerOrCar(string customerId, string registration);
}

/// <summary>Loads the invented seed data once at start-up and keeps it in memory.</summary>
public sealed class InMemoryPolicyStore : IPolicyStore
{
    private readonly Dictionary<string, Policy> _policies;
    private readonly Dictionary<string, Customer> _customers;
    private readonly IReadOnlyList<PastClaim> _claims;

    public InMemoryPolicyStore(SeedData seed)
    {
        _policies = seed.Policies.ToDictionary(p => p.Number, StringComparer.OrdinalIgnoreCase);
        _customers = seed.Customers.ToDictionary(c => c.Id, StringComparer.OrdinalIgnoreCase);
        _claims = seed.PastClaims;
    }

    public static InMemoryPolicyStore FromFile(string path)
    {
        var options = new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            NumberHandling = JsonNumberHandling.AllowReadingFromString,
        };
        var seed = JsonSerializer.Deserialize<SeedData>(File.ReadAllText(path), options)
                   ?? throw new InvalidOperationException($"Seed file {path} is empty.");
        return new InMemoryPolicyStore(seed);
    }

    public Policy? FindPolicy(string policyNumber) =>
        _policies.GetValueOrDefault(policyNumber.Trim());

    public Customer? FindCustomer(string customerId) =>
        _customers.GetValueOrDefault(customerId);

    public IReadOnlyList<PastClaim> ClaimsForCustomerOrCar(string customerId, string registration) =>
        _claims
            .Where(c => c.CustomerId.Equals(customerId, StringComparison.OrdinalIgnoreCase)
                        || Normalise(c.Registration) == Normalise(registration))
            .OrderByDescending(c => c.IncidentDate)
            .ToList();

    /// <summary>"B 12 ABC" and "b12abc" are the same registration.</summary>
    public static string Normalise(string registration) =>
        new string(registration.Where(char.IsLetterOrDigit).ToArray()).ToUpperInvariant();
}

public sealed record SeedData(
    IReadOnlyList<Customer> Customers,
    IReadOnlyList<Policy> Policies,
    IReadOnlyList<PastClaim> PastClaims);
