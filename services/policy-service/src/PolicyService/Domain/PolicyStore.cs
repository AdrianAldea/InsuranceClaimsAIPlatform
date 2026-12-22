using System.Text.Json;
using System.Text.Json.Serialization;

namespace PolicyService.Domain;

/// <summary>
/// Read access to policy data. The interface lets a database replace the in-memory store
/// without touching the MCP tools (ports and adapters).
/// </summary>
public interface IPolicyStore
{
    Policy? FindPolicy(string policyNumber);
    IReadOnlyList<PastClaim> ClaimsForCustomerOrCar(string customerId, string registration);
}

/// <summary>Loads the invented seed data once at start-up and keeps it in memory.</summary>
public sealed class InMemoryPolicyStore : IPolicyStore
{
    private readonly Dictionary<string, Policy> _policies;
    private readonly IReadOnlyList<PastClaim> _claims;

    public InMemoryPolicyStore(SeedData seed)
    {
        _policies = seed.Policies.ToDictionary(p => p.Number, StringComparer.OrdinalIgnoreCase);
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

    public IReadOnlyList<PastClaim> ClaimsForCustomerOrCar(string customerId, string registration) =>
        _claims
            .Where(c => c.CustomerId.Equals(customerId, StringComparison.OrdinalIgnoreCase)
                        || RegistrationNumber.AreSame(c.Registration, registration))
            .OrderByDescending(c => c.IncidentDate)
            .ToList();
}

/// <summary>The shape of Data/seed.json.</summary>
public sealed record SeedData(
    IReadOnlyList<Customer> Customers,
    IReadOnlyList<Policy> Policies,
    IReadOnlyList<PastClaim> PastClaims);
