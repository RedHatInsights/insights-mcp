"""Pytest fixtures for selecting the Insights API used by LLM tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.mock_insights_api import MockInsightsHTTPServer
from tests.mock_insights_api.factory import create_mock_insights_api
from tests.mock_insights_api.openapi import fetch_openapi_documents
from tests.utils import LLMAPIMode, get_llm_api_mode


@pytest.fixture(scope="session")
def insights_llm_api_mode() -> LLMAPIMode:
    """Select the mock API by default or the explicitly requested live API."""
    return get_llm_api_mode()


@pytest.fixture(scope="session")
def mock_insights_http_server(request: pytest.FixtureRequest) -> Iterator[MockInsightsHTTPServer | None]:
    """Run the catalog-backed Insights API when the LLM tests use mock mode."""
    api_mode = request.getfixturevalue("insights_llm_api_mode")
    if api_mode == LLMAPIMode.LIVE:
        yield None
        return

    openapi_documents = fetch_openapi_documents()
    with MockInsightsHTTPServer(create_mock_insights_api(openapi_documents=openapi_documents)) as server:
        yield server


@pytest.fixture(scope="session")
def llm_mcp_stdio_env(request: pytest.FixtureRequest) -> dict[str, str] | None:
    """Return environment overrides for stdio MCP children in mock mode."""
    mock_server = request.getfixturevalue("mock_insights_http_server")
    if mock_server is None:
        return None
    return {"INSIGHTS_BASE_URL": mock_server.base_url}
