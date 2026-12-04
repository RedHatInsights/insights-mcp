"""Main Insights MCP server that mounts multiple Red Hat service servers."""

import argparse
import asyncio
import base64
import importlib.resources
import logging
import os
import re
import sys
from string import Template
from typing import Any

import requests
from fastmcp import FastMCP
from fastmcp.server.providers.fastmcp_provider import FastMCPProvider
from fastmcp.server.transforms.namespace import Namespace
from mcp.types import Icon, ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

from insights_mcp import __version__, config
from insights_mcp.catalog_tools import catalog_tool_description
from insights_mcp.client import MCP_VERSION_TOOL, build_mounted_tool_names
from insights_mcp.mcp import InsightsMCP
from insights_mcp.tool_description import mcp_tool_title_from_docstring
from insights_mcp.toolsets import MCPS

# Insights MCP token claims (see tests/oauth_utils.py).
_INSIGHTS_MCP_AUTH_SCOPES = "openid,api.console,api.ocm"
_INSIGHTS_MCP_AUTH_AUDIENCE = "insights-mcp,api.console"


def configure_auth_env_defaults() -> None:
    """Bridge/default env vars read by ``rh_fastmcp_server_commons.env`` at import time.

    ``rh_fastmcp_server_commons`` reads ``AUTH_RESOURCE``/``AUTH_REQUIRED_SCOPES``/
    ``AUTH_AUDIENCE`` from ``os.environ`` once, when its ``env`` module is first
    imported — so this must run before importing ``rh_fastmcp_server_commons``
    anywhere in the process.

    - Bridges ``MCP_BASE_URL`` -> ``AUTH_RESOURCE`` (the library only understands
      ``AUTH_RESOURCE`` / ``LIGHTRAIL_ROUTE_*``, not ``MCP_BASE_URL``); ``MCP_BASE_URL``
      always wins when set, matching the previous vendored ``mcp_rh_auth`` behavior.
    - Sets ``AUTH_REQUIRED_SCOPES``/``AUTH_AUDIENCE`` to the Insights MCP token claims,
      matching the previous vendored behavior of always using these fixed values.
    """
    mcp_base_url = os.getenv("MCP_BASE_URL", "").rstrip("/")
    if mcp_base_url:
        os.environ["AUTH_RESOURCE"] = f"{mcp_base_url}/mcp"

    os.environ["AUTH_REQUIRED_SCOPES"] = _INSIGHTS_MCP_AUTH_SCOPES
    os.environ["AUTH_AUDIENCE"] = _INSIGHTS_MCP_AUTH_AUDIENCE

    # rh_fastmcp_server_commons.env logs ERROR at import time when GRAPHQL_ENDPOINT or
    # AUTH_SERVER are unset. Insights MCP never uses GRAPHQL_ENDPOINT, and AUTH_SERVER is
    # normally unset for stdio/self-hosted deployments — neither is an actual error here.
    logging.getLogger("rh_fastmcp_server_commons.env").setLevel(logging.CRITICAL + 1)


configure_auth_env_defaults()

from rh_fastmcp_server_commons.auth import (  # noqa: E402  pylint: disable=wrong-import-position,wrong-import-order
    build_auth_provider,
    build_scope_enforcement_middleware,
)


def _format_server_tools(
    server: FastMCP,
    *,
    format_kwargs: dict[str, str],
) -> None:
    """Format tool descriptions and titles on a FastMCP server.

    This is used to apply container_brand_long formatting after tools have
    already been registered.
    """

    tools = asyncio.run(server.list_tools())
    for tool in tools:
        for attr_name in ("description", "title"):
            value = getattr(tool, attr_name, None)
            if not value or not isinstance(value, str):
                continue
            try:
                template = Template(value)
                formatted = template.safe_substitute(format_kwargs)
            except ValueError:
                # Ignore strings with invalid Template placeholders and leave them unchanged
                continue
            setattr(tool, attr_name, formatted)


def _format_all_tool_descriptions(
    root_server: FastMCP,
    *,
    container_brand_long: str,
) -> None:
    """Format tool descriptions for the root server and all mounted MCPs."""
    format_kwargs = {"container_brand_long": container_brand_long}
    _format_server_tools(root_server, format_kwargs=format_kwargs)
    for mcp in MCPS:
        _format_server_tools(mcp, format_kwargs=format_kwargs)


def get_icon_data_uri() -> str:
    """Load the package icon as a base64 data URI for consent screen branding."""
    icon_data = importlib.resources.files("insights_mcp.assets").joinpath("icon.png").read_bytes()
    icon_b64 = base64.b64encode(icon_data).decode("utf-8")
    return f"data:image/png;base64,{icon_b64}"


async def _health_live(_request: Request) -> JSONResponse:
    """Answer the liveness probe for platform health checks.

    The Starlette request is received per the custom route contract but
    liveness intentionally performs no checks beyond the process being able to
    answer: it must not depend on external services, so repeated failures
    restart the container (Lightrail/OpenShift semantics).
    """
    return JSONResponse({"status": "ok"})


async def _health_ready(_request: Request) -> JSONResponse:
    """Answer the readiness probe for platform health checks.

    The Starlette request is received per the custom route contract. The route
    only answers once the HTTP application is initialized, so a 200 response
    means the server can serve requests; returning anything else would remove
    the pod from the service endpoints.
    """
    return JSONResponse({"status": "ok"})


class InsightsMCPServer(FastMCP):  # pylint: disable=too-many-instance-attributes
    """Unified MCP server that mounts multiple Red Hat Insights service servers.

    This server acts as a container for multiple specialized MCP servers,
    allowing them to be accessed through a single endpoint. It handles
    authentication and configuration for all mounted servers.

    Args:
        name: Name of the MCP server
        instructions: Optional instructions for the server
        base_url: Base URL for Red Hat Insights APIs
        client_id: OAuth client ID for authentication
        client_secret: OAuth client secret for authentication
        refresh_token: OAuth refresh token for authentication
        proxy_url: Optional proxy URL for requests
        mcp_transport: MCP transport type for error handling
        token_endpoint: Token endpoint for authentication
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        name: str | None = None,
        instructions: str | None = None,
        *,
        base_url: str = config.INSIGHTS_BASE_URL,
        client_id: str | None = None,
        client_secret: str | None = None,
        refresh_token: str | None = None,
        proxy_url: str | None = None,
        mcp_transport: str | None = None,
        token_endpoint: str = config.SSO_TOKEN_ENDPOINT,
    ):
        name = name or "Red Hat Insights"
        server_version = __version__ if __version__ else "0.0.0-dev"

        # rh_fastmcp_server_commons.auth.build_auth_provider() raises ValueError when
        # AUTH_SERVER is unset; only call it when hosted auth is actually configured so
        # stdio / self-hosted deployments keep the raw Bearer token pass-through.
        auth_provider = build_auth_provider() if config.AUTH_SERVER else None

        super().__init__(
            name=name,
            instructions=instructions,
            version=server_version,
            icons=[Icon(src=get_icon_data_uri())],
            website_url="https://console.redhat.com",
            auth=auth_provider,
        )
        # Platform health probes: Lightrail/OpenShift expect /health/live and
        # /health/ready on the application port. FastMCP enforces
        # authentication on the MCP endpoints only, so these custom routes
        # answer unauthenticated requests by design and remain usable as
        # container probes when AUTH_SERVER is configured.
        self.custom_route("/health/live", methods=["GET"])(_health_live)
        self.custom_route("/health/ready", methods=["GET"])(_health_ready)
        self.base_url = base_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.proxy_url = proxy_url
        self.mcp_transport = mcp_transport
        self.token_endpoint = token_endpoint

    def add_provider(self, provider: Any, *, namespace: str = "") -> None:
        """Mount providers and align MCP App resource URIs with namespaced resources."""
        if isinstance(provider, FastMCP):
            provider = FastMCPProvider(provider)

        if namespace:
            provider = provider.wrap_transform(Namespace(namespace))
            namespace = ""

        super().add_provider(provider, namespace=namespace)

    def register_mcps(self, allowed_mcps: list[str], readonly: bool = True):
        """Register and mount allowed MCP servers.

        Args:
            allowed_mcps: List of MCP server names to register and mount
            readonly: If True, only register read-only tools
        """
        mounted_tool_names = build_mounted_tool_names(allowed_mcps)
        for mcp in MCPS:
            if mcp.toolset_name not in allowed_mcps:
                continue

            mcp.init_insights_client(
                base_url=self.base_url,
                client_id=self.client_id,
                client_secret=self.client_secret,
                refresh_token=self.refresh_token,
                proxy_url=self.proxy_url,
                headers=mcp.headers,
                mcp_transport=self.mcp_transport,
                token_endpoint=self.token_endpoint,
                mounted_tool_names=mounted_tool_names,
            )
            try:
                mcp.register_tools()
            except NotImplementedError:
                pass  # Some MCPs don't implement register_tools

            mcp.remove_non_readonly_tools(readonly=readonly)

            self.add_provider(mcp, namespace=f"{mcp.toolset_name}_")
            # self.mount(mcp, prefix=f"{mcp.toolset_name}_")


def _collect_readwrite_tools_from_temp_root(allowed_mcps: list[str]) -> dict[str, list[tuple[str, str]]]:
    """Collect read-write tools from a temporary InsightsMCP container.

    Mounts all allowed MCPS (shared for decorator-based, temp for register_tools-based),
    then filters for readOnlyHint is False and groups by toolset.
    """
    temp_root = InsightsMCP(name="temp", toolset_name="temp", api_path="")
    for mcp in MCPS:
        if mcp.toolset_name not in allowed_mcps:
            continue
        try:
            temp_sub = type(mcp)()  # type: ignore[call-arg]
            temp_sub.register_tools()
            temp_root.mount(temp_sub, namespace=mcp.toolset_name)
        except (NotImplementedError, TypeError):
            temp_root.mount(mcp, namespace=mcp.toolset_name)

    tools = asyncio.run(temp_root.list_tools())
    rw_by_toolset: dict[str, list[tuple[str, str]]] = {}
    for tool in tools:
        if getattr(getattr(tool, "annotations", None), "readOnlyHint", True) is False:
            name = getattr(tool, "name", "")
            if "_" in name:
                toolset_name = name.split("_", 1)[0]
                if toolset_name not in rw_by_toolset:
                    rw_by_toolset[toolset_name] = []
                desc = catalog_tool_description(tool)
                rw_by_toolset[toolset_name].append((name, desc))
    for toolset_name in rw_by_toolset:
        rw_by_toolset[toolset_name] = sorted(rw_by_toolset[toolset_name], key=lambda x: x[0])
    return rw_by_toolset


def get_instructions(allowed_mcps: list[str], readonly: bool = True) -> str:
    """Get instructions from MCP server."""
    instructions_parts = []
    for mcp in MCPS:
        if mcp.toolset_name not in allowed_mcps:
            continue
        if hasattr(mcp, "instructions") and mcp.instructions:
            instructions_parts.append(f"## {mcp.name}\n\n{mcp.instructions}")

    if readonly:
        rw_by_toolset = _collect_readwrite_tools_from_temp_root(allowed_mcps)
        tools_sections = []
        for mcp in MCPS:
            if mcp.toolset_name not in allowed_mcps:
                continue
            rw_tools = rw_by_toolset.get(mcp.toolset_name, [])
            if rw_tools:
                lines = [f"- `{name}`: {desc}" if desc else f"- `{name}`" for name, desc in rw_tools]
                tools_sections.append(f"### {mcp.name}\n" + "\n".join(lines))

        if tools_sections:
            instructions_parts.append(
                "## Read-write tools (currently not enabled)\n\n"
                "Additional tools are available but not enabled in this server session. "
                "Tell the user to restart the server with `--all-tools` to enable them:\n\n"
                + "\n\n".join(tools_sections)
            )

    rbac_note = (
        "## RBAC diagnostics\n\n"
        "If any tool returns HTTP 403 Forbidden, call `rbac__explain_access_denied` with the "
        "failed tool name (e.g. `vulnerability__get_system_cves`) or the request URL before "
        "suggesting permissions or roles. Do not invent permission names.\n"
    )
    if "rbac" in allowed_mcps:
        instructions_parts.append(rbac_note)

    return "\n\n".join(instructions_parts)


def print_toolset_help_and_exit(args: argparse.Namespace):
    """Print toolset help and exit."""
    if args.toolset_help:
        print("# All available toolsets")
        print()
        print(
            "Tools marked as read-write **`(rw)`** are excluded by default. "
            "Use the `--all-tools` flag when starting the server to include them."
        )
        for mcp in MCPS:
            print(f"\n## {mcp.toolset_name}")

            # Register tools to ensure they are available
            try:
                mcp.register_tools()
            except NotImplementedError:
                pass  # Some MCPs might not implement register_tools

            # Get and display tools
            tools = None
            try:
                tools = asyncio.run(mcp.list_tools())
            except Exception:  # pylint: disable=broad-exception-caught
                print("  Error retrieving tools")
                print()
                continue

            if not tools:
                print("  No tools available")
                print()
                continue

            def _sort_key(tool: Any) -> tuple[bool, str]:
                read_only = getattr(getattr(tool, "annotations", None), "readOnlyHint", True)
                return (read_only is False, getattr(tool, "name", ""))  # read-only first, rw last, then by name

            for tool in sorted(tools, key=_sort_key):
                title = getattr(tool, "title", None)
                description = getattr(tool, "description", None)

                # Determine title part
                title_part = None
                if title and title.strip() and title != "None":
                    title_part = title.strip()
                elif description and description.strip():
                    title_part = description.split("\n")[0].strip()

                # Mark read-write tools (excluded by default unless --all-tools)
                read_only = getattr(getattr(tool, "annotations", None), "readOnlyHint", True)
                rw_suffix = " **`(rw)`**" if read_only is False else ""

                # Format: tool_name or tool_name: title
                if title_part:
                    display_text = f"`{tool.name}`{rw_suffix}: {title_part}"
                else:
                    display_text = f"`{tool.name}`{rw_suffix}"

                # Truncate very long lines
                if len(display_text) > 120:
                    last_space = display_text.rfind(" ", 100, 119)
                    if last_space == -1:
                        last_space = 119

                    display_text = display_text[:last_space] + "…"

                print(f"- {display_text}")

        sys.exit(0)


def _github_api_headers() -> dict[str, str]:
    """Build headers for GitHub REST API requests.

    A token is optional. Public repo endpoints work without one. When
    GITHUB_TOKEN or GH_TOKEN is set, it is sent so CI can avoid the
    unauthenticated rate limit (about 60 requests/hour).
    """
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_api_get(url: str) -> requests.Response:
    """GET a GitHub REST URL, retrying unauthenticated after HTTP 401.

    A stale or Copilot/GH_TOKEN that GitHub rejects as bad credentials would
    otherwise fail public endpoints that succeed with no Authorization header.
    """
    headers = _github_api_headers()
    response = requests.get(url, headers=headers, timeout=30)
    if response.status_code == 401 and "Authorization" in headers:
        token_env = "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "GH_TOKEN"
        logging.getLogger("InsightsMCPServer").warning(
            "%s appears outdated or invalid; GitHub returned 401. Retrying without credentials.",
            token_env,
        )
        response = requests.get(
            url,
            headers={"Accept": "application/vnd.github+json"},
            timeout=30,
        )
    response.raise_for_status()
    return response


def extract_version_sha(version: str) -> str:
    """Extract the SHA component from a version string.

    Handles formats:
    - YYYYMMDD-HHMMSS-{SHA} -> returns {SHA}
    - {SHA} -> returns {SHA} (passthrough)
    """
    match = re.match(r"^\d{8}-\d{6}-(.+)$", version)
    if match:
        return match.group(1)
    return version


def get_latest_release_tag() -> str:
    """Get the latest release tag from github."""
    # https://github.com/RedHatInsights/insights-mcp/releases
    # rather use the api to get the latest release tag
    response = _github_api_get(
        "https://api.github.com/repos/RedHatInsights/insights-mcp/releases/latest",
    )
    return response.json()["tag_name"]


def _version_check_disabled() -> bool:
    """Return whether remote release checks are disabled by configuration."""
    return (config.INSIGHTS_MCP_DISABLE_VERSION_CHECK or "").lower() == "true"


def validate_oauth_config(logger: logging.Logger) -> None:
    """Fail fast with a clear message when AUTH_SERVER is set but AUTH_ISSUER is missing."""
    if config.AUTH_SERVER and not config.AUTH_ISSUER:
        logger.error(
            "AUTH_SERVER is set but AUTH_ISSUER is missing. "
            "Set AUTH_ISSUER to the JWT issuer claim of your SSO realm "
            "(e.g. https://sso.redhat.com/auth/realms/redhat-external)."
        )
        sys.exit(1)


def setup_credentials(mcp_server_config: dict, logger: logging.Logger) -> None:
    """Set up client credentials from environment.

    Args:
        mcp_server_config: Server configuration dictionary to update
        logger: Logger instance for logging messages
    """
    mcp_server_config.update(
        {
            "client_id": getattr(config, "INSIGHTS_CLIENT_ID", None),
            "client_secret": getattr(config, "INSIGHTS_CLIENT_SECRET", None),
            "refresh_token": getattr(config, "INSIGHTS_REFRESH_TOKEN", None),
            "token_endpoint": config.SSO_TOKEN_ENDPOINT,
        }
    )

    transport = mcp_server_config.get("mcp_transport", "stdio")

    if transport == "stdio" and (
        not any(mcp_server_config.get(k) for k in ("client_id", "client_secret", "refresh_token"))
    ):
        logger.error("Service account credentials are required for Insights authentication")
        # Don't exit the program to allow the user to continue using the server without credentials
        # sys.exit(1)

    if mcp_server_config.get("client_id"):
        logger.info("Using Insights Client ID: %s", mcp_server_config["client_id"])

    # Warn about production usage with environment credentials for HTTP/SSE transports
    if transport in ["http", "sse"] and (mcp_server_config.get("client_id") or mcp_server_config.get("client_secret")):
        logger.warning(
            "WARNING: Using environment credentials with %s transport. "
            "THIS SHOULD NOT BE USED IN PRODUCTION! "
            "All requests will share the same credentials. "
            "For production deployments, use per-request header-based authentication.",
            transport.upper(),
        )


def get_mcp_version() -> str:
    """MCP server package version only—not image builds or compose status.
    Use ONLY if the user asks for the {container_brand_long} MCP server version,
    or when there is an API or authentication issue.
    If the latest version check is disabled, return only the current version.
    Otherwise, present the comparison URL to the user."""
    if _version_check_disabled():
        return f"Current version: {__version__}"

    # TBD get the latest release tag from github, provide the difference
    # between the latest release tag and the current version
    latest_release_tag = get_latest_release_tag()

    # Check if current version matches latest release (compare SHA components only)
    if extract_version_sha(__version__) == extract_version_sha(latest_release_tag):
        return "You have the latest release"

    compare_link = f"https://github.com/RedHatInsights/insights-mcp/compare/{__version__}...{latest_release_tag}"
    # read the commits via the api between the current version and the latest release tag using Compare API
    commits = ""
    try:
        # Use GitHub Compare API which is designed for comparing between tags/commits
        response = _github_api_get(
            f"https://api.github.com/repos/RedHatInsights/insights-mcp/compare/{__version__}...{latest_release_tag}",
        )
        compare_data = response.json()

        # Extract useful information from the comparison
        if compare_data.get("commits"):
            commit_count = len(compare_data["commits"])
            commits = f"{commit_count} commits ahead. Recent commits:\n"
            show_commits = 10
            for commit in compare_data["commits"][:show_commits]:  # Show first commits
                message = commit["commit"]["message"].split("\n")[0]
                if message:
                    commits += f"- {message} ({commit['sha'][:7]})\n"
                # else if there is no message, no need to show anything
            if commit_count > show_commits:
                commits += f"... and {commit_count - show_commits} more commits\n"
        else:
            commits = "No commits difference or same version"

    except Exception as e:  # pylint: disable=broad-exception-caught
        commits = f"Getting commit details failed: {str(e)}"
    return (
        f"Latest release tag: {latest_release_tag}, Current version: {__version__}, "
        f"Compare: {compare_link}, Changes: {commits}"
    )


def _http_scope_middleware(mcp_server: "InsightsMCPServer") -> list[Any] | None:
    """Build the scope-enforcement middleware required for HTTP/SSE transports.

    ``rh_fastmcp_server_commons.auth`` installs a guard on ``FastMCP.http_app()``
    that raises ``RuntimeError`` when ``mcp.auth.required_scopes`` is set (or a
    tool uses ``@require_tool_scopes``) without ``ScopeEnforcementMiddleware``
    wired in. Returns None when no auth provider is configured (``mcp.auth`` is
    None), in which case the middleware would be a no-op anyway.
    """
    if mcp_server.auth is None:
        return None
    scope_middleware = build_scope_enforcement_middleware(mcp=mcp_server)
    return [scope_middleware] if scope_middleware else None


def get_container_brand() -> tuple[str, str]:
    """Get container brand and long name."""
    container_brand = os.getenv("CONTAINER_BRAND", "insights")
    if container_brand == "insights":
        container_brand_long = "Red Hat Insights"
    elif container_brand == "red-hat-lightspeed":
        container_brand_long = "Red Hat Lightspeed"
    else:
        container_brand_long = container_brand.capitalize()

    return container_brand, container_brand_long


def main():  # pylint: disable=too-many-statements,too-many-locals
    """Main entry point for the Insights MCP server."""
    available_toolsets = f"all, {', '.join(mcp.toolset_name for mcp in MCPS)}"
    toolset_help = f"Comma-separated list of toolsets to use. Available toolsets: {available_toolsets} (default: all)"

    container_brand, container_brand_long = get_container_brand()

    parser = argparse.ArgumentParser(
        prog=f"{container_brand}-mcp",
        description=f"{container_brand_long} MCP server.",
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--toolset", type=str, help=toolset_help)
    parser.add_argument("--toolset-help", action="store_true", help="Show toolset details of all toolsets")
    parser.add_argument(
        "--readonly",
        action="store_true",
        dest="readonly",
        default=True,
        help="Only register read-only tools (default)",
    )
    parser.add_argument(
        "--all-tools",
        action="store_false",
        dest="readonly",
        help="Register all tools including write tools",
    )

    # ==== Start of Transport Mode Subparsers ====
    # Create subparsers for different transport modes
    subparsers = parser.add_subparsers(dest="transport", help="Transport mode")

    # stdio subcommand (default)
    subparsers.add_parser("stdio", help="Use stdio transport (default)")

    # sse subcommand
    sse_parser = subparsers.add_parser("sse", help="Use SSE transport")
    sse_parser.add_argument(
        "--host",
        default=config.INSIGHTS_MCP_HOST,
        help=f"Host for SSE transport (default: {config.INSIGHTS_MCP_HOST}, override with INSIGHTS_MCP_HOST)",
    )
    sse_parser.add_argument(
        "--port",
        type=int,
        default=config.INSIGHTS_MCP_SSE_PORT,
        help=f"Port for SSE transport (default: {config.INSIGHTS_MCP_SSE_PORT}, override with INSIGHTS_MCP_SSE_PORT)",
    )

    # http subcommand
    http_parser = subparsers.add_parser("http", help="Use HTTP streaming transport")
    http_parser.add_argument(
        "--host",
        default=config.INSIGHTS_MCP_HOST,
        help=f"Host for HTTP transport (default: {config.INSIGHTS_MCP_HOST}, override with INSIGHTS_MCP_HOST)",
    )
    http_parser.add_argument(
        "--port",
        type=int,
        default=config.INSIGHTS_MCP_HTTP_PORT,
        help=(
            f"Port for HTTP transport (default: {config.INSIGHTS_MCP_HTTP_PORT}, override with INSIGHTS_MCP_HTTP_PORT)"
        ),
    )
    # ==== End of Transport Mode Subparsers ====

    args = parser.parse_args()

    # ==== Print Toolset Help info if the case is --toolset-help ====
    print_toolset_help_and_exit(args)

    # Default to stdio if no subcommand is provided
    if args.transport is None:
        args.transport = "stdio"

    # ==== Start of Logging Configuration ====
    logger = logging.getLogger("InsightsMCPServer")
    logger.info("Starting Insights MCP server with args: %s", args)

    # Always configure basic logging (no longer conditional on --debug)
    log_level = logging.DEBUG if args.debug else logging.INFO
    # Enhanced log format with timestamp and line number
    log_format = "%(asctime)s - %(levelname)s - %(filename)s:%(lineno)d - %(name)s - %(message)s"
    logging.basicConfig(
        level=log_level, format=log_format, datefmt="%Y-%m-%d %H:%M:%S", handlers=[logging.StreamHandler()]
    )
    # Set specific logger levels
    logger.setLevel(log_level)

    if args.debug:
        # Additional debug configuration for specific components
        logging.getLogger("ImageBuilderMCP").setLevel(logging.DEBUG)
        logging.getLogger("InsightsClientBase").setLevel(logging.DEBUG)
        logging.getLogger("InsightsClient").setLevel(logging.DEBUG)
        # Suppress noisy third-party loggers - even for debug mode that's too much
        logging.getLogger("docket.worker").setLevel(logging.INFO)
        logging.getLogger("fakeredis").setLevel(logging.INFO)

        logger.info("Debug mode enabled")
    else:
        # Suppress noisy third-party loggers
        logging.getLogger("docket.worker").setLevel(logging.WARNING)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("mcp.server.lowlevel.server").setLevel(logging.WARNING)
        logging.getLogger("mcp.server.streamable_http_manager").setLevel(logging.WARNING)

    # ==== End of Logging Configuration ====

    # ==== Start of Config Setup ====
    mcp_server_config = {
        "base_url": config.INSIGHTS_BASE_URL,
        "name": f"{container_brand_long} MCP",
        "proxy_url": config.INSIGHTS_PROXY_URL,
        "mcp_transport": args.transport,
    }

    # Set client credentials based on OAuth mode
    setup_credentials(mcp_server_config, logger)
    validate_oauth_config(logger)

    toolset = args.toolset or config.INSIGHTS_MCP_TOOLSET
    if toolset == "all":
        toolset_list = [mcp.toolset_name for mcp in MCPS]
    else:
        toolset_list = [t.strip() for t in toolset.split(",")]
    if "rbac" not in toolset_list:  # 403 responses instruct the model to call the RBAC tool
        toolset_list.append("rbac")

    logger.info(
        "Starting %s MCP %s (%s) with toolsets: %s",
        container_brand_long,
        __version__,
        args.transport,
        ", ".join(toolset_list),
    )
    logger.info("Connecting to %s", mcp_server_config["base_url"])
    if mcp_server_config["proxy_url"]:
        logger.info(">>> Using proxy URL: %s", mcp_server_config["proxy_url"])

    logger.info("Authenticating against %s", config.SSO_BASE_URL)

    instructions = get_instructions(toolset_list, readonly=args.readonly)
    instructions_template = Template(instructions)
    instructions = instructions_template.safe_substitute(container_brand_long=container_brand_long)
    mcp_server_config["instructions"] = instructions

    mcp_host = None
    mcp_port = None
    log_level = "WARNING"
    if args.transport in ["sse", "http"]:
        mcp_host = args.host
        mcp_port = args.port
        log_level = "DEBUG" if args.debug else "WARNING"

    # Create and run the MCP server
    mcp_server = InsightsMCPServer(**mcp_server_config)

    mcp_server.register_mcps(toolset_list, readonly=args.readonly)

    version_doc = (get_mcp_version.__doc__ or "").format(container_brand_long=container_brand_long).strip()
    mcp_server.tool(
        get_mcp_version,
        name=MCP_VERSION_TOOL,
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
        description=version_doc,
        title=mcp_tool_title_from_docstring(version_doc),
    )

    # Iterate over all MCPs and their tools to format any descriptions and titles
    # that use {container_brand_long} placeholders.
    _format_all_tool_descriptions(mcp_server, container_brand_long=container_brand_long)

    if args.transport == "sse":
        mcp_server.run(transport="sse", host=mcp_host, port=mcp_port, middleware=_http_scope_middleware(mcp_server))
    elif args.transport == "http":
        logger.info("Running HTTP transport on host: %s, port: %s", mcp_host, mcp_port)
        mcp_server.run(
            transport="http",
            host=mcp_host,
            port=mcp_port,
            log_level=log_level,
            middleware=_http_scope_middleware(mcp_server),
        )
    else:
        mcp_server.run()


if __name__ == "__main__":
    main()
