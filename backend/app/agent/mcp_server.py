"""Private stdio only. Tools have no network, wallet, order-book or execution access."""
from mcp.server.fastmcp import FastMCP
from ..economics.fees import required_revenue

server = FastMCP("HSK settlement economics")


@server.tool()
def check_fee_recovery(operator_cost: int, minimum_profit: int, service_fees: list[int]) -> dict:
    """Verify integer settlement-token fee revenue against operator policy."""
    required = required_revenue(operator_cost, minimum_profit)
    if not 1 <= len(service_fees) <= 9 or any(f < 0 for f in service_fees):
        raise ValueError("INVALID_FEES")
    revenue = sum(service_fees)
    return {"covered": revenue >= required, "revenue": str(revenue), "required": str(required)}


if __name__ == "__main__":
    server.run(transport="stdio")
