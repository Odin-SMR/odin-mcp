"""Stateless MCP Streamable HTTP on API Gateway HTTP API payload format 2.0."""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

import httpx
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings

from odin_mcp.server import mcp

HOST = "mcp.odin-smr.org"
ORIGIN = f"https://{HOST}"
PATH = "/mcp"
MAX_REQUEST_BYTES = 64 * 1024
# Base64 leaves the complete proxy response comfortably inside Lambda's 6 MiB limit.
MAX_RESPONSE_BYTES = 3 * 1024 * 1024
_SECURITY = TransportSecuritySettings(allowed_hosts=[HOST], allowed_origins=[ORIGIN])
_PROTOCOL_HEADERS = ("accept", "content-type", "mcp-protocol-version")


def _error(status: int, message: str) -> dict[str, Any]:
    headers = {"content-type": "text/plain; charset=utf-8", "cache-control": "no-store"}
    if status == 405:
        headers["allow"] = "POST"
    return {"statusCode": status, "headers": headers, "body": message}


async def _dispatch(headers: dict[str, str], body: bytes) -> dict[str, Any]:
    # FastMCP uses this low-level server for stdio as well. Reuse its registrations,
    # but give each invocation a new single-use manager, event loop and transport.
    manager = StreamableHTTPSessionManager(
        app=mcp._mcp_server,
        json_response=True,
        stateless=True,
        security_settings=_SECURITY,
        max_request_body_size=MAX_REQUEST_BYTES,
    )
    async with manager.run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=manager.handle_request),
                                     trust_env=False) as client:
            response = await client.post(ORIGIN + PATH, headers=headers, content=body)
    if len(response.content) > MAX_RESPONSE_BYTES:
        return _error(422, "MCP response exceeds the hosted limit. Request fewer files, rows or columns.")
    return {
        "statusCode": response.status_code,
        "headers": {
            "content-type": response.headers.get("content-type", "application/json"),
            "cache-control": "no-store",
        },
        "isBase64Encoded": True,
        "body": base64.b64encode(response.content).decode("ascii"),
    }


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    """Serve one anonymous request. Only MCP headers reach the protocol server."""
    if event.get("version") != "2.0" or event.get("rawPath") != PATH:
        return _error(404, "Unknown endpoint")
    headers = event.get("headers") or {}  # HTTP API v2 lowercases header names.
    if headers.get("host", "").lower() not in (HOST, HOST + ":443"):
        return _error(421, "Invalid Host")
    if "origin" in headers and headers["origin"] != ORIGIN:
        return _error(403, "Invalid Origin")
    if event.get("requestContext", {}).get("http", {}).get("method") != "POST":
        # A stateless JSON server has no standalone SSE stream or session to delete.
        return _error(405, "Use MCP Streamable HTTP POST")
    if headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        return _error(415, "Content-Type must be application/json")

    raw = event.get("body", "")
    encoded = event.get("isBase64Encoded", False)
    if not isinstance(raw, str):
        return _error(400, "Invalid request body")
    max_length = 4 * ((MAX_REQUEST_BYTES + 2) // 3) if encoded else MAX_REQUEST_BYTES
    if len(raw) > max_length:
        return _error(413, "Request body too large")
    try:
        if encoded:
            body = base64.b64decode(raw, validate=True)
            body.decode("utf-8")
        else:
            body = raw.encode("utf-8")
    except ValueError:
        return _error(400, "Invalid UTF-8 request body")
    if len(body) > MAX_REQUEST_BYTES:
        return _error(413, "Request body too large")
    protocol_headers = {name: headers[name] for name in _PROTOCOL_HEADERS if name in headers}
    if any(not value.isascii() for value in protocol_headers.values()):
        return _error(400, "Invalid protocol header")

    # SDK validation errors and HTTP client logs may contain caller input. Lambda
    # processes one invocation at a time; restore the process setting on exit.
    previous_level = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        return asyncio.run(_dispatch(protocol_headers, body))
    except Exception:
        return _error(500, "MCP request processing failed")
    finally:
        logging.disable(previous_level)
