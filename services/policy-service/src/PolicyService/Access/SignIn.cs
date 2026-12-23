using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using ModelContextProtocol.AspNetCore.Authentication;

namespace PolicyService.Access;

/// <summary>Where the tokens come from. Section "SignIn" of appsettings.json; in Docker and
/// Kubernetes the variables SignIn__Issuer and SignIn__KeycloakUrl replace the first two.</summary>
public sealed record SignInOptions
{
    /// <summary>The issuer written in every token: Keycloak's address in people's browsers.</summary>
    public required string Issuer { get; init; }

    /// <summary>The same realm, at the address this service can reach.</summary>
    public required string KeycloakUrl { get; init; }

    /// <summary>A token must be made for this service; a person's token is made for the claims API.</summary>
    public required string Audience { get; init; }
}

/// <summary>Who may call the MCP server: another service, signed in to Keycloak, with the
/// role policy_reader. In the realm only the agent worker has it.</summary>
public static class SignIn
{
    public const string PolicyReader = "policy_reader";

    public static void AddSignIn(this WebApplicationBuilder builder)
    {
        var options = builder.Configuration.GetRequiredSection("SignIn").Get<SignInOptions>()!;

        builder.Services
            .AddAuthentication(schemes =>
            {
                schemes.DefaultAuthenticateScheme = JwtBearerDefaults.AuthenticationScheme;
                // Adds the address of the document below to every 401, so that an MCP client
                // can find out where to sign in (RFC 9728, part of the MCP specification).
                schemes.DefaultChallengeScheme = McpAuthenticationDefaults.AuthenticationScheme;
            })
            .AddJwtBearer(jwt =>
            {
                // Keycloak's public keys are read from here at the first call, and kept.
                jwt.MetadataAddress = $"{options.KeycloakUrl}/.well-known/openid-configuration";
                jwt.RequireHttpsMetadata = false;  // inside Docker and the cluster it is plain http
                jwt.MapInboundClaims = false;      // keep the claim names as they are in the token
                jwt.TokenValidationParameters = new TokenValidationParameters
                {
                    ValidIssuer = options.Issuer,
                    ValidAudience = options.Audience,
                    ValidAlgorithms = [SecurityAlgorithms.RsaSha256],
                    ClockSkew = TimeSpan.FromSeconds(10),
                    NameClaimType = "azp",         // the client id: "claims-worker"
                    RoleClaimType = "roles",
                };
            })
            .AddMcp(mcp => mcp.ResourceMetadata = new()
            {
                AuthorizationServers = { options.Issuer },
                ScopesSupported = [],
            });

        builder.Services.AddAuthorizationBuilder()
            .AddPolicy(PolicyReader, policy => policy.RequireRole(PolicyReader));
    }
}
