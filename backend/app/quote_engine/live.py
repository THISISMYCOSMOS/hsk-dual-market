"""Two read-only batch round trips, including identity checks, inside one quote window."""

import asyncio
import os
import re
import httpx
from eth_abi import encode, decode
from eth_utils import keccak
from ..schemas.orders import WHSK, USDT
from ..monitoring.chain import POOL

QUOTER = "0x603f70466fddbe3f238220b9a74fff419a2bbfdd"
FACTORY = "0x972ca9d1662f5e029cd18327d29026532e84c742"


async def pinned_quote(client, selling, qty):
    async def batch(calls):
        body = [
            dict(jsonrpc="2.0", id=i, method=m, params=p)
            for i, (m, p) in enumerate(calls)
        ]
        response = await client.post(
            os.getenv("HSK_MAINNET_RPC", "https://mainnet.hsk.xyz"), json=body
        )
        response.raise_for_status()
        rows = response.json()
        by_id = {r["id"]: r["result"] for r in rows}
        if len(rows) != len(calls) or set(by_id) != set(range(len(calls))):
            raise ValueError("INCOMPLETE_QUOTE")
        return [by_id[i] for i in range(len(calls))]

    async with asyncio.timeout(1.5):
        chain, head = await batch(
            [("eth_chainId", []), ("eth_getBlockByNumber", ["latest", False])]
        )
        if int(chain, 16) != 177 or not re.fullmatch(
            r"0x[0-9a-fA-F]{64}", head["hash"]
        ):
            raise ValueError("CHAIN_MISMATCH")

        def call(address, signature, types=(), values=()):
            data = "0x" + (keccak(text=signature)[:4] + encode(types, values)).hex()
            return "eth_call", [
                {"to": address, "data": data},
                {"blockHash": head["hash"], "requireCanonical": True},
            ]

        abi_tuple = "(address,address,uint256,uint24,uint160)"
        tokens = (WHSK, USDT) if selling else (USDT, WHSK)
        method = "quoteExactInputSingle" if selling else "quoteExactOutputSingle"
        cash, factory, pool, whsk_dec, usdt_dec = await batch(
            [
                call(
                    QUOTER,
                    method + "(" + abi_tuple + ")",
                    [abi_tuple],
                    [(*tokens, qty, 3000, 0)],
                ),
                call(QUOTER, "factory()"),
                call(
                    FACTORY,
                    "getPool(address,address,uint24)",
                    ["address", "address", "uint24"],
                    [WHSK, USDT, 3000],
                ),
                call(WHSK, "decimals()"),
                call(USDT, "decimals()"),
            ]
        )
        output, price, _, _ = decode(
            ["uint256", "uint160", "uint32", "uint256"], bytes.fromhex(cash[2:])
        )
        if (
            int(factory, 16) != int(FACTORY, 16)
            or int(pool, 16) != int(POOL, 16)
            or int(whsk_dec, 16) != 18
            or int(usdt_dec, 16) != 6
            or output <= 0
            or not 4295128740
            < price
            < 1461446703485210103287273052203988822378723970341
        ):
            raise ValueError("MARKET_MISMATCH")
        return output, head
