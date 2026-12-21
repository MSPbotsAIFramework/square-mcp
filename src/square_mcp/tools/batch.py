"""Read-only POST lookups, bounded to the connection's existing single-object views."""

from datetime import datetime
import re
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field, StrictStr

from ..api_client import SquareError
from ._common import dumps, run_tool

INVENTORY_STATES = (
    "CUSTOM",
    "IN_STOCK",
    "SOLD",
    "RETURNED_BY_CUSTOMER",
    "RESERVED_FOR_SALE",
    "SOLD_ONLINE",
    "ORDERED_FROM_VENDOR",
    "RECEIVED_FROM_VENDOR",
    "IN_TRANSIT_TO",
    "NONE",
    "WASTE",
    "UNLINKED_RETURN",
    "COMPOSED",
    "DECOMPOSED",
    "SUPPORTED_BY_NEWER_VERSION",
    "IN_TRANSIT",
    "UNTRACKED",
)
ID = Annotated[StrictStr, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
IDs = Annotated[list[ID], Field(min_length=1, max_length=10)]
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)


def require(condition):
    if not condition:
        raise ValueError("Inconsistent result")


def timestamp(value):
    require(type(value) is str and re.fullmatch(r"[0-9TZ.:+-]{10,40}", value))
    require(datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None)
    return value


def collection(payload, key, maximum=100):
    require(type(payload) is dict and not payload.get("errors") and not payload.get("cursor"))
    rows = payload[key]
    require(type(rows) is list and len(rows) <= maximum)
    return rows


def extract(kind, data, ids, location):
    result = {}
    for row in data:
        if kind == "counts":
            item, state = row["catalog_object_id"], row["state"]
            require(item in ids and row["location_id"] == location)
            require(state in INVENTORY_STATES)
            quantity = row["quantity"]
            require(type(quantity) is str and re.fullmatch(r"-?[0-9]{1,24}(?:[.][0-9]{1,12})?", quantity))
            key = (item, state)
            fields = ("catalog_object_id", "location_id", "state", "quantity")
        else:
            key = row["id"]
            require(key in ids)
            timestamp(row["updated_at"])
            if kind == "orders":
                require(row["location_id"] == location)
                require(row["state"] in ("OPEN", "COMPLETED", "CANCELED", "DRAFT"))
                timestamp(row["created_at"])
                fields = ("id", "location_id", "state", "created_at", "updated_at")
            else:
                require(row["type"] == "ITEM" and row.get("is_deleted", False) is False)
                name = row["item_data"]["name"]
                require(type(name) is str and 0 < len(name) <= 512 and name.isprintable())
                fields = ("id", "type", "updated_at")
        require(key not in result)
        result[key] = {field: row[field] for field in fields}
        if kind == "objects":
            result[key]["name"] = name
    return result


async def lookup(client, kind, ids, location=None):
    if len(set(ids)) != len(ids):
        raise SquareError(400, "invalid_argument", "Use distinct IDs.", False)
    try:
        visible = {}
        for key in ids:
            if kind == "counts":
                detail = await client.get("/inventory/" + key, params={"location_ids": location})
                rows = collection(detail, kind)
            else:
                prefix, field = ("/orders/", "order") if kind == "orders" else ("/catalog/object/", "object")
                detail = await client.get(prefix + key)
                require(not detail.get("errors"))
                rows = [detail[field]]
            visible.update(extract(kind, rows, [key], location))
        if kind == "orders":
            path, body = "/orders/batch-retrieve", {"order_ids": ids, "location_id": location}
        elif kind == "counts":
            path = "/inventory/counts/batch-retrieve"
            body = {"catalog_object_ids": ids, "location_ids": [location]}
        else:
            path, body = "/catalog/batch-retrieve", {"object_ids": ids}
        response = await client.post(path, json_body=body)
        actual = extract(kind, collection(response, kind), ids, location)
        require(actual == visible)
        return dumps({kind: list(visible.values())})
    except SquareError as exc:
        code = "authentication_error" if exc.status_code in (401, 403) else "upstream_error"
        raise SquareError(exc.status_code, code, "Batch lookup failed.", False) from None
    except Exception:
        raise SquareError(502, "upstream_error", "Cannot verify the complete batch.", False) from None


def register(mcp, client_factory):
    def read(category):
        return mcp.tool(annotations=READ, meta={"category": category, "tags": [category, "batch"]})

    @read("catalog")
    async def square_batch_catalog_items(object_ids: IDs) -> str:
        """Check names and update times for 1–10 visible catalog items, excluding variations and prices."""
        return await run_tool(client_factory, lambda client: lookup(client, "objects", object_ids))

    @read("inventory")
    async def square_batch_inventory_counts(catalog_object_ids: IDs, location_id: ID) -> str:
        """Check stock quantities by state for 1–10 variations at one location. Rejects partial pages."""
        return await run_tool(client_factory, lambda client: lookup(client, "counts", catalog_object_ids, location_id))

    @read("orders")
    async def square_batch_order_statuses(order_ids: IDs, location_id: ID) -> str:
        """Check states and timestamps for 1–10 visible orders at one location, excluding payment data."""
        return await run_tool(client_factory, lambda client: lookup(client, "orders", order_ids, location_id))
