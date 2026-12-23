using System.Net;
using System.Net.Http.Headers;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.IdentityModel.JsonWebTokens;
using Microsoft.IdentityModel.Protocols;
using Microsoft.IdentityModel.Protocols.OpenIdConnect;
using Microsoft.IdentityModel.Tokens;
using ModelContextProtocol.Client;
using ModelContextProtocol.Protocol;
using PolicyService.Access;

namespace PolicyService.Tests;

/// <summary>
/// The checks in front of the tools, through the real HTTP pipeline. The only stand-in is
/// Keycloak: its public keys are given to the service instead of being read over the network.
/// </summary>
public sealed class AccessTests : IClassFixture<AccessTests.Service>
{
    private const string Issuer = "http://localhost:3000/auth/realms/claims";
    private static readonly RsaSecurityKey KeycloakKey = new(RSA.Create(2048)) { KeyId = "k1" };
    private static readonly RsaSecurityKey SomeoneElsesKey = new(RSA.Create(2048)) { KeyId = "k1" };

    private readonly Service _service;

    public AccessTests(Service service) => _service = service;

    public sealed class Service : WebApplicationFactory<Program>
    {
        protected override void ConfigureWebHost(IWebHostBuilder builder) =>
            builder.ConfigureTestServices(services =>
                services.PostConfigure<JwtBearerOptions>(JwtBearerDefaults.AuthenticationScheme, jwt =>
                {
                    var keycloak = new OpenIdConnectConfiguration { Issuer = Issuer };
                    keycloak.SigningKeys.Add(KeycloakKey);
                    jwt.ConfigurationManager =
                        new StaticConfigurationManager<OpenIdConnectConfiguration>(keycloak);
                }));
    }

    private static string Token(
        string audience = "policy-service", string role = SignIn.PolicyReader, string issuer = Issuer,
        int minutes = 5, SecurityKey? key = null) =>
        new JsonWebTokenHandler().CreateToken(new SecurityTokenDescriptor
        {
            Issuer = issuer,
            Audience = audience,
            IssuedAt = DateTime.UtcNow.AddHours(-1),
            NotBefore = DateTime.UtcNow.AddHours(-1),
            Expires = DateTime.UtcNow.AddMinutes(minutes),
            Subject = new ClaimsIdentity([new Claim("azp", "claims-worker"), new Claim("roles", role)]),
            SigningCredentials = new SigningCredentials(key ?? KeycloakKey, SecurityAlgorithms.RsaSha256),
        });

    private HttpClient ClientWith(string? token)
    {
        var client = _service.CreateClient();
        client.DefaultRequestHeaders.Authorization =
            token is null ? null : new AuthenticationHeaderValue("Bearer", token);
        return client;
    }

    private static Task<HttpResponseMessage> Post(HttpClient client) =>
        client.PostAsync("/mcp", new StringContent("{}", MediaTypeHeaderValue.Parse("application/json")),
            TestContext.Current.CancellationToken);

    public static TheoryData<string, string?> BadTokens => new()
    {
        { "no token", null },
        { "not a token", "dev-ana" },
        { "made for the claims API (a person's token)", Token(audience: "claims-api") },
        { "from another issuer", Token(issuer: "http://evil.example/realms/claims") },
        { "expired", Token(minutes: -5) },
        { "signed by someone else", Token(key: SomeoneElsesKey) },
    };

    [Theory]
    [MemberData(nameof(BadTokens))]
    public async Task A_call_without_a_good_token_is_refused(string why, string? token)
    {
        var response = await Post(ClientWith(token));

        Assert.True(response.StatusCode == HttpStatusCode.Unauthorized, why);
        Assert.Contains("resource_metadata", response.Headers.WwwAuthenticate.ToString());
    }

    [Fact]
    public async Task A_good_token_without_the_role_is_refused()
    {
        var response = await Post(ClientWith(Token(role: "handler")));

        Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
    }

    [Fact]
    public async Task Anyone_can_ask_whether_the_service_is_alive_and_where_to_sign_in()
    {
        var client = ClientWith(null);
        var cancel = TestContext.Current.CancellationToken;

        Assert.Contains("ok", await client.GetStringAsync("/health/live", cancel));
        Assert.Contains(Issuer, await client.GetStringAsync("/.well-known/oauth-protected-resource/mcp", cancel));
    }

    private async Task<CallToolResult> CallAs(string? customerId, string tool, Dictionary<string, object?> arguments)
    {
        var http = ClientWith(Token());
        var transport = new HttpClientTransport(
            new HttpClientTransportOptions { Endpoint = new Uri(http.BaseAddress!, "/mcp") }, http, ownsHttpClient: true);
        await using var mcp = await McpClient.CreateAsync(
            transport, cancellationToken: TestContext.Current.CancellationToken);
        var meta = customerId is null ? null : new JsonObject { [CustomerCheck.MetaKey] = customerId };
        return await mcp.CallToolAsync(
            tool, arguments, options: new() { Meta = meta }, cancellationToken: TestContext.Current.CancellationToken);
    }

    /// <summary>All tools of the server, so a new tool cannot be forgotten.</summary>
    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("CUS-002")]
    public async Task No_tool_answers_about_another_customers_policy(string? customerId)
    {
        var http = ClientWith(Token());
        await using var mcp = await McpClient.CreateAsync(
            new HttpClientTransport(
                new HttpClientTransportOptions { Endpoint = new Uri(http.BaseAddress!, "/mcp") }, http),
            cancellationToken: TestContext.Current.CancellationToken);
        var tools = await mcp.ListToolsAsync(cancellationToken: TestContext.Current.CancellationToken);
        Assert.Equal(4, tools.Count);

        foreach (var tool in tools)
        {
            var result = await CallAs(customerId, tool.Name, new()
            {
                ["policyNumber"] = "pol-2026-0042 ",  // Ana's (CUS-001), written differently
                ["onDate"] = "2026-11-14",
                ["registration"] = "B 123 ANA",
            });

            Assert.True(result.IsError, tool.Name);
            var text = Assert.IsType<TextContentBlock>(Assert.Single(result.Content)).Text;
            Assert.Contains("customer", text);
            Assert.DoesNotContain("CUS-001", text);
        }
    }

    [Fact]
    public async Task The_customers_own_policy_is_answered()
    {
        var result = await CallAs("CUS-001", "get_policy", new()
        {
            ["policyNumber"] = "POL-2026-0042",
            ["onDate"] = "2026-11-14",
        });

        Assert.NotEqual(true, result.IsError);
        Assert.Contains("COMP-2026", result.StructuredContent!.Value.GetRawText());
    }

    [Fact]
    public async Task An_unknown_policy_is_an_answer_and_not_a_refusal()
    {
        var result = await CallAs("CUS-001", "get_policy", new()
        {
            ["policyNumber"] = "POL-0000-0000",
            ["onDate"] = "2026-11-14",
        });

        Assert.NotEqual(true, result.IsError);
        Assert.Contains("unknown_policy", result.StructuredContent!.Value.GetRawText());
    }
}
