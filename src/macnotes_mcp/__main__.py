"""CLI entry point for running macnotes-mcp over stdio."""

from __future__ import annotations

import logging
import sys

from .server import create_server


def _configure_stderr_logging() -> None:
    """Ensure all diagnostics go strictly to stderr so stdout carries only MCP protocol frames."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.WARNING)


def main() -> None:
    """Start the local Apple Notes MCP server using stdio transport."""
    _configure_stderr_logging()
    server = create_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
