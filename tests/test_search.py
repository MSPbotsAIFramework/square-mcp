import json
from unittest.mock import AsyncMock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
import pytest

from square_mcp.tools.batch import register


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prefix", "text"])
@pytest.mark.parametrize("case", ["ok", "empty", "mismatch", "unseen", "bad", "cursor", "repeat",
                                  "changed", "private", "error", "duplicate", "page", "end"])
async def test_catalog_query(kind, case):
    mcp = FastMCP()
    client = AsyncMock()
    register(mcp, lambda: client)
    secret = "SYNTHETIC_PRIVATE_CANARY"
    tool = "square_find_item_" + kind
    args = {kind: "bo" if kind == "prefix" else "oo"}
    field = "objects" if kind == "prefix" else "items"
    approved = dict(id="A", type="ITEM", updated_at="2025-01-01T00:00:00Z")
    obj = dict(approved, item_data={"name": "Book", "sku": secret}, private=secret)
    client.get.return_value = {"objects": [obj], "cursor": secret}
    reply = {field: [obj.copy()], "related_objects": [{"name": secret}]}
    if case == "empty":
        args[kind] = "unknown"
    if case == "mismatch":
        reply[field][0]["item_data"] = {"name": secret}
    if case == "unseen":
        reply[field][0]["id"] = secret
    if case == "changed":
        reply[field][0]["updated_at"] = "2026-01-01T00:00:00Z"
    if case == "duplicate":
        reply[field].append(obj)
    if case == "private":
        reply[field][0]["item_data"] = {"name": {"email": secret}}
    if case == "error":
        reply["errors"] = [{"detail": secret}]
    if case == "bad":
        args["page"] = True
        with pytest.raises(ToolError):
            await mcp.call_tool(tool, args)
        client.get.assert_not_called()
        return
    if case in ("cursor", "page", "end", "repeat"):
        first = {"cursor": "../" if case == "cursor" else "abc"}
        args["page"] = 2 if case == "repeat" else 1
        client.post.side_effect = [first if case != "end" else {}, first if case == "repeat" else reply]
    else:
        client.post.return_value = reply
    raw = (await mcp.call_tool(tool, args))[0][0].text
    assert secret not in raw
    result = json.loads(raw)
    if case in ("cursor", "private", "duplicate", "error", "repeat"):
        assert "error" in result
    elif case in ("page", "ok"):
        assert result["items"] == [dict(approved, name="Book")]
        expected = "/catalog/search" if kind == "prefix" else "/catalog/search-catalog-items"
        assert client.post.call_args.args == (expected,)
        if case == "page":
            assert client.post.call_args.kwargs["json_body"]["cursor"] == "abc"
    else:
        assert result["items"] == []
    if case == "empty":
        client.post.assert_not_called()
