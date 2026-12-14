# Official Microsoft AL MCP Server

Research date: 12 December 2026. Primary source is Microsoft Learn, fetched in full or as search excerpts on that date. A live `tools/list` schema was not captured (the server was not started). Marketplace changelog, NuGet gallery license metadata, and `github.com/microsoft` source for tool definitions were not retrieved: web search and non-Learn fetches were unavailable in this session. Claims that depend on those sources are in Gaps. Do not treat the tool names below as a captured JSON schema; they are the names printed in the Learn tool table.

This note is only about Microsoft’s AL developer MCP server (`altool launchmcpserver`). It is not the user’s `user-businesscentral` MCP bridge. That live session was not inspected or called.

## What can the official AL MCP server actually do?

### Takeaway

Microsoft documents a standalone AL MCP Server, launched as `altool launchmcpserver` / `al launchmcpserver`, that exposes eleven named tools for local AL build, compile, publish, symbols, diagnostics, object IDs, project loading, and cloud sign-in. Go-to-definition and test execution are not in that tool table; they are separate ALTool surfaces (LSP, and the `runtests` CLI).

### Cited Findings

- The product name on Learn is “AL MCP Server.” It “exposes AL development tools—building, compiling, publishing, symbol search, diagnostics, and more—to any MCP-compatible AI agent. It runs as a separate process and doesn't require Visual Studio Code.” Applies to AL Language extension 17.0 and later. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- The same article’s “Available tools” table lists exactly these tools. Tools marked MCP only are not in the Visual Studio Code Language Model Tools API:
  - `al_build` — build the project and generate the `.app`
  - `al_compile` — validate without generating an `.app` (MCP only; the compile article says so explicitly)
  - `al_publish` — publish to a Business Central cloud or on-premises environment
  - `al_downloadsymbols` — download dependent symbol packages from a BC environment or global sources
  - `al_symbolsearch` — search objects and members in the project and dependencies, or on a connected environment
  - `al_getdiagnostics` — compilation diagnostics with filtering
  - `al_getnextobjectid` — next free AL object IDs
  - `al_getpackagedependencies` — declared `app.json` dependencies (MCP only)
  - `al_addproject` — add an AL project after startup (MCP only)
  - `al_auth_login` — Microsoft Entra ID sign-in for cloud operations (MCP only)
  - `al_auth_logout` — clear cached tokens (MCP only)
  — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Agents discover tools with MCP `tools/list` and invoke them with JSON-RPC `tools/call`. The compile example sends `al_compile` with `onlyErrors: true`. The symbol-search example nests `query` and `filters` under `parameters`; the article says `al_symbolsearch` also accepts those fields at the top level, and that other tools take parameters at the top level. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- `al_compile` parameters documented on its own page: `onlyErrors` (boolean, default `true`), `maxDiagnosticsPerCompilation` (integer, default `100`), `enableCodeAnalysis` (boolean), `codeAnalyzers` (string array: `${CodeCop}`, `${AppSourceCop}`, `${PerTenantExtensionCop}`, `${UICop}`). Return object properties: `Succeeded`, `Diagnostics` (items have `Severity`, `Code`, `Location`, `Description`), `Message`. — [Compile AL project](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-compile)
- `al_publish` modes: full publish (default), incremental RAD publish (Visual Studio Code only), full dependency tree, and skip build. Cloud publish uses MSAL browser sign-in; call `al_auth_login` first in AL MCP. On-premises Windows authentication needs no explicit sign-in. `noCache: true` forces a new sign-in. — [Publish AL extension](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-publish)
- The server keeps one compilation session for the process lifetime, shared across tool calls. Multiple projects are targeted with a `projectPath` parameter. With no project loaded, project tools error until `al_addproject`. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Documented workflows, not extra tools: CI validation (`al_downloadsymbols`, `al_compile`, `al_getdiagnostics`); sandbox deploy (`al_auth_login`, `al_downloadsymbols`, `al_build`, `al_publish`); AppSourceCop gate (`al_compile` with `enableCodeAnalysis=true` and `codeAnalyzers=["${AppSourceCop}"]`, then `al_getdiagnostics` filtered by `areas=["AppSourceCop"]`). — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Three surfaces share some names but are not the same process. Visual Studio Code Language Model Tools add `al_debug`, `al_setbreakpoint`, and `al_snapshotdebugging`, which the debug article says are Visual Studio Code only because they talk to the VS Code debugger. AL LSP (`altool launchlspserver`) is a separate stdio JSON-RPC language server for hover, go-to-definition, completions, find-references, rename, and related features. — [AI agent tools overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-agent-tools-overview); [AL Language Model tools](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-language-model-tools-vscode); [Debugging tools](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-debug); [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- Test execution is a CLI command, not an entry in the AL MCP tool table: “The `runtests` command runs AL test codeunits from the command line without the MCP server.” Applies to Business Central 2026 release wave 2 and later. It accepts a codeunit id or `--testgroups`, writes JSON to stdout, and can target cloud (`--environmentname` or `--environmenttype` `Sandbox` or `Production`, Microsoft Entra ID) or on-premises/container hosts. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- The ALMCP `--noauth` section says the flag “only disables the server's authentication handling for publish, test, and symbol operations.” That sentence mentions test operations on the MCP server, but the Available tools table does not name a test tool. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool); [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)

### Inferences

- Symbol discovery in the MCP server is search (`al_symbolsearch`), not go-to-definition. Go-to-definition is documented on the LSP server.
- A Python or other MCP client that only speaks the documented AL MCP tool list cannot run AL test codeunits through that server. The supported test entry point in these pages is `al runtests`, plus a separate snapshot-debugging proxy described under the next question.

### Gaps

- No `tools/list` JSON schema was retrieved from a running server or from GitHub. Parameter tables were fetched in full only for `al_compile`. Other tools have dedicated Learn pages that were not fetched in full (`al_build`, `al_symbolsearch`, `al_getdiagnostics`, `al_downloadsymbols`, `al_getnextobjectid`, `al_getpackagedependencies`).
- Whether an undocumented MCP test tool exists is unresolved. `runtests` is explicitly “without the MCP server,” while `--noauth` mentions “test” operations. Do not invent a tool name such as `al_runtests`.

## Is it actively maintained, and is it preview or generally available?

### Takeaway

Learn presents the AL MCP Server as a current feature of AL Language extension 17.0 and later, without a preview banner and without the words “generally available.” The only concrete extension build string in the fetched ALTool article is `17.0.1750311`, used as a path example, not as a “latest release” statement. Newer ALTool behavior is documented against Business Central 2026 release wave 2. Marketplace release date was not retrieved.

### Cited Findings

- “Applies to: AL Language extension 17.0 and later” appears on the AL MCP server page and on the agent-tools overview. Neither page, in the fetched text, says preview or generally available. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server); [AI agent tools overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-agent-tools-overview)
- The ALTool “Get started” example path is `C:\Users\<user>\.vscode\extensions\ms-dynamics-smb.al-17.0.1750311\bin\win32\altool.exe`. The publisher/item id in that path is `ms-dynamics-smb.al`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- “Starting with Business Central 2026 release wave 2, ALTool command names are case-insensitive.” `runtests` and headless `--noauth` also say “APPLIES TO: Business Central 2026 release wave 2 and later.” Workspace commands say “APPLIES TO: Business Central 2026 release wave 1 and later.” — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- The NuGet package id linked from Learn is `Microsoft.Dynamics.BusinessCentral.Development.Tools`, installed with `dotnet tool install --global Microsoft.Dynamics.BusinessCentral.Development.Tools`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool); [AL Development Tools package](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool-package)
- By contrast, `launchprofilingmcpproxy` is explicitly “available in preview with a prerelease of runtime 18 and Business Central Server version 29,” and its section also says it applies to Business Central 2026 release wave 2 and later. That preview label is for the profiling proxy, not for `launchmcpserver`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)

### Inferences

- Documentation is current enough, as of 12 December 2026, to describe 2026 wave 2 CLI and MCP-adjacent features. That is evidence of ongoing docs maintenance. It is not a marketplace “last updated” date.
- Calling the AL MCP Server “GA” would add a status word the AL MCP article does not use. Calling it “preview” would also add a label that article does not use.

### Gaps

- Marketplace changelog for `ms-dynamics-smb.al`, the publish date of build `17.0.1750311`, and whether a newer extension build exists on 12 December 2026 were not retrieved.
- NuGet package version and publish date on nuget.org were not retrieved. The gallery URL is only cited by Learn: [Microsoft.Dynamics.BusinessCentral.Development.Tools](https://www.nuget.org/packages/Microsoft.Dynamics.BusinessCentral.Development.Tools).
- No public GitHub repository for the AL MCP tool definitions was opened. A sample under `microsoft/BCTech` exists for a different product (Admin Center MCP proxy), noted below.

## Which Business Central and AL versions does it support?

### Takeaway

The AL MCP Server article binds the feature to AL Language extension 17.0 and later, not to a Business Central application version. Adjacent ALTool features are explicitly tied to Business Central 2026 release wave 1 (workspace commands) or wave 2 (`runtests`, `--noauth`, profiling proxy, snapshot proxy).

### Cited Findings

- AL MCP Server, agent tools, compile, publish, auth, and VS Code language-model tools: AL Language extension 17.0 and later. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Workspace commands: Business Central 2026 release wave 1 and later. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- `runtests`, headless `--noauth` for the MCP server, performance profiling MCP proxy, and snapshot debugging MCP proxy: Business Central 2026 release wave 2 and later. Profiling is additionally a preview on a prerelease of runtime 18 and Business Central Server version 29. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- `al_publish` says it deploys to “a cloud (SaaS) sandbox or production environment, or an on-premises server.” — [Publish AL extension](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-publish)
- Troubleshooting MCP Server for AL, a different product: “APPLIES TO: Business Central 2026 release wave 1 and later.” — [Troubleshooting MCP Server for AL](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-debug-mcp-server)
- Business Central data MCP, a different product: “APPLIES TO: Business Central online.” — [Configure the Business Central MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/configure-mcp-server)

### Inferences

- An extension 17.0 compiler can still target an older `application` / `runtime` in `app.json`; these pages do not state a minimum `runtime` value for `launchmcpserver` itself.

### Gaps

- No fetched page maps extension 17.0 to a Business Central major version (for example “BC 27” or “2025 release wave 2”). That mapping is unverified.
- Minimum supported on-premises server build for `al_publish` / `al_downloadsymbols` through the MCP server was not stated on the pages fetched in full.

## What does it depend on?

### Takeaway

Learn’s AL MCP requirements are the .NET 8 runtime, the `altool` binary, and a local AL project before project tools will succeed. Cloud publish and symbol download need network access and, for SaaS, interactive Entra sign-in. Node.js and Docker are not listed. VS Code is not required to run the server, but one requirements list still says the extension must be installed because it supplies `altool`.

### Cited Findings

- System requirements on the AL MCP page: (1) .NET 8 runtime, (2) AL Language extension installed, because it provides `altool`, (3) network access to a Business Central environment for tools that connect to a server, such as `al_publish` and `al_downloadsymbols`. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- The tools package page says ALTool is “a cross-platform tool” and “No need for full Visual Studio Code installation” when using the NuGet package in CI/CD. Install command: `dotnet tool install --global Microsoft.Dynamics.BusinessCentral.Development.Tools`, which provides the `al` alias. — [AL Development Tools package](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool-package); [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- Projects are folders that contain `app.json`. Starting with no path loads no project. `al_compile`, `al_build`, `al_symbolsearch`, and “so on” return an error until `al_addproject`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool); [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Cloud authentication is browser-based MSAL. `al_auth_login` opens a browser; tokens are cached on disk and reused by `al_publish` and `al_downloadsymbols`. On-premises Windows authentication needs no explicit sign-in. — [Authentication tools](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-auth); [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- `--noauth` (Business Central 2026 release wave 2 and later) bypasses MCP-managed credential lookup and interactive prompts for headless CI. It does not supply connection details. The article points at `launch.json` or `BC_SERVER_*` variables. Those variables are specified for `runtests` and `publishapp`: `BC_SERVER_URL`, `BC_SERVER_INSTANCE`, `BC_SERVER_PORT`, `BC_SERVER_USERNAME`, `BC_SERVER_PASSWORD`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- Default log path `~/.al-mcp/almcp.log` is documented “on Windows, Linux, and macOS.” The VS Code binary example is under `bin\win32\altool.exe`, “depending on your operating system.” — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- Launch options on the ALTool page, besides project paths: `--port` (HTTP, default 5000), `--packagecachepath`, `--assemblyprobingpaths`, `--ruleset`, `--outfolder`, `--codeanalyzers`, `--logfile`, `--loglevel`, `--nolog`, `--noauth`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- LSP, not MCP, warns that a package cache of `.app` symbol packages must be reachable for full language intelligence. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- “To deploy code built using ALTool, you must sign up for a Dynamics 365 Business Central Sandbox tenant.” — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)

### Inferences

- Installing via `dotnet tool install` needs a .NET SDK on the machine that installs the tool. The MCP page only names the .NET 8 runtime, which is what the process needs once the binary exists. Both statements can be true for different steps.
- Node.js is not a documented dependency of `launchmcpserver`. A general Windows “Test MCP servers” article mentions Node.js for MCP Inspector; that article is not AL-specific and is not a requirement of this server. — [Test MCP servers on Windows](https://learn.microsoft.com/en-us/windows/ai/mcp/servers/test-mcp-server) is about testing MCP servers in general.
- Docker is not a documented dependency. Container use shows up only as a headless connection target for `runtests` and `publishapp`.

### Gaps

- The MCP requirements page says the VS Code extension must be installed. The tools-package page says ALTool can run without Visual Studio Code. Which of those is sufficient for `launchmcpserver` on a build agent was not tested (read-only constraint).
- Linux and macOS binary names inside the NuGet tool package were not listed; only the log-path sentence and the “cross-platform” sentence support non-Windows hosts.

## Can it be called programmatically outside Visual Studio Code?

### Takeaway

Yes, according to Learn. The documented launch is a CLI process with stdio JSON-RPC (recommended) or HTTP. Two official pages disagree on the transport flag.

### Cited Findings

- STDIO, “recommended for most agents”: `altool launchmcpserver "C:\<ProjectFolder>" --transport stdio`. The process reads JSON-RPC from stdin, writes responses to stdout, logs to stderr, and exits on stdin EOF or a termination signal. Multiple project paths are separate arguments. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- HTTP: `altool launchmcpserver "C:\<ProjectFolder>" --transport http --port 5010`. The article says to use HTTP “for agents that connect over a network or for scenarios where launching a subprocess isn't practical.” — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Example MCP client config is a subprocess, not an in-process VS Code API: `"command": "altool"`, `"args": ["launchmcpserver", "C:\\<ProjectFolder>", "--transport", "stdio"]`. The overview also names “a custom agent built on the MCP SDK, or a CI pipeline agent.” — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server); [AI agent tools overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-agent-tools-overview)
- The ALTool ALMCP section does not list `--transport`. It documents `al launchmcpserver [<projects>...] [options]` with `--port` default 5000, and says “Once the server is launched, it listens on the specified port for MCP calls.” Examples: `al LaunchMcpServer --port 5000` and the same with `--logfile` and `--noauth`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- There is no separate npm package name in these pages. The commands are `altool` / `al`, from the VS Code extension or the NuGet .NET tool. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server); [AL Development Tools package](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool-package)

### Inferences

- Programmatic use is a normal subprocess MCP server, not a VS Code extension host API. CI is an explicitly documented scenario.
- The transport contradiction is unresolved. The dedicated MCP article is the one that defines stdio as recommended and shows `--transport`. The ALTool command reference, as fetched, describes a port listener and omits `--transport`. A client writer should confirm flags with `al launchmcpserver --help` on the installed build. That command was not run.

### Gaps

- HTTP path, whether the transport is the MCP Streamable HTTP spec, and authentication on the HTTP listener were not specified beyond “listens for HTTP requests on the specified port.”
- No statement was found that a public REST API exists independent of MCP.

## Can Python integrate it, and over what protocol?

### Takeaway

Learn describes the wire protocol as MCP JSON-RPC (`tools/list`, `tools/call`) over stdio or HTTP. It does not include a Python sample. A Python MCP client can spawn `altool` as a subprocess; that integration pattern is implied by the protocol, not demonstrated in the fetched docs.

### Cited Findings

- “Tool calls follow the MCP JSON-RPC protocol.” Examples use `"jsonrpc": "2.0"`, `"method": "tools/call"`, and `params.name` / `params.arguments`. Discovery is `tools/list`. Stdio keeps protocol bytes on stdout and diagnostics on stderr. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Supported agents in the overview include “any MCP-compatible AI agent” and “a custom agent built on the MCP SDK.” — [AI agent tools overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-agent-tools-overview)
- The Business Central data MCP (different product) cites the MCP specification dated 2025-11-25 and says other clients such as Claude, ChatGPT, and MCP Inspector can connect if they comply. That citation is for the data server’s host list, not a conformance statement for `altool`. — [Model Context Protocol (MCP) in Business Central overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/mcp-overview)

### Inferences

- Python integration is the standard MCP stdio pattern: subprocess with stdin/stdout JSON-RPC, using a library such as the Python MCP client, or a small JSON-RPC loop. No fetched Microsoft page names the Python package `mcp` or shows `asyncio` subprocess code for AL.
- Interactive `al_auth_login` is a poor fit for an unattended Python job unless the process can open a browser or the wave 2 `--noauth` plus external credentials path is used.

### Gaps

- No official Python sample, MCP protocol revision pinned by the AL server, or statement of stdio framing (Content-Length headers versus newline-delimited JSON) was found. The examples are bare JSON-RPC bodies.

## What license and redistribution restrictions apply?

### Takeaway

No license text, SPDX identifier, or redistribution grant for `altool`, the AL Language extension, or the Development Tools NuGet package was found in the pages fetched. Redistribution terms are unverified.

### Cited Findings

- Learn tells readers to install the VS Code extension or `Microsoft.Dynamics.BusinessCentral.Development.Tools` from NuGet, and to use a Business Central sandbox to deploy code built with ALTool. It does not quote license terms. — [AL Development Tools package](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool-package); [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- The Admin Center MCP sample on GitHub is a different product and is “provided as-is, for reference purposes only, and is not supported or intended for production use.” — [The Business Central Admin Center API MCP server (preview)](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/administration/administration-center-api-mcp)

### Inferences

- None on the license. Guessing “proprietary” or “MIT” would be an invention.

### Gaps

- VS Code Marketplace license field for `ms-dynamics-smb.al`, the NuGet `license` element, and any EULA shipped inside the VSIX or dotnet tool were not read.
- Whether `altool.exe` may be copied into another application’s installer, a container image, or this repository is unverified.

## What are the integration costs and limitations?

### Takeaway

Using the official server means taking a dependency on Microsoft’s `altool` binary, a local AL workspace, and usually symbols plus a BC connection for anything beyond offline compile. It does not replace a test runner. Debug and RAD publish stay in Visual Studio Code. Docs already disagree about transport flags, and one tool documents a parameter-shape compatibility shim.

### Cited Findings

- Project tools need a loaded AL project (`app.json`). The server can start empty. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Incremental RAD publish is “Available in Visual Studio Code only.” — [Publish AL extension](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-publish)
- `al_debug`, `al_setbreakpoint`, and `al_snapshotdebugging` are “available only in Visual Studio Code (not in the AL MCP Server).” — [Debugging tools](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-debug)
- `al_compile` is MCP-only; in VS Code the documented equivalent is `al_build` with `scope="current"`. — [Compile AL project](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-compile)
- Cloud operations need interactive Entra sign-in unless `--noauth` (wave 2) is combined with connection settings supplied elsewhere. — [Authentication tools](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-auth); [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- `al_symbolsearch` accepts two payload shapes “for compatibility with existing clients.” — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- `runtests` can target SaaS sandbox or production, on-premises, and containers, and it is not the MCP server. The AL MCP tool table does not include a test tool, so “the AL MCP server cannot run SaaS tests” is not how to phrase the limitation. The accurate documented split is: SaaS test execution is described on `al runtests` (wave 2), not in the MCP tool table. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool); [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Windows-only is contradicted for ALTool logging and for the tools package (“cross-platform”; logs on Windows, Linux, and macOS). The only concrete binary path shown is `bin\win32\altool.exe`. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool); [AL Development Tools package](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool-package)
- After `al_downloadsymbols`, “the workspace is automatically reloaded.” Diagnostics in MCP “come directly from the compiler output,” not from the VS Code Problems panel. — [Download AL symbol packages](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-download-symbols); [Get AL diagnostics](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-tool-get-diagnostics)

### Inferences

- Integration cost for this repo, if it ever called the official server, would be: install .NET 8 and `altool`, point it at an AL project with a symbol cache, and speak MCP stdio. That overlaps the compile/publish slice only. It does not provide this repo’s scenario catalog, approval gate, or BC API/Playwright execution.
- “Tool list instability” is not a sentence in the docs. The evidence of churn is narrower: a compatibility wrapper on `al_symbolsearch`, and two Learn pages that do not describe the same CLI flags. Treat the eleven names as the documented contract until a schema is captured from a specific `altool` build.
- `al_publish` can target production. That is a safety constraint for any agent allowed to call it, not a technical limitation.

### Gaps

- Resource use (memory of the compilation session), concurrency (one session per process), and whether HTTP mode is safe to expose beyond localhost were not documented in the fetched pages.
- SaaS test restrictions (permission sets, test isolation, docker versus online test runner) for `al runtests` were not fully extracted. The command exists and accepts cloud environment options; operational limits inside a SaaS tenant were not quoted.

## How does this overlap bc-ai-testing, and which other official MCP products must stay separate?

### Takeaway

`bc-ai-testing` already implements its own Python MCP stdio server for test planning and approved execution. It does not wrap `altool launchmcpserver`. Tool names do not overlap. Microsoft also ships separate Business Central data, Admin Center, troubleshooting, profiling, and snapshot MCP products that must not be folded into the AL MCP tool list.

### Cited Findings

- Local architecture: `bc-ai-testing` is a Python framework. An MCP server exposes discover / plan / approve / execute / report tools to AI clients over MCP stdio. New tools are registered in `mcp_server/tools/registry.py`. The diagram’s adapters are BC API, AL Test, and Playwright. Read from `docs/architecture.md` in this workspace on 12 December 2026. This is a workspace file, not a Microsoft URL.
- Local server entrypoint `src/bc_ai_testing/mcp_server/server.py` constructs a Python MCP server named `bc-ai-testing` (FastMCP or MCPServer) and runs `transport="stdio"`. It does not launch `altool`.
- Local tools registered in `src/bc_ai_testing/mcp_server/tools/registry.py`, matching the README table: `list_test_scenarios`, `get_test_scenario`, `discover_tests_from_request`, `create_test_plan`, `submit_test_plan_for_approval`, `list_pending_approvals`, `decide_approval`, `get_test_plan`, `execute_test_plan`, `get_test_run`, `list_test_runs`, `reload_scenarios`. `decide_approval` is implemented as a refusal for MCP agents. README: `d:\AL development\bc-ai-testing\README.md`.
- None of those names appear in the official AL MCP tool table, and none of the `al_*` tools appear in this repo’s registry. — [AL MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/al-agent-tools/al-mcp-server)
- Business Central MCP server (data and API, online only) is a different product. Endpoint: `https://mcp.businesscentral.dynamics.com`. Hosts include VS Code with GitHub Copilot, Copilot Studio, and other clients that comply with the MCP spec of 2025-11-25. Auth is OAuth 2.0 authorization code with PKCE against Entra. Headers include `TenantId`, `EnvironmentName`, `Company`, `ConfigurationName`. Default configuration is dynamic read-only API discovery. Server features: API Tools; Dynamic Tool Mode; Data Query Tools (Preview). A note says Microsoft plans to charge for Business Central MCP tools, with pricing not yet specified. — [Model Context Protocol (MCP) in Business Central overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/mcp-overview)
- Documented data-query tool names (preview): `bc_data_find_tables`, `bc_data_get_table_schema`, `bc_data_get_table_relations`, `bc_data_query`. Dynamic API mode uses `bc_actions_search`, `bc_actions_describe`, and `bc_actions_invoke`. The overview also mentions `list_companies` and `list_environments` when headers are omitted. These names resemble a data bridge. They are not AL compiler tools, and this research did not inspect the user’s `user-businesscentral` session to see whether that bridge proxies this endpoint. — [Configure the Business Central MCP server](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/configure-mcp-server); [Create agents in Copilot Studio](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/create-agent-in-copilot-studio); [MCP overview](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/mcp-overview)
- Business Central Admin Center API MCP server is a production-ready preview at `https://mcp.businesscentral.dynamics.com/admin/v1`, under supplemental terms. A sample proxy lives at `https://github.com/microsoft/BCTech/tree/master/samples/BcAdminMcpProxy` and is unsupported. Some destructive admin endpoints are excluded during public preview (delete environment, rename, security group, Power Platform link/unlink). — [Admin Center API MCP server (preview)](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/administration/administration-center-api-mcp)
- Troubleshooting MCP Server for AL is an in-editor debugger aid for Business Central 2026 release wave 1 and later. Prerequisites in the fetched excerpt: an active VS Code debugging session paused at a breakpoint or error, the AL Language extension, and GitHub Copilot Chat. It is not `launchmcpserver`. Tool identifiers were not in the excerpt. — [Troubleshooting MCP Server for AL](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-debug-mcp-server)
- Performance profiling MCP proxy (`al launchprofilingmcpproxy`) is a stdio MCP server with no AL project loaded. Learn describes capabilities in prose, not schema ids: “Schedule profiling,” “Stop schedule and get profiles,” “Get profile for activity,” “Analyze profiles in folder.” Preview, runtime 18 / server 29, and also “APPLIES TO” 2026 wave 2. VS Code name: “Business Central Profiling MCP Server.” Cloud auth can use `BC_ACCESS_TOKEN` or `altool auth login`, and does not open a browser from the proxy. — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)
- Snapshot debugging MCP proxy (`al launchsnapshotmcpproxy`), Business Central 2026 release wave 2 and later, is another stdio MCP server with no AL project loaded. Prose tools: “Initialize snapshot debugging,” “Run tests,” “Get snapshot status,” “Stop snapshot debugging.” “Run tests” runs selected AL test codeunits in an isolated session attached to the snapshot. Schema names were not given. VS Code name in a related tip: “Business Central Snapshot MCP Server.” — [Develop AL extensions with ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool)

### Inferences

- This repository is an MCP provider, not a client of Microsoft’s AL MCP server. Overlap is conceptual (both speak MCP and both care about AL tests) and not an implementation dependency.
- The closest official way to run AL tests from automation, in these docs, is `al runtests` (CLI, wave 2) or the snapshot proxy’s “Run tests” action (also wave 2, and tied to snapshot capture). Neither is the eleven-tool AL MCP server.
- The user’s `user-businesscentral` tool names, as listed in the task (actions search, data find tables, and similar), line up with the official Business Central data MCP’s documented names. That alignment is not proof the local bridge is Microsoft’s server. The session was not inspected.

### Gaps

- Unverified: whether `bc-ai-testing`’s AL Test Adapter shells out to `al runtests` or `alc`. Architecture names the adapter; its implementation was not read.
- Unverified: tool identifier strings for the troubleshooting, profiling, and snapshot servers. Only prose labels were fetched.
- Unverified: full tool list of the Business Central data MCP under a non-default configuration. Tools are dynamic and admin-configured; the names above are the ones printed for dynamic mode and data-query preview.
- GitHub source for AL MCP `list_tools` was not found in this pass. Do not cite a microsoft org repo for the AL server until one is opened.
