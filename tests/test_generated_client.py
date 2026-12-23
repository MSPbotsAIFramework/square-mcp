"""GeneratedClient (spec-generated tools): URL/version/auth, retry policy, env error, default-off registration."""
import asyncio

import httpx
import pytest

import square_mcp.api_client as ac
from square_mcp.api_client import GeneratedClient, SquareClient, SquareError
from square_mcp.config import Settings
from square_mcp.server import create_mcp_server
from square_mcp.tools.generated_ops import OPS


_REAL = httpx.AsyncClient
_HANDLER = {}


def _patch(monkeypatch, handler):
    _HANDLER["h"] = handler
    real = _REAL

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(lambda r: _HANDLER["h"](r))
        return real(*a, **kw)

    monkeypatch.setattr(ac.httpx, "AsyncClient", factory)

    async def nosleep(_):
        return None

    monkeypatch.setattr(ac.asyncio, "sleep", nosleep)


def test_url_headers_and_methods(monkeypatch):
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True})

    _patch(monkeypatch, h)
    c = GeneratedClient(SquareClient("tok"))
    asyncio.run(c.request("PUT", "/v2/customers/C1/groups/G1", params={"a": 1, "b": None}, json_body={"x": 1}))
    r = seen[0]
    assert r.method == "PUT" and str(r.url) == "https://connect.squareup.com/v2/customers/C1/groups/G1?a=1"
    assert r.headers["authorization"] == "Bearer tok" and r.headers["square-version"] == ac.GENERATED_API_VERSION
    assert r.read() == b'{"x":1}'
    asyncio.run(c.request("POST", "/oauth2/token/status"))
    assert str(seen[1].url) == "https://connect.squareup.com/oauth2/token/status"


def test_sandbox_origin(monkeypatch):
    seen = []
    _patch(monkeypatch, lambda req: (seen.append(req), httpx.Response(204))[1])
    out = asyncio.run(GeneratedClient(SquareClient("t", "https://connect.squareupsandbox.com/v2")).request("DELETE", "/v2/x/1"))
    assert out is None and seen[0].url.host == "connect.squareupsandbox.com"


def test_retry_policy(monkeypatch):
    calls = []

    def h500(req):
        calls.append(1)
        return httpx.Response(500, json={"errors": [{"code": "BOOM", "detail": "bad"}]})

    _patch(monkeypatch, h500)
    c = GeneratedClient(SquareClient("t"))
    with pytest.raises(SquareError) as e:
        asyncio.run(c.request("POST", "/v2/payments", json_body={}))
    assert e.value.status_code == 500 and len(calls) == 1
    calls.clear()
    with pytest.raises(SquareError):
        asyncio.run(c.request("GET", "/v2/payments"))
    assert len(calls) == 4
    n = []

    def h429(req):
        n.append(1)
        return httpx.Response(429 if len(n) == 1 else 200, json={"v": 1})

    _patch(monkeypatch, h429)
    with pytest.raises(SquareError) as e:  # a change is sent once, even on 429
        asyncio.run(c.request("POST", "/v2/payments", json_body={}))
    assert e.value.status_code == 429 and len(n) == 1
    n.clear()
    assert asyncio.run(c.request("POST", "/v2/orders/search", json_body={}, read=True)) == {"v": 1} and len(n) == 2


def test_environment_error_is_surfaced():
    err = SquareError(400, "invalid_argument", "bad env", False)
    with pytest.raises(SquareError):
        asyncio.run(GeneratedClient(err).request("GET", "/v2/locations"))


def test_generated_tools_default_off():
    s = Settings(auth_mode="gateway")
    off = {t.name for t in asyncio.run(create_mcp_server(s).list_tools())}
    assert not any(o["name"] in off for o in OPS)
    on = {t.name for t in asyncio.run(create_mcp_server(s, check_grant=lambda n: False).list_tools())}
    assert all(o["name"] in on for o in OPS)  # every class is registered; the header decides who sees it


def test_version_header_not_a_tool_param():
    for o in OPS:
        assert "square-version" not in {p["wire"].lower() for p in o["params"]}


def test_every_path_placeholder_has_a_path_param():
    import re
    for o in OPS:
        assert set(re.findall(r"\{([^}]+)\}", o["path"])) == {p["wire"] for p in o["params"] if p["loc"] == "path"}, o["name"]
