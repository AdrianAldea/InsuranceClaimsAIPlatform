// Entry point of the .NET policy service.
//
// It is an MCP server over Streamable HTTP at /mcp. The current MCP specification
// (2026-07-28) is stateless: no session, every request carries what it needs, so
// several copies of this service can run behind a load balancer.
using PolicyService.Domain;
using PolicyService.Tools;

var builder = WebApplication.CreateBuilder(args);

var seedPath = builder.Configuration["PolicyData:SeedFile"]
               ?? Path.Combine(AppContext.BaseDirectory, "Data", "seed.json");

builder.Services.AddSingleton<IPolicyStore>(_ => InMemoryPolicyStore.FromFile(seedPath));
builder.Services.AddSingleton(TimeProvider.System);

builder.Services
    .AddMcpServer(options =>
    {
        options.ServerInfo = new() { Name = "policy-service", Version = "0.1.0" };
    })
    .WithHttpTransport()
    .WithTools<PolicyTools>();

var app = builder.Build();

app.MapGet("/health/live", () => Results.Ok(new { status = "ok" }));
app.MapMcp("/mcp");

app.Run();

// Lets the test project start the app in memory with WebApplicationFactory.
public partial class Program;
