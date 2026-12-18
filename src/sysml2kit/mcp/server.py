"""MCP server singleton.

Ordering rule: the singleton is assigned before tool modules are imported,
so their module-level ``get_mcp()`` re-enters and receives the partially
built instance instead of recursing.
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any, cast

from sysml2kit.workspace import configure_workspace

logger = logging.getLogger(__name__)

_server: Any = None  # typed loosely: the class differs between MCP SDK generations


def _load_mcp_server_class() -> type[Any]:
    """Resolve the MCP server class across MCP SDK 2.x (MCPServer) and 1.x (FastMCP)."""
    for module_name, attr_name in (
        ("mcp.server", "MCPServer"),
        ("mcp.server.fastmcp", "FastMCP"),
    ):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        server_cls = getattr(module, attr_name, None)
        if server_cls is not None:
            return cast(type[Any], server_cls)
    raise ImportError("the MCP server needs the 'mcp' extra: pip install sysml2kit[mcp]")


def get_mcp() -> Any:
    """Return the process-wide MCP server instance, building it on first call."""
    return _get_server()


def _get_server() -> Any:
    global _server
    if _server is not None:
        return _server

    server_cls = _load_mcp_server_class()
    _server = server_cls(
        name="sysml2kit",
        instructions=(
            "Work with SysML v2 models: create, edit, query, inspect, validate, diff, "
            "export, and diagram model files, extract machine-checkable requirements, "
            "and run bound multi-fidelity verification analyses with traceability. "
            "Inputs are .json interchange files (always supported) or .sysml text "
            "(needs the parse extra). All paths are confined to the configured workspace "
            "root. Artifacts are returned as file paths, not raw payloads."
        ),
    )

    import sysml2kit.mcp.tools_model
    import sysml2kit.mcp.tools_requirements  # noqa: F401

    return _server


def run_server(
    transport: str = "stdio",
    *,
    workspace: str | Path | None = None,
    allow_outside: bool = False,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    """Run the MCP server on the given transport with workspace confinement."""
    configure_workspace(workspace, allow_outside=allow_outside)
    server = _get_server()
    settings = getattr(server, "settings", None)
    if transport in ("streamable-http", "sse") and (
        settings is None or not hasattr(settings, "host")
    ):
        server.run(transport=transport, host=host, port=port)
        return
    if settings is not None:
        if hasattr(settings, "host"):
            settings.host = host
        if hasattr(settings, "port"):
            settings.port = port
    server.run(transport=transport)
