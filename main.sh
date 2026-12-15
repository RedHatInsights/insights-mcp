#!/bin/bash
# Lightrail 2 platform entrypoint (Python framework).
#
# The platform starts applications with `bash -c "$APP_ENTRYPOINT"` and the
# default APP_ENTRYPOINT is ./main.sh (see the Lightrail 2 Python framework
# documentation). The app must listen on 0.0.0.0:8081 because Apache and the
# health probes proxy to that address; the values below remain overridable
# through environment variables for local and preview runs.
export FASTMCP_CHECK_FOR_UPDATES=off
export INSIGHTS_MCP_HOST="${INSIGHTS_MCP_HOST:-0.0.0.0}"
export INSIGHTS_MCP_HTTP_PORT="${INSIGHTS_MCP_HTTP_PORT:-8081}"
exec insights-mcp http
