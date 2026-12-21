from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,192}$")]
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
from ..api_client import SquareError
from ._common import dumps, run_tool


def register(mcp, client_factory):
    @mcp.tool(
        annotations=READ,
        meta={
            "category": "locations",
            "tags": ["square", "locations"],
            "requiresExplicitGrant": False,
        },
    )
    async def square_get_location(location_id: Identifier) -> str:
        """Read one location summary matching the requested id."""

        async def action(client):
            try:
                data = await client.get(f"/locations/{location_id}")
                row = data.get("location") if isinstance(data, dict) else None
                if not isinstance(row, dict) or row.get("id") != location_id:
                    raise ValueError
            except (SquareError, ValueError):
                raise SquareError(502, "upstream_error", "Invalid location", False) from None
            summary = {
                k: row[k] for k in "id name timezone status".split() if type(row.get(k)) is str
            }
            return dumps(summary)

        return await run_tool(client_factory, action)
