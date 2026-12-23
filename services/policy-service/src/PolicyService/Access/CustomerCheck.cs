using System.Text.Json;
using ModelContextProtocol.Protocol;
using ModelContextProtocol.Server;
using PolicyService.Domain;

namespace PolicyService.Access;

/// <summary>
/// Every tool call must say for which customer it is made, and gets an answer only about
/// that customer's policies.
///
/// The token proves that the worker is calling; this limits what one claim can read. Even if
/// a claim, a bug or an instruction hidden in a customer's text named somebody else's policy,
/// nothing about it would leave this service.
///
/// The customer comes in <c>_meta</c>, not as a tool argument, so a model that fills in the
/// arguments never sees or chooses it. The check is one filter around all tools, so a new
/// tool is checked without anyone having to remember it.
/// </summary>
public static class CustomerCheck
{
    /// <summary>The same text is in policy_client.py.</summary>
    public const string MetaKey = "claims-ai.example/customer-id";

    /// <summary>The argument that all tools use for the policy.</summary>
    private const string PolicyArgument = "policyNumber";

    public static IMcpServerBuilder WithCustomerCheck(this IMcpServerBuilder builder) =>
        builder.WithRequestFilters(filters => filters.AddCallToolFilter(next => async (call, cancel) =>
        {
            var store = call.Services!.GetRequiredService<IPolicyStore>();
            if (Refusal(call.Params, store) is not { } reason)
            {
                return await next(call, cancel);
            }

            call.Services!.GetRequiredService<ILoggerFactory>()
                .CreateLogger(typeof(CustomerCheck))
                .LogWarning("{Tool} refused for {Caller}: {Reason}", call.Params.Name, call.User?.Identity?.Name, reason);
            return new CallToolResult { IsError = true, Content = [new TextContentBlock { Text = reason }] };
        }));

    /// <summary>Why the call is refused, or null when it may go on. The reason never says who
    /// does hold the policy.</summary>
    public static string? Refusal(CallToolRequestParams call, IPolicyStore store)
    {
        if (call.Meta?[MetaKey]?.GetValue<string>() is not { Length: > 0 } customerId)
        {
            return "the call does not name the claim's customer";
        }

        if (call.Arguments?.TryGetValue(PolicyArgument, out var number) is not true
            || number.ValueKind != JsonValueKind.String)
        {
            return "the call does not name a policy";
        }

        // An unknown policy goes on: "there is no such policy" is a useful, harmless answer.
        return store.FindPolicy(number.GetString()!) is { } policy && policy.CustomerId != customerId
            ? "this policy does not belong to the claim's customer"
            : null;
    }
}
