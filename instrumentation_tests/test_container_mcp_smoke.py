"""Smoke tests against a locally built container image (Podman).

``make test`` and ``make test-instrumentation`` collect this module and skip it.
``make test-local-container-smoke`` sets ``RUN_LOCAL_CONTAINER_SMOKE=1`` so the
tests run against ``LOCAL_CONTAINER_IMAGE`` (default ``insights-mcp``).
``make test-local-container`` and ``make test-local-containers`` build that image
first. Requires Podman.
"""

from __future__ import annotations

import asyncio
import os
import subprocess

import pytest

from instrumentation_tests.container_smoke_support import (
    assert_container_mcp_session,
    container_brand,
    http_mcp_container,
    local_container_image,
    mcp_http_session,
    mcp_stdio_session,
    podman_available,
    run_container_help_contains_brand,
    run_stdio_instructions_smoke,
    stdio_podman_run_args,
)
from tests.mcp_llm_eval.mcp_jsonrpc import fetch_mcp_instructions_http


def _local_container_smoke_enabled() -> bool:
    """True when ``make test-local-container-smoke`` opted in."""
    return os.environ.get("RUN_LOCAL_CONTAINER_SMOKE") == "1"


pytestmark = [
    pytest.mark.instrumentation,
    pytest.mark.skipif(
        not _local_container_smoke_enabled(),
        reason="set RUN_LOCAL_CONTAINER_SMOKE=1 via make test-local-container-smoke",
    ),
    pytest.mark.skipif(not podman_available(), reason="podman not available"),
]


def test_local_container_help_shows_brand():
    """CLI --help in the image mentions CONTAINER_BRAND (legacy upstream smoke parity)."""
    run_container_help_contains_brand()


def test_local_container_stdio_initialize_instructions():
    """Stdio transport: MCP initialize returns instructions (prod client path)."""
    instructions = run_stdio_instructions_smoke()
    assert instructions.strip(), "expected non-empty stdio initialize instructions"


def test_local_container_http_initialize_instructions():
    """HTTP transport: MCP initialize returns instructions."""
    with http_mcp_container() as container:
        instructions = fetch_mcp_instructions_http(container.server_url)
    assert instructions.strip(), "expected non-empty HTTP initialize instructions"


def test_local_container_stdio_mcp_functional():
    """Stdio: tools/list and insights__get_mcp_version against the built image."""
    command, args = stdio_podman_run_args()

    async def _run() -> None:
        async with mcp_stdio_session(command, args) as session:
            await assert_container_mcp_session(session)

    asyncio.run(_run())


def test_local_container_http_mcp_functional():
    """HTTP: tools/list and insights__get_mcp_version against the built image."""

    async def _run() -> None:
        with http_mcp_container() as container:
            async with mcp_http_session(container.server_url) as session:
                await assert_container_mcp_session(session)

    asyncio.run(_run())


def test_local_container_http_image_builder_toolset():
    """HTTP with --toolset image-builder: readonly catalog wiring in the image."""
    server_argv = ["--toolset", "image-builder", "http", "--host", "0.0.0.0", "--port", "8000"]

    async def _run() -> None:
        with http_mcp_container(server_argv=server_argv) as container:
            async with mcp_http_session(container.server_url) as session:
                await assert_container_mcp_session(session, expect_image_builder_subset=True)

    asyncio.run(_run())


def test_local_container_env_brand():
    """Image runs with expected CONTAINER_BRAND (Tier 2 brand matrix)."""
    brand = container_brand()
    image = local_container_image()
    completed = subprocess.run(
        ["podman", "run", "--rm", "-i", "--entrypoint", "/bin/sh", image, "-c", "echo $CONTAINER_BRAND"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.fail(f"podman env check failed: {completed.stderr}")
    assert completed.stdout.strip() == brand
