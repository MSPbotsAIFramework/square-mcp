import json
from unittest.mock import AsyncMock, call

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from square_mcp.tools.reviewed import register


@pytest.mark.asyncio
async def test_validated_detail():
    client = AsyncMock()
    mcp = FastMCP()
    register(mcp, lambda: client)
    name = "square_get_location"
    args = {"location_id": "team"}
    with pytest.raises(ToolError):
        await mcp.call_tool(name, {"location_id": "../"})
    client.get.assert_not_called()
    expected = {"id": "team", "name": "Label"}
    row = {**expected, "raw": "hidden", "slug": "team"}

    for mismatch in (True, False):
        data = {**row, "id": "other" if mismatch else "team"}
        client.get.side_effect = [{"location": data}]
        result = json.loads((await mcp.call_tool(name, args))[0][0].text)
        assert "error" in result if mismatch else result == expected
        assert client.get.call_args_list == [call("/locations/team")]
        client.get.reset_mock()
