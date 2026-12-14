"""Helpers for smoke-testing a locally built MCP container image via Podman."""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator, Iterator

import requests

from insights_mcp.client import MCP_VERSION_TOOL
from insights_mcp.mcp_subprocess import (
    ServerConnectionError,
    create_mcp_init_request,
    get_free_port,
)
from tests.mcp_llm_eval.mcp_jsonrpc import DEFAULT_JSON_HEADERS, fetch_mcp_instructions_stdio

_HTTP_CONTAINER_PORT = 8000
_VERSION_CHECK_ENV = {
    "INSIGHTS_MCP_DISABLE_VERSION_CHECK": "True",
    "LIGHTSPEED_MCP_DISABLE_VERSION_CHECK": "True",
}


def podman_available() -> bool:
    """Return True when the podman CLI is on PATH."""
    from shutil import which

    return which("podman") is not None


def local_container_image() -> str:
    """Image reference for smoke tests (set by ``make test-local-container-smoke``)."""
    return os.environ.get("LOCAL_CONTAINER_IMAGE", "insights-mcp")


def expected_mcp_version() -> str:
    """Built image version string to assert in tool output."""
    return os.environ.get("EXPECTED_MCP_VERSION") or os.environ.get("INSIGHTS_MCP_VERSION") or ""


def container_brand() -> str:
    """Expected ``CONTAINER_BRAND`` value inside the image."""
    return os.environ.get("CONTAINER_BRAND", "insights")


def _podman_env_flags(extra: dict[str, str] | None = None) -> list[str]:
    flags: list[str] = []
    merged = dict(_VERSION_CHECK_ENV)
    if extra:
        merged.update(extra)
    for key, value in merged.items():
        flags.extend(["-e", f"{key}={value}"])
    return flags


def stdio_podman_run_args(image: str | None = None, server_argv: list[str] | None = None) -> tuple[str, list[str]]:
    """Return ``(command, args)`` for :func:`fetch_mcp_instructions_stdio` against a container."""
    img = image or local_container_image()
    argv = server_argv if server_argv is not None else ["stdio"]
    args = ["run", "--rm", "-i", *_podman_env_flags(), img, *argv]
    return "podman", args


def wait_for_http_mcp_url(server_url: str, timeout_seconds: float = 30) -> None:
    """POST MCP initialize until the HTTP endpoint responds or raise."""
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = requests.post(
                server_url,
                json=create_mcp_init_request(),
                headers=DEFAULT_JSON_HEADERS,
                timeout=10,
            )
            if response.status_code == 200:
                return
            last_error = ServerConnectionError(f"HTTP {response.status_code}: {response.text[:500]}")
        except requests.exceptions.RequestException as exc:
            last_error = exc
        time.sleep(1)
    raise ServerConnectionError(f"MCP HTTP server not ready at {server_url}: {last_error}") from last_error


@dataclass
class HttpMcpContainer:
    """Run ``podman run -d`` with HTTP transport and map host port to 8000 in the container."""

    image: str
    name_prefix: str = "insights-mcp-smoke"
    server_argv: list[str] = field(
        default_factory=lambda: ["http", "--host", "0.0.0.0", "--port", str(_HTTP_CONTAINER_PORT)]
    )
    extra_env: dict[str, str] | None = None

    host_port: int = field(init=False)
    container_name: str = field(init=False)
    server_url: str = field(init=False)

    def start(self) -> None:
        self.host_port = get_free_port()
        self.container_name = f"{self.name_prefix}-{self.host_port}"
        self.server_url = f"http://127.0.0.1:{self.host_port}/mcp/"
        cmd = [
            "podman",
            "run",
            "--rm",
            "-d",
            "--name",
            self.container_name,
            "-p",
            f"127.0.0.1:{self.host_port}:{_HTTP_CONTAINER_PORT}",
            *_podman_env_flags(self.extra_env),
            self.image,
            *self.server_argv,
        ]
        completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            raise RuntimeError(f"podman run failed ({completed.returncode}): {completed.stderr or completed.stdout}")
        wait_for_http_mcp_url(self.server_url)

    def stop(self) -> None:
        if not getattr(self, "container_name", None):
            return
        subprocess.run(
            ["podman", "rm", "-f", self.container_name],
            capture_output=True,
            text=True,
            check=False,
        )

    def __enter__(self) -> HttpMcpContainer:
        self.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.stop()


@contextmanager
def http_mcp_container(
    image: str | None = None,
    server_argv: list[str] | None = None,
) -> Iterator[HttpMcpContainer]:
    """Context manager wrapping :class:`HttpMcpContainer`."""
    argv = server_argv or ["http", "--host", "0.0.0.0", "--port", str(_HTTP_CONTAINER_PORT)]
    container = HttpMcpContainer(image=image or local_container_image(), server_argv=argv)
    try:
        container.start()
        yield container
    finally:
        container.stop()


@asynccontextmanager
async def mcp_stdio_session(command: str, args: list[str], env: dict[str, str] | None = None) -> AsyncIterator:
    """Yield a connected :class:`mcp.ClientSession` over stdio."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server_parameters = StdioServerParameters(command=command, args=args, env=env)
    async with stdio_client(server_parameters) as (read, write):
        async with ClientSession(read, write) as session:
            yield session


@asynccontextmanager
async def mcp_http_session(server_url: str) -> AsyncIterator:
    """Yield a connected :class:`mcp.ClientSession` over streamable HTTP."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(server_url) as (read, write, _get_session_id):
        async with ClientSession(read, write) as session:
            yield session


async def assert_container_mcp_session(session, *, expect_image_builder_subset: bool = False) -> None:
    """Shared assertions: initialize, tools/list, and version tool call."""
    init_result = await session.initialize()
    assert (init_result.instructions or "").strip(), "expected non-empty MCP initialize instructions"

    tools_result = await session.list_tools()
    names = [tool.name for tool in tools_result.tools]
    assert MCP_VERSION_TOOL in names, f"{MCP_VERSION_TOOL} missing from tools/list"
    assert names, "tools/list returned no tools"

    if expect_image_builder_subset:
        image_builder_names = [name for name in names if name.startswith("image-builder__")]
        assert image_builder_names, "expected image-builder__ tools"
        assert "image-builder__get_blueprints" in names
        assert all(name.startswith("image-builder__") for name in image_builder_names)

    call_result = await session.call_tool(MCP_VERSION_TOOL, {})
    is_error = getattr(call_result, "is_error", None) or getattr(call_result, "isError", False)
    assert not is_error, f"call_tool {MCP_VERSION_TOOL} failed"
    text_blocks = [block.text for block in call_result.content if hasattr(block, "text") and block.text]
    body = "\n".join(text_blocks)
    assert "Current version:" in body, f"unexpected version tool output: {body!r}"
    expected = expected_mcp_version()
    if expected:
        assert expected in body, f"expected version {expected!r} in tool output: {body!r}"


def run_stdio_instructions_smoke(server_argv: list[str] | None = None) -> str:
    """Sync wrapper around stdio initialize instructions (Tier 1)."""
    import asyncio

    command, args = stdio_podman_run_args(server_argv=server_argv)

    async def _run() -> str:
        return await fetch_mcp_instructions_stdio(command, args)

    return asyncio.run(_run())


def run_container_help_contains_brand(image: str | None = None) -> None:
    """Match legacy ``check_container`` --help grep for local images."""
    img = image or local_container_image()
    brand = container_brand()
    completed = subprocess.run(
        ["podman", "run", "--rm", "-i", img, "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(f"--help failed ({completed.returncode}): {completed.stderr}")
    if brand not in completed.stdout:
        raise AssertionError(f"expected brand {brand!r} in --help output")
