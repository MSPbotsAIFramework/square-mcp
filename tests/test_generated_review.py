"""Review rules for the generated tools: withheld data, secrets, write-once, uploads, descriptions, old refund tool."""
import json

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from square_mcp.api_client import GeneratedClient, SquareClient
from square_mcp.tools import generated as G
from square_mcp.tools import generated_notes as N
from square_mcp.tools.generated_ops import OPS

BY = {o["name"]: o for o in OPS}
APP = FastMCP("t")
G.register(APP, lambda: GeneratedClient(SquareClient("t")), check_grant=lambda n: True, guard=N.guard)


class Upstream:
    def __init__(self, monkeypatch, handler):
        self.requests = []

        async def send(client, request, **kw):
            await request.aread()
            self.requests.append(request)
            r = handler(request)
            return httpx.Response(r.status_code, content=r.content, headers=r.headers, request=request)

        monkeypatch.setattr(httpx.AsyncClient, "send", send)

    def __len__(self):
        return len(self.requests)


async def call(name, **kw):
    res = await APP.call_tool(name, kw)
    content = res[0] if isinstance(res, tuple) else res
    return "\n".join(c.text for c in content)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def fast(*a, **k):
        return None

    monkeypatch.setattr("asyncio.sleep", fast)


def test_registered_counts():
    cls = {c: sum(1 for o in OPS if o["cls"] == c) for c in ("read", "restricted_read", "write", "high_risk")}
    assert sum(cls.values()) == len(OPS) == 308 and all(cls.values())


def test_every_change_tool_has_effect_text_and_untested_note():
    tools = {t.name: t for t in APP._tool_manager.list_tools()}
    for o in OPS:
        d = tools[o["name"]].description
        assert "[not yet tested with a live account]" in d
        if o["cls"] in ("write", "high_risk"):
            assert N.EFFECTS[o["name"]] in d
        assert "<br>" not in d and "](http" not in d


@pytest.mark.asyncio
async def test_withheld_fields_never_come_back(monkeypatch):
    body = {"locations": [{"id": "L1", "name": "Main", "access_token": "AT", "refresh_token": "RT", "signature_key": "SK",
                           "wage_setting": {"hourly_rate": 1}, "hourly_rate": {"amount": 5}, "custom_attribute_values": {"x": {"value": "v"}},
                           "unit_cost": {"amount": 3}, "item_variation_vendor_info_data": {"price_money": 1}, "gan": "7783320001001635",
                           "client_secret": "CS", "source_id": "cnon:x"}]}
    Upstream(monkeypatch, lambda r: httpx.Response(200, json=body))
    for name in ("square_list_locations_2530ed", "square_search_team_members", "square_create_customer"):
        kw = {"body": {}} if BY[name]["body"] else {}
        out = await call(name, **kw)
        for leak in ("AT", "RT", "SK", "CS", "7783320001001635", "cnon:x", "hourly_rate", "wage", "unit_cost", "vendor_info", "custom_attribute_values"):
            assert leak not in out, (name, leak)
        assert "Main" in out


@pytest.mark.asyncio
async def test_catalog_vendor_cost_records_are_dropped(monkeypatch):
    body = {"objects": [{"type": "ITEM_VARIATION_VENDOR_INFO", "id": "V", "price_money": 99}, {"type": "ITEM", "id": "I", "item_data": {"name": "Tea"}}]}
    Upstream(monkeypatch, lambda r: httpx.Response(200, json=body))
    out = await call("square_search_catalog_objects", body={})
    assert "Tea" in out and "VENDOR_INFO" not in out and '"V"' not in out


@pytest.mark.asyncio
async def test_search_cannot_filter_by_custom_attribute(monkeypatch):
    up = Upstream(monkeypatch, lambda r: httpx.Response(200, json={}))
    out = await call("square_search_catalog_items", body={"custom_attribute_filters": [{"key": "k", "string_filter": "x"}]})
    assert "invalid_argument" in out and len(up) == 0
    out = await call("square_search_catalog_objects", body={"query": {"x": {"custom_attribute_filters": []}}})
    assert "invalid_argument" in out and len(up) == 0


@pytest.mark.asyncio
async def test_dedicated_custom_attribute_tool_returns_values(monkeypatch):
    Upstream(monkeypatch, lambda r: httpx.Response(200, json={"custom_attribute": {"key": "k", "value": "shown"}}))
    assert "shown" in await call("square_retrieve_order_custom_attribute", order_id="O", custom_attribute_key="k")


SECRETS = sorted(N.SECRET_OUT)


@pytest.mark.parametrize("name", SECRETS)
def test_secret_tools_say_so_first(name):
    tool = {t.name: t for t in APP._tool_manager.list_tools()}[name]
    assert tool.description.startswith("Returns a password / secret in plain text")
    assert BY[name]["cls"] in ("restricted_read", "high_risk")


@pytest.mark.asyncio
async def test_secret_only_in_the_secret_tool(monkeypatch):
    body = {"access_token": "AT-1", "refresh_token": "RT-1", "subscription": {"id": "S", "signature_key": "SK-1"}}
    Upstream(monkeypatch, lambda r: httpx.Response(200, json=body))
    assert "AT-1" in await call("square_obtain_token", body={"grant_type": "refresh_token", "client_id": "c", "refresh_token": "r"})
    assert "SK-1" in await call("square_create_webhook_subscription", body={})
    # the ordinary tools of the same family never carry it
    assert "SK-1" not in await call("square_retrieve_webhook_subscription", subscription_id="S")
    assert "SK-1" not in await call("square_update_webhook_subscription", subscription_id="S", body={})
    assert "AT-1" not in await call("square_retrieve_token_status")


@pytest.mark.asyncio
async def test_secret_not_in_error_text(monkeypatch):
    Upstream(monkeypatch, lambda r: httpx.Response(400, json={"errors": [{"code": "BAD", "detail": "bad request"}]}))
    out = await call("square_obtain_token", body={"grant_type": "authorization_code", "client_id": "c", "client_secret": "TOP-SECRET", "code": "CODE-1"})
    assert "bad request" in out and "TOP-SECRET" not in out and "CODE-1" not in out


WRITE = "square_update_customer"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_5xx_on_a_change_is_unknown_and_sent_once(monkeypatch, status):
    up = Upstream(monkeypatch, lambda r: httpx.Response(status, text="oops"))
    out = json.loads(await call(WRITE, customer_id="C", body={}))
    assert "may already have been carried out" in out["error"]["message"] and out["error"]["retryable"] is False
    assert len(up) == 1


@pytest.mark.asyncio
async def test_429_on_a_change_is_not_run_retryable_and_not_resent(monkeypatch):
    up = Upstream(monkeypatch, lambda r: httpx.Response(429, json={"errors": [{"code": "RATE_LIMITED", "detail": "slow"}]}))
    out = json.loads(await call(WRITE, customer_id="C", body={}))
    assert out["error"]["retryable"] is True and out["error"]["message"].startswith("Not carried out") and len(up) == 1


@pytest.mark.asyncio
async def test_4xx_shows_the_real_reason(monkeypatch):
    Upstream(monkeypatch, lambda r: httpx.Response(400, json={"errors": [{"code": "INVALID_VALUE", "detail": "email_address is bad"}]}))
    out = json.loads(await call(WRITE, customer_id="C", body={}))
    assert "email_address is bad" in out["error"]["message"] and out["error"]["retryable"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("resp", [httpx.Response(302, headers={"location": "https://evil.example/"}), httpx.Response(200, text="<html>hi</html>"), httpx.Response(200, content=b"")])
async def test_odd_answers_to_a_change_are_unknown(monkeypatch, resp):
    up = Upstream(monkeypatch, lambda r: resp)
    out = json.loads(await call(WRITE, customer_id="C", body={}))
    assert "may already have been carried out" in out["error"]["message"] and out["error"]["retryable"] is False
    assert len(up) == 1 and all(r.url.host == "connect.squareup.com" for r in up.requests)


@pytest.mark.asyncio
async def test_timeout_on_a_change_is_unknown(monkeypatch):
    def boom(r):
        raise httpx.ReadTimeout("t", request=r)

    Upstream(monkeypatch, boom)
    out = json.loads(await call("square_delete_customer", customer_id="C"))
    assert "may already have been carried out" in out["error"]["message"] and out["error"]["retryable"] is False


@pytest.mark.asyncio
async def test_a_read_post_is_retried_but_a_change_is_not(monkeypatch):
    n = []
    up = Upstream(monkeypatch, lambda r: (n.append(1), httpx.Response(200 if len(n) > 1 else 429, json={"orders": []}))[1])
    await call("square_search_orders_388cd0", body={})
    assert len(up) == 2


@pytest.mark.asyncio
async def test_upload_sends_multipart_with_the_file(monkeypatch):
    up = Upstream(monkeypatch, lambda r: httpx.Response(200, json={"image": {"id": "IMG"}}))
    out = await call("square_create_catalog_image", body={"request": {"idempotency_key": "k", "image": {"type": "IMAGE", "id": "#i"}},
                                                           "file_base64": "aGVsbG8=", "file_name": "a.png", "content_type": "image/png"})
    r = up.requests[0]
    assert "IMG" in out and r.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="request"' in r.content and b'name="image_file"; filename="a.png"' in r.content and b"hello" in r.content
    bad = json.loads(await call("square_create_catalog_image", body={"request": {}, "file_base64": "!!", "file_name": "a", "content_type": "image/png"}))
    assert bad["error"]["code"] == "invalid_argument" and len(up) == 1


def test_annotations_by_class():
    tools = {t.name: t for t in APP._tool_manager.list_tools()}
    for o in OPS:
        a = tools[o["name"]].annotations
        if o["cls"] in ("read", "restricted_read"):
            assert a.readOnlyHint is True and a.destructiveHint is False
        else:
            assert a.readOnlyHint is False
            if o["method"] == "DELETE" or o["cls"] == "high_risk":
                assert a.destructiveHint is True


def test_restricted_reads_say_what_they_return():
    tools = {t.name: t for t in APP._tool_manager.list_tools()}
    assert all("[sensitive data:" in tools[o["name"]].description for o in OPS if o["cls"] == "restricted_read")


def test_no_deprecated_operations():
    assert not [o for o in OPS if o["oid"].startswith(("V1", "Deprecated"))]


@pytest.mark.asyncio
async def test_old_refund_tool_reports_unknown_outcome(monkeypatch):
    from square_mcp.config import Settings
    from square_mcp.server import _gateway_token_var, create_mcp_server

    mcp = create_mcp_server(Settings(auth_mode="gateway"))
    tok = _gateway_token_var.set("t")
    try:
        for resp, retry, text in ((httpx.Response(503, text="x"), False, "may already have been carried out"),
                                  (httpx.Response(302), False, "may already have been carried out"),
                                  (httpx.Response(200, text="<html>"), False, "may already have been carried out"),
                                  (httpx.Response(200, json={}), False, "may already have been carried out"),
                                  (httpx.Response(429, json={"errors": [{"detail": "slow"}]}), True, "Not carried out"),
                                  (httpx.Response(400, json={"errors": [{"detail": "amount too big"}]}), False, "amount too big")):
            up = Upstream(monkeypatch, lambda r, resp=resp: resp)
            res = await mcp.call_tool("square_create_refund", {"payment_id": "P", "amount": 1, "currency": "USD"})
            err = json.loads(res[0][0].text)["error"]
            assert text in err["message"] and err["retryable"] is retry and len(up) == 1, (resp.status_code, err)
    finally:
        _gateway_token_var.reset(tok)


@pytest.mark.asyncio
async def test_a_full_square_page_is_not_cut_and_a_longer_one_says_how_to_continue(monkeypatch):
    Upstream(monkeypatch, lambda r: httpx.Response(200, json={"objects": [{"id": str(i)} for i in range(100)], "cursor": "NEXT"}))
    out = json.loads(await call("square_list_catalog"))
    assert len(out["objects"]) == 100 and out["cursor"] == "NEXT"
    Upstream(monkeypatch, lambda r: httpx.Response(200, json={"objects": [{"id": str(i)} for i in range(130)], "cursor": "NEXT"}))
    out = json.loads(await call("square_search_catalog_objects", body={}))
    note = out["objects"][-1]["_truncated"]
    assert "limit=50" in note and "cursor" in note and out["cursor"] == "NEXT"


def test_cut_answer_keeps_cursor_and_cursor_only_hint():
    import json
    from square_mcp.tools import generated as g
    data = {"items": [{"id": str(i), "note": "x" * 1000} for i in range(60)], "cursor": "NEXTCUR"}
    out = json.loads(g.render(data, frozenset({"cursor"})))
    assert out.get("cursor") == "NEXTCUR" or "NEXTCUR" in json.dumps(out)
    assert "cursor of the answer" in g._more_hint(frozenset({"cursor"}))


def test_search_cannot_filter_by_withheld_attribute_name():
    from square_mcp.tools import generated_notes as n
    assert n._has_key({"query": {"exact_query": {"attribute_name": "custom_attribute_values"}}}, n._NO_FILTER)
    assert n._has_key({"sorted_attribute_query": {"attribute_name": "default_unit_cost"}}, n._NO_FILTER)


def test_withheld_name_check_only_on_attribute_name_and_field():
    from square_mcp.tools import generated_notes as n
    assert n._has_key({"q": {"attribute_name": " Unit_Cost "}}, n._NO_FILTER)
    assert not n._has_key({"q": {"attribute_name": "sku", "attribute_prefix": "unit_cost"}}, n._NO_FILTER)
