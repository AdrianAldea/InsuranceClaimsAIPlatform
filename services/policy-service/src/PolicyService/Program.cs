// Entry point of the .NET policy service.
//
// It is an MCP server over Streamable HTTP at /mcp. The current MCP specification
// (2026-07-28) is stateless: no session, every request carries what it needs, so
// several copies of this service can run behind a load balancer.
//
// Two checks stand before the tools (folder Access): SignIn, who is calling, and
// CustomerCheck, for which customer.
using PolicyService.Access;
using PolicyService.Domain;
using PolicyService.Tools;

var builder = WebApplication.CreateBuilder(args);

var seedPath = builder.Configuration["PolicyData:SeedFile"]
               ?? Path.Combine(AppContext.BaseDirectory, "Data", "seed.json");

builder.Services.AddSingleton<IPolicyStore>(_ => InMemoryPolicyStore.FromFile(seedPath));
builder.Services.AddSingleton(TimeProvider.System);
builder.AddSignIn();

builder.Services
    .AddMcpServer(options =>
    {
        options.ServerInfo = new() { Name = "policy-service", Version = "0.1.0" };
    })
    .WithHttpTransport()
    .WithCustomerCheck()
    .WithTools<PolicyTools>();

var app = builder.Build();

app.UseAuthentication();
app.UseAuthorization();

// Open to everyone: Docker and Kubernetes ask it whether the process is alive.
app.MapGet("/health/live", () => Results.Ok(new { status = "ok" }));
app.MapMcp("/mcp").RequireAuthorization(SignIn.PolicyReader);

app.Run();
