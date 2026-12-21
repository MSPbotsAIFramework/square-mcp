import json
from unittest.mock import AsyncMock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
import pytest

from square_mcp.api_client import SquareError
from square_mcp.tools.batch import register


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [
    "ok", "unsafe", "duplicate", "too_many", "bad_id", "error", "mixed", "partial",
    "wrong_first", "wrong_last", "duplicate_row", "cursor", "changed", "mismatch", "nested",
])
@pytest.mark.parametrize("tool,key,items,path", [
    ("catalog_items", "object_ids", "objects", "/catalog/batch-retrieve"),
    ("order_statuses", "order_ids", "orders", "/orders/batch-retrieve"),
    ("inventory_counts", "catalog_object_ids", "counts", "/inventory/counts/batch-retrieve"),
])
async def test_batch(tool, key, items, path, case):
    client = AsyncMock()
    mcp = FastMCP()
    register(mcp, lambda: client)
    tool = "square_batch_" + tool
    canary = "SYNTHETIC_PRIVATE_CANARY"
    stamp = "2025-01-01T00:00:00Z"
    ids = ["A", "B"]
    args = {key: ids}
    body = {key: ids}
    rows = []
    if items != "objects":
        args["location_id"] = "L"
        if items == "counts":
            body["location_ids"] = ["L"]
        else:
            body["location_id"] = "L"
    for item in ids:
        if items == "objects":
            obj = dict(id=item, type="ITEM", item_data={"name": "Book", "price": canary}, updated_at=stamp)
        elif items == "orders":
            obj = dict(id=item, location_id="L", state="OPEN", created_at=stamp, updated_at=stamp)
        else:
            obj = dict(catalog_object_id=item, location_id="L", state="IN_STOCK", quantity="3.2")
        rows.append(dict(obj, private=canary))
    id_field = "catalog_object_id" if items == "counts" else "id"
    if case == "wrong_first":
        rows[0][id_field] = "B"
    client.get.side_effect = [{items: [r]} if items == "counts" else {items[:-1]: r} for r in rows]
    result = {items: list(reversed(json.loads(json.dumps(rows))))}
    changed = result[items][0]
    if case == "mixed":
        result["errors"] = [{"detail": canary}]
    if case == "partial":
        result[items].pop()
    if case == "duplicate_row":
        result[items].append(changed)
    if case == "wrong_last":
        changed[id_field] = "C"
    if case == "cursor":
        result["cursor"] = canary
    if case == "changed":
        changed["quantity" if items == "counts" else "updated_at"] = "7" if items == "counts" else "2025-03-01T00:00:00Z"
    if case == "mismatch":
        changed.update(location_id="Z", is_deleted=True)
    if case == "nested":
        changed.update(quantity={}, state={}, item_data={"name": {"detail": canary}})
    if case == "error":
        client.post.side_effect = SquareError(403, canary, canary, False)
    client.post.return_value = result
    if case in ("unsafe", "bad_id", "too_many"):
        args[key] = {"unsafe": ["../A"], "bad_id": [True], "too_many": ["X"] * 11}[case]
        with pytest.raises(ToolError):
            await mcp.call_tool(tool, args)
        client.get.assert_not_called()
        client.post.assert_not_called()
        return
    if case == "duplicate":
        args[key] = ["A", "A"]
    raw = (await mcp.call_tool(tool, args))[0][0].text
    assert canary not in raw
    if case == "ok":
        assert [row[id_field] for row in json.loads(raw)[items]] == ids
    else:
        assert "error" in json.loads(raw)
    if case in ("duplicate", "wrong_first"):
        client.post.assert_not_called()
    else:
        client.post.assert_awaited_once_with(path, json_body=body)
