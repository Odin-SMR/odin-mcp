"""Keep the test suite independent of cloud accounts and external services."""

import io
import json
import socket

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from odin_mcp import public_http
from odin_mcp.config import ARCHIVE_INDEX_URL


@pytest.fixture(autouse=True)
def disable_external_connections(monkeypatch, tmp_path):
    original_connect = socket.socket.connect

    def blocked(*args, **kwargs):
        raise AssertionError("Tests must use synthetic data and mocked external services")

    def connect_local_only(sock, address):
        # Windows asyncio uses a loopback TCP socketpair for internal wakeups.
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):
            return original_connect(sock, address)
        return blocked()

    monkeypatch.setattr(socket.socket, "connect", connect_local_only)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "absent-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "absent-aws-credentials"))


@pytest.fixture
def mock_public_service(monkeypatch):
    table = pa.table({"time": pa.array([1, None], type=pa.timestamp("ns", tz="UTC")),
                      "quality": pa.array([None, None], type=pa.int64()),
                      "vmr": [-1e-9, float("nan")], "avk": [[0.2, 0.8], None]})
    output = io.BytesIO()
    pq.write_table(table, output)
    body = output.getvalue()
    file_url = "https://odin-smr.org/l2/project=P/freq_mode=1/inv_mode=stnd/product=O3/year=2019/month=03/a.parquet"
    index_url = "https://odin-smr.org/parquet/archive/test/g-a.json"
    docs = {ARCHIVE_INDEX_URL: {"schema_version": 1, "snapshot_id": "test", "groups": [
        {"id": "g-a", "project": "P", "product": "O3", "frequency_mode": 1, "inversion_mode": "stnd", "level": "L2",
         "file_count": 1, "size_bytes": len(body), "index_url": index_url}]},
        index_url: {"schema_version": 1, "snapshot_id": "test", "group_id": "g-a", "files": [
            {"url": file_url, "size_bytes": len(body), "year": 2019, "month": 3, "etag": "test-etag", "last_modified": None}]}}
    requests = []
    def handler(request):
        requests.append(request)
        assert "authorization" not in request.headers and "cookie" not in request.headers
        url = str(request.url)
        if url == file_url:
            assert request.headers["if-match"] == '"test-etag"'
            return httpx.Response(200, headers={"ETag": '"test-etag"', "Content-Length": str(len(body))}, stream=httpx.ByteStream(body))
        if url in docs:
            content = json.dumps(docs[url]).encode()
            return httpx.Response(200, stream=httpx.ByteStream(content))
        return httpx.Response(503, stream=httpx.ByteStream(b"unavailable"))
    monkeypatch.setattr(public_http, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler), trust_env=False))
    return file_url, requests
