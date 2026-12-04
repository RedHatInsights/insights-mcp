# Insights MCP Contributing Guide

## Run

Usually you want to just use the MCP server via a tool like VSCode, Cursor, etc.
so please refer to the [integrations](index.md#integrations) section unless you want to
develop the MCP server.

Also checkout `make help` for the available commands.

## Testing

The majority of tests are automatically run by CI/CD pipelines or
locally by running `make test`.

The toolset LLM tests use the shared `mcp_llm_eval` module. Its API, scenario
data structures, execution behavior, and consumer fixture contract are
documented in [`tests/mcp_llm_eval/README.md`](mcp-llm-eval.md).

Although there are tests to use the `main` code, to double check that
especially handing over environment variables and credentials
(in multiple ways) work, those are the use cases that should be working:

### STDIO Mode (see `make run-stdio`)
- Default configuration with credentials in environment variables
- Custom environment: `INSIGHTS_BASE_URL`, `INSIGHTS_PROXY_URL`, and `INSIGHTS_SSO_BASE_URL` set with credentials in environment variables

### Streaming HTTP Mode (see `make run-http`)
- Default configuration with service account credentials in header (`insights-client-id` / `insights-client-secret`)
- Default configuration with JWT Bearer token in `Authorization: Bearer <token>` header
- Custom environment: `INSIGHTS_BASE_URL`, `INSIGHTS_PROXY_URL`, and `INSIGHTS_SSO_BASE_URL` set with credentials in header

### SSE HTTP Mode (deprecated but some MCP clients still need this, see `make run-sse`)
- Default configuration with service account credentials in header or JWT Bearer token
- Custom environment: `INSIGHTS_BASE_URL` and `INSIGHTS_SSO_BASE_URL` set with credentials in header

### Insights API HTTP timeout

To change the API HTTP timeout, set `INSIGHTS_HTTP_TIMEOUT_SECONDS` or `LIGHTSPEED_HTTP_TIMEOUT_SECONDS` to a positive integer number of seconds. `INSIGHTS_HTTP_TIMEOUT_SECONDS` takes precedence when both are set.

### Refresh-token authentication (exception / not recommended)

Use this path only when [service account](index.md#service-account-setup) credentials,
[JWT Bearer tokens](index.md#authentication) (HTTP/SSE), or [hosted OAuth DCR](#hosted-mcp-server-with-auth-provider-http-transport)
are not viable—for example when you can access console.redhat.com with a personal account but
cannot obtain a service account with the required roles.

**Requirements:**

- Prefer STDIO with credentials via environment variables (same pattern as
  service-account STDIO setups)
- HTTP/SSE can also use the same environment variables at server start; clients then need no
  auth headers, but all connecting clients share that one Insights identity —
  strongly discouraged for any multi-user or hosted setup (prefer per-client
  headers, JWT Bearer, or OAuth DCR instead)
- `INSIGHTS_REFRESH_TOKEN` or `LIGHTSPEED_REFRESH_TOKEN` set to a valid Red Hat SSO refresh token
  (`INSIGHTS_REFRESH_TOKEN` takes precedence when both are set)
- `INSIGHTS_CLIENT_ID` defaults to `rhsm-api` when unset (optional; separate from the refresh-token
  environment variable — do not set it to your service-account client ID; it must match the client that
  originally issued the refresh token)

#### How to obtain a refresh token

Red Hat issues this token from the Customer Portal as an **offline token**.
For Insights MCP, set it as `INSIGHTS_REFRESH_TOKEN` or `LIGHTSPEED_REFRESH_TOKEN`.
The server exchanges it automatically for short-lived access tokens; you do not
need to run curl during normal MCP use.

**Steps:**

1. Sign in at [Red Hat API Tokens](https://access.redhat.com/management/api)
   (Customer Portal — not console.redhat.com → Service Accounts).
2. Click **Generate Token**.
3. Copy the token immediately — it is shown **once** and not stored by Red Hat.

**Why `rhsm-api`?** `INSIGHTS_CLIENT_ID` is not a label for the MCP server. It is the OAuth/OIDC
client identifier in Red Hat SSO (`redhat-external` realm) that must match the client that
originally issued the refresh token. Personal console.redhat.com sessions typically use the
registered `rhsm-api` client (Red Hat console / Insights APIs). Service accounts use
a different client ID (from Settings → Service Accounts) with the `client_credentials` grant,
not this refresh-token flow.

**Risks (why this is discouraged):**

- Authenticates as your personal Red Hat account, typically with broader privileges than a
  dedicated service account
- Long-lived secret in environment or static client configuration (leakage, rotation burden)
- Actions are attributed to your user, not a named automation principal (audit / impersonation)
- Harder emergency revocation than deleting or resetting a service account
- Not suitable for shared or hosted MCP deployments
- Not listed among the supported authentication methods in [README.md](index.md); may be removed
  in future

## RBAC roles and rest map

MCP tools map to REST endpoints and required v1 permission strings in
[`configs/tool_rest_map.json`](https://github.com/RedHatInsights/insights-mcp/blob/main/configs/tool_rest_map.json) (symlink to the
packaged file `src/insights_mcp/rbac/data/tool_rest_map.json`). At runtime,
`rbac__lookup_tool_requirements` and `rbac__explain_access_denied` map those
permissions to Hybrid Cloud Console **role display names** (least-privilege
set cover). The live catalog is `GET /api/rbac/v1/roles/`; if that fails, the
server falls back to [RedHatInsights/rbac-config](https://github.com/RedHatInsights/rbac-config)
(`configs/rbac_config_ref.txt`).

README and getting-started skill snippets are generated (do not edit the marker
blocks by hand):

```bash
make generate-docs
```

`scripts/generate_rbac_docs.py` fetches rbac-config and rewrites the
`<!-- BEGIN GENERATED RBAC ROLES -->` block. The weekly workflow
`.github/workflows/rbac-manifest-weekly.yaml` runs the same target and opens a
PR when role names change upstream.

On HTTP 403, call `rbac__explain_access_denied` — it returns **missing role
names only**. Never invent permission or role names.

## Architecture

### Application Structure

The `InsightsMCPServer` acts as a unified server that mounts multiple specialized MCP toolsets. Each toolset extends `InsightsMCP` and provides tools for specific Red Hat Insights services.

```mermaid
%% title: architecture-structure
graph TB
    MCP[MCP Interface<br/>stdio/HTTP/SSE]
    subgraph "InsightsMCPServer"
        MainServer[InsightsMCPServer<br/>FastMCP]
        MainServer -->|mounts| ImageBuilder[ImageBuilderMCP<br/>image-builder_*]
        MainServer -->|mounts| Vulnerability[VulnerabilityMCP<br/>vulnerability_*]
        MainServer -.->|mounts| More[other MCPs<br/>...]
    end
    subgraph "HTTP Client Layer"
        InsightsClient[InsightsClient<br/>factory]
        OAuth2Client[InsightsOAuth2Client<br/>direct OAuth]
        HeadersClient[InsightsHeadersBasedClient<br/>multiuser auth]
        BearerClient[InsightsBearerTokenClient<br/>JWT bearer token]
        SessionCache[SessionCache<br/>token caching]
        InsightsClientBase[InsightsClientBase<br/>HTTP operations]

        InsightsClient -->|creates| OAuth2Client
        InsightsClient -->|creates| HeadersClient
        HeadersClient -->|uses| SessionCache
        HeadersClient -->|creates| BearerClient
        OAuth2Client -->|extends| InsightsClientBase
        BearerClient -->|extends| InsightsClientBase
        HeadersClient -->|uses| OAuth2Client
    end
    API[Red Hat Insights<br/>REST API]

    MCP -->|connects| MainServer
    ImageBuilder -->|uses| InsightsClient
    Vulnerability -->|uses| InsightsClient
    More -.->|uses| InsightsClient
    InsightsClientBase -->|calls| API

    style MainServer fill:#e1f5ff
    style ImageBuilder fill:#fff4e1
    style Vulnerability fill:#fff4e1
    style More fill:#fff4e1
    style InsightsClient fill:#f3e5f5
    style OAuth2Client fill:#f3e5f5
    style HeadersClient fill:#f3e5f5
    style BearerClient fill:#f3e5f5
    style SessionCache fill:#ffe5f5
    style InsightsClientBase fill:#f3e5f5
    style MCP fill:#e8f5e9
    style API fill:#fff3e0
```

Here is the rendered version: [Application Structure](architecture-structure.svg)

### Deployment Flow

MCP clients (like VSCode or Cursor) communicate with the `insights-mcp` server, which in turn makes authenticated requests to Red Hat Insights REST APIs.

```mermaid
%% title: architecture-deployment
sequenceDiagram
    participant Client as MCP Client<br/>(VSCode/Cursor)
    box rgb(225, 245, 255)
    participant Server as insights-mcp<br/>Server
    end
    participant SSO as Red Hat SSO<br/>(OAuth2)
    participant API as Red Hat Insights<br/>REST API

    Client->>Server: MCP Protocol<br/>(stdio/HTTP/SSE)
    Server->>SSO: Authenticate<br/>(OAuth2)
    SSO-->>Server: Auth Token
    Server->>API: HTTP Request<br/>(with auth token)
    API-->>Server: JSON Response
    Server-->>Client: MCP Response
```

Here is the rendered version: [Deployment Flow](architecture-deployment.svg)

**Note**: To regenerate the `SVG` diagram images, run `make generate-docs`. The diagrams are also rendered directly by GitHub when viewing this file.

### Lightrail Deployment (MPP / Stage)

The server is deployed to the IT-managed MPP cluster (Stage) through
[Lightrail 2](https://platform-reliability-engineering.pages.redhat.com/lightrail/lightrail-2/intro/),
using the Python framework (FastMCP). Onboarding and deployment tracking live in
[HMS-11687](https://redhat.atlassian.net/browse/HMS-11687). This section documents the
repository-side contract only; the deployment configuration itself (GitLab CI, runtime
values, onboarding steps) lives in the GitLab mirror repository — see its README.

**Platform requirements met by this repository:**

- `main.sh` — the platform starts applications with `bash -c "$APP_ENTRYPOINT"` and the
  default entrypoint is `./main.sh`. It runs `insights-mcp http` with
  `INSIGHTS_MCP_HOST=0.0.0.0` and `INSIGHTS_MCP_HTTP_PORT=8081` (both overridable).
- Listening port — the app must listen on **8081**: Apache (`APACHE_BACKEND_PORT`) and the
  health probes target that port. Lightrail builds its own image from `uv.lock`
  (`uv sync --no-dev --frozen`), so the `Containerfile` is not used for this deployment.
- Health probes — `/health/live` and `/health/ready` are registered as FastMCP custom
  routes and answer unauthenticated `{"status": "ok"}` responses (see
  `tests/test_health_endpoints.py`). FastMCP enforces authentication on the MCP
  endpoints only, so the probes keep working when `AUTH_SERVER` is configured.
- `uv.lock` — committed at the repository root, as required by the platform build.

**Environment variables read by this server for platform deployments:**

| Variable | Purpose |
| -------- | ------- |
| `AUTH_SERVER` | Enables the OAuth provider when set; must be paired with `AUTH_ISSUER` (startup fails otherwise) |
| `AUTH_ISSUER` | JWT issuer claim used for token validation |
| `MCP_BASE_URL` | Public route of the deployment; falls back to the platform-injected `LIGHTRAIL_ROUTE` when unset |
| `INSIGHTS_MCP_DISABLE_VERSION_CHECK` | Set to `true` on the platform; the version tool would otherwise call the GitHub API from the pod |

Do **not** set `INSIGHTS_CLIENT_ID`/`INSIGHTS_CLIENT_SECRET` on the platform: HTTP
deployments authenticate per user with OAuth tokens, and shared environment credentials
trigger a production warning.

### Session Cache and Token Management

For multiuser scenarios (SSE/HTTP transports with header-based authentication), the `SessionCache` component provides per-connection OAuth token caching to improve performance and reduce authentication overhead.

**Key features:**
- Cache key: `(session_id, credentials_hash)` ensures isolation between connections and credential sets
- Default TTL: 15 minutes with automatic expiration
- Periodic cleanup: Removes expired entries every 20 minutes
- Thread-safe: Supports concurrent access from multiple requests

**Implementation:** See [`src/insights_mcp/session_cache.py`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/insights_mcp/session_cache.py)

**Used by:** `InsightsHeadersBasedClient` for SSE/HTTP transports when service account credentials are provided via request headers. JWT Bearer token authentication bypasses the cache since no token exchange is needed.

## MCP Apps

[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) is an MCP extension (`io.modelcontextprotocol/ui`) that lets MCP servers return interactive HTML interfaces (data visualizations, forms, dashboards) that render directly in the chat. Clients with MCP Apps support include Cursor, VS Code Copilot, Claude Desktop, and [others](https://modelcontextprotocol.io/extensions/client-matrix). CLI and TUI clients (e.g. Claude Code, Copilot CLI, OpenCode) do not support UI rendering.

### How It Works

1. The server registers an HTML page as a **UI resource** (`@mcp.resource`).
2. The server registers a **tool that references it** (`@mcp.tool` with `AppConfig`).
3. When a client calls the tool, the server returns a `ToolResult` with `content` and `structured_content`. To handle clients that don't support UI rendering, the server can use `ctx.client_supports_extension(UI_EXTENSION_ID)` to detect support and adapt the response accordingly.
4. The app HTML connects to the MCP Apps SDK and can interact with the server in two ways:
   - Via `ontoolresult` — receives the tool call result.
   - Via `callServerTool` — invokes MCP tools directly from the HTML (e.g. to fetch additional data or drill into details).

### Adding a New MCP App

#### 1. Create the HTML template and dashboard-specific CSS

Create `src/<toolset_mcp>/<app_name>.html` and `src/<toolset_mcp>/<app_name>.css`.

The HTML template uses placeholders that get replaced at load time with shared assets:

- `/* __DASHBOARD_BASE_CSS__ */` — shared base CSS (themes, layout, buttons, severity badges, pagination)
- `/* __DASHBOARD_EXTRA_CSS__ */` — dashboard-specific CSS from the `.css` file
- `/* __DASHBOARD_COMMON_JS__ */` — shared JS utilities (`callTool`, `showError`, `severityLabel`, `connectMcpApp`, etc.)
- `<!-- __DASHBOARD_ICON__ -->` — Red Hat icon `<img>` tag

Shared assets live in `src/insights_mcp/assets/` (`dashboard_base.css`, `dashboard_common.js`). Dashboard-specific styles go in the `.css` file alongside the template. Use CSS variables from the base CSS (e.g., `var(--text-primary)`, `var(--border-light)`) — never hardcode theme-dependent colors in templates or inline styles.

Use `connectMcpApp()` from the common JS instead of manually loading the MCP Apps SDK:

```javascript
connectMcpApp("My App", "1.0.0", (query) => fetchMyData(query));
```

#### 2. Load the HTML at module level

In `src/<toolset_mcp>/server.py`:

```python
from insights_mcp.dashboard_ui import load_dashboard_html

EMBEDDED_MY_APP_HTML = load_dashboard_html(
    "my_toolset_mcp",
    "my_app.html",
    "my_app.css",
)
```

Update `pyproject.toml` to include the new file types in `[tool.setuptools.package-data]`:

```toml
my_toolset_mcp = ["*.html", "*.css"]
```

#### 3. Define resource and mounted URIs

```python
MY_APP_RESOURCE_URI = "ui://my-app"
MY_APP_MOUNTED_URI = "ui://my_toolset_/my-app"
```

The mounted URI follows the convention `ui://<toolset_name>_/<app-name>`, matching how FastMCP mounts toolset tools.

#### 4. Register the resource

```python
from fastmcp.apps import AppConfig, ResourceCSP


@mcp.resource(
    MY_APP_RESOURCE_URI,
    app=AppConfig(csp=ResourceCSP(resource_domains=["https://unpkg.com"])),
)
def my_app_ui() -> str:
    """My App UI description."""
    return EMBEDDED_MY_APP_HTML
```

Since the HTML is embedded in the Python package, external dependencies like PatternFly CSS should be loaded from a CDN rather than bundled inline. The `ResourceCSP` whitelist must include any CDN domains used.

#### 5. Register the tool with a UI resource

```python
from fastmcp import Context
from fastmcp.apps import UI_EXTENSION_ID, AppConfig
from fastmcp.tools import ToolResult

@mcp.tool(
    annotations={"readOnlyHint": True},
    app=AppConfig(resource_uri=MY_APP_MOUNTED_URI),
)
async def load_my_app(ctx: Context, ...) -> ToolResult:
    """Render data in the interactive app."""
    ui_supported = ctx.client_supports_extension(UI_EXTENSION_ID)
    if not ui_supported:
        return ToolResult(
            content="Client does not support MCP Apps.",  # fallback instructions for non-UI clients
        )
    return ToolResult(
        content="...",  # optional message for the model (also available for the HTML via result.content)
        structured_content={...},  # data for the HTML via result.structuredContent
    )
```


#### 6. Connect the HTML to MCP Apps SDK

> **Dark mode:** The shared base CSS defines CSS variables on `:root` (light) and `[data-theme="dark"]` (dark). The `connectMcpApp()` utility from `dashboard_common.js` handles theme switching automatically. Use `background: transparent` on body to inherit the host app's background. Use CSS variables (e.g., `var(--text-secondary)`) — never hardcode theme-dependent colors.

The shared `dashboard_common.js` (injected via the `/* __DASHBOARD_COMMON_JS__ */` placeholder) provides:

- `connectMcpApp(appName, version, onToolResult)` — loads the MCP Apps SDK, handles theme, wires `ontoolresult`
- `callTool(name, args)` — wraps `callServerTool` with error handling and JSON parsing
- `showError(msg)` / `hideError()` — alert banner management
- `severityLabel(impact)` / `severityClass(impact)` — severity badge mapping
- `renderPageButtons(current, total, containerEl)` — pagination with ellipsis
- `escapeHtml(str)` — HTML escaping

```html
<script type="module">
/* __DASHBOARD_COMMON_JS__ */

    connectMcpApp("My App", "1.0.0", (query) => fetchMyData(query));

    async function fetchMyData(query) {
        const result = await callTool("my_toolset__my_tool", { param: query.param });
        // render result
    }
</script>
```

#### 7. Calling tools from the app

Apps can invoke MCP tools directly for drill-downs or fetching additional data. Only tools on the same MCP server as the resource can be called — cross-server tool calls are not supported.

```javascript
const result = await window.mcpApp.callServerTool({
    name: "toolset__tool_name",
    arguments: { param: "value" }
});
const text = result.content?.find(c => c.type === "text")?.text;
```

#### 8. Add test prompts

Add 1-2 example prompts to `src/<toolset_mcp>/test_prompts.md` that exercise the app.

### Design Resources

- [PatternFly](https://www.patternfly.org/) — CSS framework used for styling MCP Apps in this project

### Shared Dashboard Assets

Shared CSS and JS live in [`src/insights_mcp/assets/`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/insights_mcp/assets/):

- [`dashboard_base.css`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/insights_mcp/assets/dashboard_base.css) — theme variables, layout, buttons, severity badges, pagination, filters
- [`dashboard_common.js`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/insights_mcp/assets/dashboard_common.js) — `callTool`, `showError`, `severityLabel`, `connectMcpApp`, etc.

The composition helper [`src/insights_mcp/dashboard_ui.py`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/insights_mcp/dashboard_ui.py) replaces placeholders in HTML templates with these shared assets, producing self-contained HTML for MCP Apps.

### Existing Apps

Use these as reference implementations:

- **CVE Dashboard**: [`cve_dashboard.html`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/vulnerability_mcp/cve_dashboard.html) + [`cve_dashboard.css`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/vulnerability_mcp/cve_dashboard.css) + [`server.py`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/vulnerability_mcp/server.py)
- **Inventory Dashboard**: [`inventory_dashboard.html`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/inventory_mcp/inventory_dashboard.html) + [`inventory_dashboard.css`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/inventory_mcp/inventory_dashboard.css) + [`server.py`](https://github.com/RedHatInsights/insights-mcp/blob/main/src/inventory_mcp/server.py)

## Important notes
* When changing some code you might want to use `make build-prod` so the container is built with
  the upstream container tag and you don't need to change it in your MCP client (like VSCode).

* Make sure you really restart VSCode or Cursor after changing the code, as their "restart" button
  usually doesn't use the newly built container.

* ⚠️ Moreover, when you start VSCode, make sure you hit the `▶️ Start` button of the MCP server,
  **before** you start chatting! Otherwise VSCode _caches_ the tool descriptions and you will
  end up with a chat context with the old tool descriptions!

## Testing/local OpenID Connect (OIDC)

For tests you can override `INSIGHTS_BASE_URL`, `INSIGHTS_SSO_BASE_URL`.


### Usage

See [usage.md](usage.md) for the usage of the MCP server.

### Using Python directly

#### Option 1: Global CLI tool (recommended for usage)
Install as a global CLI tool (lighter, no development dependencies):

```bash
uv tool install -e .
```

Then run directly:

```bash
insights-mcp sse
```

#### Option 2: Project environment (recommended for development)
Set up the development environment (includes development dependencies for testing, linting, etc.):

```bash
uv sync --locked --all-extras --dev
```

Then run with `uv`:

```bash
uv run insights-mcp sse
```

**Note**: Use Option 2 if you need to run tests, linting, or other development tasks:
```bash
uv run pytest
uv run mypy src/
uv run pylint src/
```

Both approaches will start `insights-mcp` server at http://localhost:9000/sse

For HTTP streaming transport:

```bash
insights-mcp http
```

This will start `insights-mcp` server with HTTP streaming transport at http://localhost:8000/mcp

### Using Podman/Docker

You can also copy the command from the [Makefile]
For SSE mode:
```
make run-sse
```

For HTTP streaming mode:
```
make run-http
```

You can also copy the command from the [Makefile]
For stdio mode:
```
make run-stdio
```

### Additional info

You can set the environment variable `IMAGE_BUILDER_MCP_DISABLE_DESCRIPTION_WATERMARK` to `True` to avoid adding a hint to newly created image builder blueprints.
You can set the environment variable `INSIGHTS_MCP_DISABLE_VERSION_CHECK` or `LIGHTSPEED_MCP_DISABLE_VERSION_CHECK` to `True` to make `insights__get_mcp_version` return only the locally installed version without making GitHub requests.


## Hosted MCP Server with Auth Provider (HTTP transport)

When deploying the MCP server as a hosted service over HTTP/SSE, token validation is handled by
[`rh-fastmcp-server-commons`](https://pypi.org/project/rh-fastmcp-server-commons/) via
`build_auth_provider()`. `insights_mcp.server.configure_auth_env_defaults()` bridges
`MCP_BASE_URL` to `AUTH_RESOURCE` and sets the Insights MCP default scopes/audience before that
package is imported (it reads its environment variables once, at import time).
When `AUTH_SERVER` is unset, no auth provider is configured and the server falls back to raw
Bearer token pass-through (backward-compatible with self-hosted and stdio deployments).

### Environment Variables

| Variable | Required | Description |
|---|---|---|
| `AUTH_SERVER` | Yes | OAuth authorization server base URL (e.g. `https://sso.redhat.com/auth/realms/redhat-external`) |
| `AUTH_ISSUER` | Yes | JWT `iss` claim — must match the SSO realm issuer |
| `MCP_BASE_URL` | Yes (hosted) | Public base URL of this MCP server (used in `/.well-known/oauth-protected-resource`); no default — must be set for hosted deployments |
| `AUTH_RESOURCE` | No | MCP server resource URL; defaults to `{MCP_BASE_URL}/mcp` if unset |
| `AUTH_REQUIRED_SCOPES` | No | Comma-separated required scopes (default: `openid,api.console,api.ocm`) |
| `AUTH_AUDIENCE` | No | Comma-separated accepted JWT audiences (default: `insights-mcp,api.console`) |
| `AUTH_JWKS_URI` | No | Override JWKS endpoint (otherwise fetched from `AUTH_SERVER` discovery document) |

### How it works

1. `build_auth_provider()` fetches the OIDC discovery document from `AUTH_SERVER` to resolve the JWKS URI and issuer.
2. FastMCP validates the `Authorization: Bearer <token>` header on every HTTP request against the JWKS.
3. The validated token is retrieved via `get_access_token()` and forwarded to the Insights API.
4. If `AUTH_SERVER` is unset, the token is extracted directly from the `Authorization` header without server-side validation (existing behavior).
5. `build_scope_enforcement_middleware()` is wired into the HTTP/SSE app so the `WWW-Authenticate`
   header on 401/403 responses includes the required `scope=` (RFC 6750); `rh-fastmcp-server-commons`
   raises at startup if `AUTH_REQUIRED_SCOPES` is set without this middleware installed.

### Example configuration

```bash
export AUTH_SERVER="https://sso.redhat.com/auth/realms/redhat-external"
export AUTH_ISSUER="https://sso.redhat.com/auth/realms/redhat-external"
export AUTH_REQUIRED_SCOPES="openid,api.console,api.ocm"
# For production: set MCP_BASE_URL to the public URL of this server
# export MCP_BASE_URL="https://your-mcp-server.example.com"

uv run insights-mcp http --host 0.0.0.0 --port 8000
```

## Logging and Compliance

### Debug Mode

Debug logging (`--debug` or `INSIGHTS_MCP_DEBUG=1`) includes identifiers such as client IDs and request metadata for troubleshooting. **Do not enable debug mode in production.** Debug logs may be retained by log aggregation systems; restricting debug to development and staging supports ISO 27001 (A.5.17, A.8.11) and ISO 27018 (PII protection).

### Logging and Monitoring

- **Default (INFO)**: Auth events, errors, and request metadata. Client secrets and PII in SSO claims are masked.
- **Debug**: Additional identifiers (client IDs, scopes, org_id). PII (account_id, username, email) remains masked.
- **Retention**: Operators should configure log aggregation and retention per their policy (ISO 27001 A.8.16).

### Deployment Responsibilities

For cloud deployments, the shared responsibility model applies (ISO 27017):

- **Red Hat**: API security, availability, authentication.
- **Operator**: MCP server deployment, credential protection, network isolation, incident response (see [README Security & Incident Response](index.md#security-incident-response-emergency-revocation)).

### AI Governance Scope

The MCP server is an AI-enabling component (connects LLMs to Red Hat services). Operators using it for AI workflows should include it in their AI governance scope (e.g., ISO 42001 AIMS) and risk assessments.


## Pipelines as Code configuration
To start the PipelineRun, add a new comment in a pull-request with content `/ok-to-test`

If a test fails, add a new comment in a pull-request with content `/retest` to re-run the test.

For more detailed information about running a PipelineRun, please refer to Pipelines as Code documentation [Running the PipelineRun](https://pipelinesascode.com/docs/guides/running-pipelines/)

To customize the proposed PipelineRuns after merge, please refer to [Build Pipeline customization](https://konflux-ci.dev/docs/building/customizing-the-build/)

Please follow the block sequence indentation style introduced by the proposed PipelineRuns YAMLs, or keep using consistent indentation level through your customized PipelineRuns. When different levels are mixed, it will be changed to the proposed style.
