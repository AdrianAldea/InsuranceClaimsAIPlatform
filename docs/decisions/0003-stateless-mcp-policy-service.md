# 3. The policy service is a stateless MCP server

Date: 2026-12-20. Status: accepted.

**Context.** The Python agents need policy data owned by a .NET system. Options: a REST API,
or the Model Context Protocol (MCP), the standard way AI agents call tools.

**Decision.** Expose four read-only MCP tools over Streamable HTTP with the official C# SDK,
following the 2026-07-28 specification, which has no sessions. Tool results use structured
content with published output schemas.

**Consequences.** Any MCP client (the worker, the MCP Inspector, an AI assistant) can use the
service. Several copies can run without shared state. REST would also have worked; MCP was
chosen to show the protocol, and the tools stay read-only either way.
