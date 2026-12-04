"""Utility functions for testing."""

import os
from enum import StrEnum


class LLMAPIMode(StrEnum):
    """Available Insights API modes for LLM tests."""

    LIVE = "live"
    MOCK = "mock"


def get_llm_api_mode() -> LLMAPIMode:
    """Return the normalized LLM-test API mode, defaulting to the local mock."""
    mode = os.getenv("INSIGHTS_TEST_LLM_API_MODE", LLMAPIMode.MOCK.value).strip().lower()
    try:
        return LLMAPIMode(mode)
    except ValueError as exc:
        valid_modes = ", ".join(sorted(LLMAPIMode))
        raise ValueError(f"INSIGHTS_TEST_LLM_API_MODE must be one of {valid_modes}; got {mode!r}") from exc


def has_insights_credentials() -> bool:
    """Return True when Insights service account credentials are available in the environment."""
    client_id = os.getenv("INSIGHTS_CLIENT_ID") or os.getenv("LIGHTSPEED_CLIENT_ID") or ""
    client_secret = os.getenv("INSIGHTS_CLIENT_SECRET") or os.getenv("LIGHTSPEED_CLIENT_SECRET") or ""
    return bool(client_id and client_secret)


def should_skip_insights_llm_tests() -> bool:
    """Check if LLM integration tests that call Insights APIs should be skipped."""
    return not has_insights_credentials()
