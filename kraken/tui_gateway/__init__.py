"""JSON-RPC gateway for the terminal client (Hermes tui_gateway shape).

The TCP-free split Hermes uses: the client sends JSON-RPC requests with ids
and gets answers; events flow as notifications; a blocking prompt (approval)
is a server-to-client request the client answers by id. The engine
underneath is still the stdio wire server -- this package translates.
"""

from __future__ import annotations

from kraken.tui_gateway.server import Gateway, main

__all__ = ["Gateway", "main"]
