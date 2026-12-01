import asyncio
import json
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify(cost, profit, fees):
    params = StdioServerParameters(command=sys.executable, args=["-m","backend.app.agent.mcp_server"])
    async with asyncio.timeout(8), stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool("check_fee_recovery",
                          {"operator_cost":cost,"minimum_profit":profit,"service_fees":fees})
            if result.isError:
                raise ValueError("MCP_CHECK_FAILED")
            return json.loads(result.content[0].text)
