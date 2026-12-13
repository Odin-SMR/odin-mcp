"""Exercise the hosted endpoint through HTTP API v2 events and the MCP client."""

import asyncio
import base64
import json
import logging

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from odin_mcp import hosted


def event(body="", *, method="POST", headers=None, encoded=False):
    return {
        "version": "2.0",
        "rawPath": "/mcp",
        "requestContext": {"http": {"method": method}},
        "headers": {"host": hosted.HOST, "accept": "application/json, text/event-stream",
                    "content-type": "application/json", **(headers or {})},
        "body": body,
        "isBase64Encoded": encoded,
    }


def test_streamable_client_on_independent_lambda_invocations(mock_public_service):
    file_url, requests = mock_public_service
    statuses = []

    async def gateway(request):
        body = (await request.aread()).decode()
        response = await asyncio.to_thread(hosted.handler, event(body, method=request.method,
                                           headers=dict(request.headers)), None)
        statuses.append(response["statusCode"])
        payload = response["body"]
        if response.get("isBase64Encoded"):
            payload = base64.b64decode(payload)
        return httpx.Response(response["statusCode"], headers=response["headers"], content=payload)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as client:
            async with streamable_http_client(hosted.ORIGIN + "/mcp", http_client=client) as (read, write, session_id):
                async with ClientSession(read, write) as session:
                    assert (await session.initialize()).serverInfo.name == "odin-level2"
                    assert session_id() is None
                    names = {tool.name for tool in (await session.list_tools()).tools}
                    assert {"list_parquet_files_tool", "read_parquet_preview_tool",
                            "read_parquet_columns_tool", "list_research_topics_tool"} <= names
                    guide = await session.read_resource("odin://research/guide")
                    assert guide.contents[0].text.startswith("# Researching Odin SMR")
                    prompt = await session.get_prompt("plan_odin_analysis", {"question": "Compare ozone profiles"})
                    assert "Compare ozone profiles" in prompt.messages[0].content.text
                    preview = await session.call_tool("read_parquet_preview_tool", {"file_url": file_url, "rows": 1})
                    assert not preview.isError and preview.structuredContent["ok"]
                    row = preview.structuredContent["data"]["files"][0]["rows"][0]
                    assert row["quality"] is None and row["avk"] == [0.2, 0.8]

    asyncio.run(asyncio.wait_for(exercise(), timeout=20))
    assert 202 in statuses and set(statuses) == {200, 202}
    assert requests


@pytest.mark.parametrize("request_event, status", [
    (event(headers={"origin": "https://example.org"}), 403),
    (event(headers={"origin": ""}), 403),
    (event(method="GET", headers={"origin": "null"}), 403),
    (event(headers={"host": "example.org", "x-forwarded-host": hosted.HOST}), 421),
    (event(headers={"host": hosted.HOST + ",example.org"}), 421),
    (event(headers={"content-type": "text/plain"}), 415),
    (event(method="GET", headers={"origin": hosted.ORIGIN}), 405),
    (event(method="DELETE"), 405),
    (event("x" * (hosted.MAX_REQUEST_BYTES + 1)), 413),
    (event("é" * (hosted.MAX_REQUEST_BYTES // 2 + 1)), 413),
    (event("!" * 16, encoded=True), 400),
    (event(base64.b64encode(b"\xff").decode(), encoded=True), 400),
    ({**event(), "rawPath": "/"}, 404),
])
def test_transport_rejections(request_event, status):
    result = hosted.handler(request_event, None)
    assert result["statusCode"] == status
    if status == 405:
        assert result["headers"]["allow"] == "POST"


def test_base64_request_origin_and_sdk_protocol_version_validation():
    body = base64.b64encode(b'{"jsonrpc":"2.0","id":1,"method":"ping"}').decode()
    request = event(body, encoded=True, headers={"origin": hosted.ORIGIN})
    result = hosted.handler(request, None)
    assert json.loads(base64.b64decode(result["body"])) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    request["headers"]["mcp-protocol-version"] = "invalid"
    assert hosted.handler(request, None)["statusCode"] == 400


def test_payloads_stay_out_of_logs_and_oversize_responses_are_rejected(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    marker = "example-test-private-argument"
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": marker, "arguments": {}}}
    request = event(json.dumps(call))
    result = hosted.handler(request, None)
    assert json.loads(base64.b64decode(result["body"]))["result"]["isError"]
    assert marker not in caplog.text
    monkeypatch.setattr(hosted, "MAX_RESPONSE_BYTES", 1)
    assert hosted.handler(request, None)["statusCode"] == 422
