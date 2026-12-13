"""Small offline guidance call for the candidate version and public release smoke test."""

import base64
import json
import sys
import time
import urllib.error
import urllib.request


HOST = "mcp.odin-smr.org"
HEADERS = {
    "host": HOST,
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-11-25",
}
REQUEST = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "list_research_topics_tool", "arguments": {}},
}


def verify(response):
    result = response.get("result", {})
    content = result.get("structuredContent", {})
    if (response.get("id") != 1 or result.get("isError") or
            content.get("ok") is not True or not content["data"].get("topics")):
        sys.exit("The release smoke test did not return research topics.")


if __name__ == "__main__":
    mode, = sys.argv[1:]
    body = json.dumps(REQUEST)
    if mode == "event":
        print(json.dumps({
            "version": "2.0", "rawPath": "/mcp", "headers": HEADERS,
            "requestContext": {"http": {"method": "POST"}},
            "body": body, "isBase64Encoded": False,
        }))
    elif mode == "verify-proxy":
        proxy = json.load(sys.stdin)
        if proxy.get("statusCode") != 200:
            sys.exit("The candidate returned an unsuccessful proxy response.")
        payload = base64.b64decode(proxy["body"]) if proxy.get("isBase64Encoded") else proxy["body"]
        verify(json.loads(payload))
    elif mode == "public":
        request = urllib.request.Request(f"https://{HOST}/mcp", body.encode(), headers=HEADERS)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=32) as reply:
                    if reply.geturl() != request.full_url:
                        sys.exit("Unexpected redirect at the public MCP endpoint.")
                    verify(json.load(reply))
                break
            except urllib.error.HTTPError as error:
                if attempt == 2 or error.code not in {429, 500, 502, 503, 504}:
                    raise
            except (TimeoutError, urllib.error.URLError):
                if attempt == 2:
                    raise
            time.sleep(2 ** (attempt + 1))
    else:
        sys.exit("Expected event, verify-proxy or public.")
