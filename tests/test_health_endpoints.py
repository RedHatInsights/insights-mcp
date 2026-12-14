"""Tests for the /health/live and /health/ready probe endpoints."""

from unittest.mock import patch

import pytest
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from pydantic import AnyHttpUrl
from starlette.testclient import TestClient

from insights_mcp.server import InsightsMCPServer

PROBE_PATHS = ["/health/live", "/health/ready"]


def _make_server() -> InsightsMCPServer:
    """Build a minimal server instance for probe testing."""
    return InsightsMCPServer(name="probe-test", instructions="probe test server", mcp_transport="http")


@pytest.mark.parametrize("path", PROBE_PATHS)
def test_health_probes_without_auth(path: str):
    """Both probes answer 200 with the standard payload when no auth provider is configured."""
    client = TestClient(_make_server().http_app())
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", PROBE_PATHS)
def test_health_probes_bypass_auth(path: str, monkeypatch: pytest.MonkeyPatch):
    """Both probes answer 200 without credentials even when an auth provider is configured."""
    verifier = JWTVerifier(
        public_key="probe-test-secret",
        algorithm="HS256",
        issuer="https://auth.example.com",
        audience="insights-mcp",
    )
    provider = RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[AnyHttpUrl("https://auth.example.com")],
        base_url="http://probe-test.example.com",
        resource_base_url="http://probe-test.example.com",
    )
    monkeypatch.setattr("insights_mcp.server.config.AUTH_SERVER", "https://auth.example.com")
    with patch("insights_mcp.server.build_auth_provider", return_value=provider):
        server = _make_server()
    assert server.auth is not None

    client = TestClient(server.http_app())
    # The MCP endpoint itself must reject unauthenticated requests ...
    assert client.post("/mcp").status_code == 401
    # ... while the health probes stay reachable for container probes.
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
