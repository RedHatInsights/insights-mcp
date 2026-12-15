"""Configuration module for Insights MCP server.

This module centralizes all environment variable handling and configuration
to make settings easily reusable across different modules.
"""

import os

# Base URLs and endpoints
INSIGHTS_BASE_URL = os.getenv("INSIGHTS_BASE_URL") or os.getenv("LIGHTSPEED_BASE_URL") or "https://console.redhat.com"
# Optional proxy URL for non Production environments
INSIGHTS_PROXY_URL = os.getenv("INSIGHTS_PROXY_URL") or os.getenv("LIGHTSPEED_PROXY_URL") or None
SSO_BASE_URL = (
    os.getenv("INSIGHTS_SSO_BASE_URL")
    or os.getenv("LIGHTSPEED_SSO_BASE_URL")
    or os.getenv("SSO_BASE_URL")
    or "https://sso.redhat.com"
)
SSO_CONFIG_URL = (
    os.getenv("SSO_CONFIG_URL") or f"{SSO_BASE_URL}/auth/realms/redhat-external/.well-known/openid-configuration"
)
SSO_TOKEN_ENDPOINT = (
    os.getenv("SSO_TOKEN_ENDPOINT") or f"{SSO_BASE_URL}/auth/realms/redhat-external/protocol/openid-connect/token"
)
SSO_OAUTH_TIMEOUT_SECONDS = int(os.getenv("SSO_OAUTH_TIMEOUT_SECONDS", "30"))


def _env_timeout_seconds(insights_name: str, lightspeed_name: str, default: int) -> int:
    """Read a positive integer timeout, preferring the Insights env var over Lightspeed.

    Args:
        insights_name: Environment variable checked first.
        lightspeed_name: Environment variable used when the Insights variable is unset or empty.
        default: Value used when both variables are unset or empty.

    Returns:
        Timeout in seconds.

    Raises:
        ValueError: When the selected value is not a positive integer. The message includes
            the invalid value.
    """
    raw_value = os.getenv(insights_name) or os.getenv(lightspeed_name) or str(default)
    try:
        timeout_seconds = int(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"{insights_name} or {lightspeed_name} must be a positive integer number of seconds; got '{raw_value}'."
        ) from exc
    if timeout_seconds <= 0:
        raise ValueError(
            f"{insights_name} or {lightspeed_name} must be a positive integer number of seconds; got '{raw_value}'."
        )
    return timeout_seconds


# Insights list queries can exceed httpx's 5s default (for example the vulnerability CVE search).
INSIGHTS_HTTP_TIMEOUT_SECONDS = _env_timeout_seconds(
    "INSIGHTS_HTTP_TIMEOUT_SECONDS",
    "LIGHTSPEED_HTTP_TIMEOUT_SECONDS",
    15,
)


def _env_port(insights_name: str, lightspeed_name: str, default: int) -> int:
    """Read a TCP port number, preferring the Insights env var over Lightspeed.

    Args:
        insights_name: Environment variable checked first.
        lightspeed_name: Environment variable used when the Insights variable is unset or empty.
        default: Port used when both variables are unset or empty.

    Returns:
        The port number.

    Raises:
        ValueError: When the selected value is not a valid TCP port number. The message
            includes the invalid value.
    """
    raw_value = os.getenv(insights_name) or os.getenv(lightspeed_name) or str(default)
    try:
        port = int(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"{insights_name} or {lightspeed_name} must be a valid TCP port number; got '{raw_value}'."
        ) from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"{insights_name} or {lightspeed_name} must be a valid TCP port number; got '{raw_value}'.")
    return port


# HTTP/SSE transport bind settings. These act as argparse defaults in
# insights_mcp.server; CLI flags always take precedence. Host defaults to the
# loopback interface so self-hosted deployments are not exposed unintentionally;
# platform deployments (for example Lightrail) override it via main.sh.
INSIGHTS_MCP_HOST = os.getenv("INSIGHTS_MCP_HOST") or os.getenv("LIGHTSPEED_MCP_HOST") or "127.0.0.1"
INSIGHTS_MCP_HTTP_PORT = _env_port("INSIGHTS_MCP_HTTP_PORT", "LIGHTSPEED_MCP_HTTP_PORT", 8000)
INSIGHTS_MCP_SSE_PORT = _env_port("INSIGHTS_MCP_SSE_PORT", "LIGHTSPEED_MCP_SSE_PORT", 9000)


# HTTP transport auth provider (rh_fastmcp_server_commons.auth.build_auth_provider).
# rh_fastmcp_server_commons reads these directly from os.getenv() at import time
# (see insights_mcp.server.configure_auth_env_defaults()); exposed here for validation
# and tests. When AUTH_SERVER is unset, no auth provider is configured and raw Bearer
# token pass-through is used (backward-compatible with stdio and self-hosted deployments).
AUTH_SERVER = os.getenv("AUTH_SERVER") or ""
AUTH_ISSUER = os.getenv("AUTH_ISSUER") or ""
# Read directly by rh_fastmcp_server_commons (no Python binding needed here):
# MCP_BASE_URL:        Public base URL of this MCP server (e.g. https://my-server.example.com);
#                      bridged to AUTH_RESOURCE by insights_mcp.server before import.
# AUTH_RESOURCE:       MCP resource URL fallback (defaults to {MCP_BASE_URL}/mcp)
# AUTH_REQUIRED_SCOPES: Comma-separated required scopes (recommended: openid,api.console,api.ocm)
# AUTH_AUDIENCE:       Comma-separated accepted JWT audiences (optional)
# AUTH_JWKS_URI:       Override JWKS endpoint (otherwise fetched from AUTH_SERVER discovery)

# Traditional service account credentials (stdio transport).
# Unset or empty env vars become None so OAuth clients apply constructor defaults
# (for example rhsm-api for refresh-token auth) instead of sending "".
INSIGHTS_CLIENT_ID = os.getenv("INSIGHTS_CLIENT_ID") or None
INSIGHTS_CLIENT_SECRET = os.getenv("INSIGHTS_CLIENT_SECRET") or None
# if none is set, fallback to lightspeed credentials
if not INSIGHTS_CLIENT_ID and not INSIGHTS_CLIENT_SECRET:
    INSIGHTS_CLIENT_ID = os.getenv("LIGHTSPEED_CLIENT_ID") or None
    INSIGHTS_CLIENT_SECRET = os.getenv("LIGHTSPEED_CLIENT_SECRET") or None
INSIGHTS_REFRESH_TOKEN = os.getenv("INSIGHTS_REFRESH_TOKEN") or os.getenv("LIGHTSPEED_REFRESH_TOKEN") or None

# Argument toolset
INSIGHTS_MCP_TOOLSET = os.getenv("INSIGHTS_TOOLSET") or os.getenv("LIGHTSPEED_TOOLSET") or "all"
INSIGHTS_MCP_DISABLE_VERSION_CHECK = (
    os.getenv("INSIGHTS_MCP_DISABLE_VERSION_CHECK") or os.getenv("LIGHTSPEED_MCP_DISABLE_VERSION_CHECK") or None
)

# Brand configuration for dynamic variable naming in user-facing messages
CONTAINER_BRAND = os.getenv("CONTAINER_BRAND", "insights")
# Strip "red-hat-" prefix if present (e.g., "red-hat-lightspeed" -> "lightspeed")
_brand_prefix = CONTAINER_BRAND.replace("red-hat-", "")
# Derive variable names dynamically for error messages
BRAND_CLIENT_ID_ENV = f"{_brand_prefix.upper()}_CLIENT_ID"
BRAND_CLIENT_SECRET_ENV = f"{_brand_prefix.upper()}_CLIENT_SECRET"
BRAND_CLIENT_ID_HEADER = f"{_brand_prefix.lower()}-client-id"
BRAND_CLIENT_SECRET_HEADER = f"{_brand_prefix.lower()}-client-secret"
