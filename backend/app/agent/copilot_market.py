"""Read-only market tools for Copilot. Values are computed from one verified network."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import os
import re
from threading import Lock
import time

from eth_utils import keccak

from ..blockchain.rpc import A, CONFIG, RPC
from ..market_data.exchange import PAIR_PAGE, hashkey_global_book
from ..market_data.provider import MarketData
from ..market_data.swaps import HASH, RPC_FAILURES, WINDOWS, SwapActivity


POOL, BASE, CASH = A["pool"], A["WHSK"], A["USDT"]
CHAIN_ID = CONFIG["chain_id"]
EXPLORER = CONFIG["explorer"]
QUANTITY = re.compile(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,18})?\Z")
STALE_AFTER = 300
# Verified explorer source mints msg.value and burns/transfers the same amount.
WRAPPER_CODE_HASH = "968d189152325d9e84cbda0dcd6140f0bc8f182dd67e9c226a1089089a6ecdc5"


def number(value):
    """Keep observed decimal quantities as strings across JSON boundaries."""
    s = format(value, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def rounded(value, digits):
    # Fixed decimal output keeps formatting deterministic and avoids opaque floats.
    return number(Decimal(format(value, f".{digits}f")))


def units(raw, decimals):
    with localcontext() as ctx:
        ctx.prec = 90
        return Decimal(raw) / 10**decimals


def spot_price(pool, ratio):
    """Convert raw token1/token0 to USDT per WHSK in both token orders."""
    with localcontext() as ctx:
        ctx.prec = 90
        if pool["token0"] == CASH:
            ratio = 1 / ratio
        return ratio * (Decimal(10) ** (pool["token_decimals"][BASE] - pool["token_decimals"][CASH]))


def sqrt_price(pool):
    mark = int(pool["sqrt_price_x96"])
    if not 0 < mark < 2**160:
        raise ValueError("invalid sqrt price")
    with localcontext() as ctx:
        ctx.prec = 90
        return spot_price(pool, Decimal(mark**2) / 2**192)


def utc_at(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def evidence(block=None, observed=None, status="UNAVAILABLE"):
    return {
        "network": "HashKey Chain Mainnet", "chainId": CHAIN_ID, "pool": POOL,
        "block": str(block) if block is not None else None,
        "observedAt": observed, "fetchedAt": int(time.time()), "status": status,
        "explorer": EXPLORER,
        "poolExplorer": f"{EXPLORER}/address/{POOL}",
        "blockExplorer": f"{EXPLORER}/block/{block}" if block is not None else None,
    }


def unavailable(message, *, source=None, facts=None):
    source = deepcopy(source) if source else evidence()
    source["status"] = "UNAVAILABLE"
    return {"state": "NOT_AVAILABLE", "facts": facts or {}, "source": source, "message": message, "data": {}}


def observed(row, block=None, block_hash=None):
    if (
        row.get("chain_id") != CHAIN_ID or row.get("evidence") != "OBSERVED_MAINNET"
        or row.get("error") or not HASH.fullmatch(row.get("block_hash", "") or "")
        or block is not None and row.get("block_number") != block
        or block_hash is not None and row.get("block_hash") != block_hash
    ):
        raise ValueError("unverified market observation")
    return row["data"]


def default_provider():
    mode = os.environ.get("MARKET_DATA_MODE", "MAINNET").upper().replace("-", "_")
    if mode not in {"MAINNET", "LIVE", "READ_ONLY", "MAINNET_READ_ONLY"}:
        raise ValueError("mainnet market reads disabled")
    url = os.environ.get("HSK_MAINNET_RPC_URL") or os.environ.get("HSK_MAINNET_RPC")
    timeout = float(os.environ.get("RPC_TIMEOUT_SECONDS", "3"))
    if not 0 < timeout <= 30:
        raise ValueError("invalid RPC timeout")
    return MarketData(RPC(url, timeout=timeout, attempts=1))


def quantities_raw(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 6:
        raise ValueError("expected 1–6 trade quantities")
    quantities = []
    for item in values:
        if not isinstance(item, str) or not QUANTITY.fullmatch(item) or Decimal(item) <= 0:
            raise ValueError("invalid trade quantity")
        quantity = number(Decimal(item))
        if quantity not in quantities:
            quantities.append(quantity)
    return tuple(quantities)


class MarketTools:
    """Cache by validated tool arguments and never substitute execution-network data."""

    def __init__(self, provider_factory=None, *, ttl=None, activity=None, exchange_price=hashkey_global_book):
        self.provider_factory = provider_factory or default_provider
        self.ttl = float(os.environ.get("MARKET_CACHE_TTL_SECONDS", "5")) if ttl is None else ttl
        if not 0 <= self.ttl <= 300:
            raise ValueError("invalid market cache TTL")
        self._activity = activity or SwapActivity()
        self._exchange_price = exchange_price
        self._cache = OrderedDict()
        self._cache_lock = Lock()
        self._locks = {}

    def call(self, name, arguments=None):
        arguments = arguments if arguments is not None else {}
        if not isinstance(arguments, dict) or type(arguments.get("refresh", False)) is not bool:
            return unavailable("Invalid market tool arguments.")
        refresh = arguments.get("refresh", False)
        try:
            if name == "get_pool_state" and set(arguments) <= {"refresh"}:
                return self._pool(refresh)
            if name == "get_pool_activity" and set(arguments) <= {"hours", "refresh"}:
                hours = arguments.get("hours", 24)
                if type(hours) is not int or hours not in WINDOWS:
                    raise ValueError("invalid activity window")
                return self._cached(("activity", hours), lambda: self._swaps(hours, refresh), 45, refresh)
            if name in {"get_price_impact", "analyze_pool_risk"} and set(arguments) <= {"side", "quantities", "refresh"}:
                side = arguments.get("side", "SELL")
                if side not in ("BUY", "SELL"):
                    raise ValueError("invalid trade side")
                quantities = quantities_raw(arguments.get("quantities", ["1000"] if name == "analyze_pool_risk" else []))
                if name == "analyze_pool_risk":
                    return self._risk(side, quantities, refresh)
                return self._prices(side, quantities, refresh)
            if name == "get_pool_twap" and set(arguments) <= {"minutes", "refresh"}:
                minutes = arguments.get("minutes", 30)
                if type(minutes) is not int or minutes not in (5, 30, 60, 1440):
                    raise ValueError("invalid TWAP period")
                return self._cached(("twap", minutes), lambda: self._twap(minutes, refresh), self.ttl, refresh)
            if name == "get_market_price_gap" and set(arguments) <= {"refresh"}:
                return self._price_gap(refresh)
        except (*RPC_FAILURES, ArithmeticError):
            return unavailable("Invalid or unavailable market tool input.")
        return unavailable("Unsupported market tool.")

    def _lookup(self, key):
        with self._cache_lock:
            previous = self._cache.get(key)
            if previous:
                self._cache.move_to_end(key)
            return previous

    @contextmanager
    def _lease(self, key):
        with self._cache_lock:
            lock, refs = self._locks.get(key, (Lock(), 0))
            self._locks[key] = (lock, refs + 1)
        acquired = lock.acquire(timeout=8 if key == ("pool",) else 1)
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()
            with self._cache_lock:
                lock, refs = self._locks[key]
                if refs == 1:
                    del self._locks[key]
                else:
                    self._locks[key] = (lock, refs - 1)

    def _cached(self, key, read, ttl, refresh):
        requested = time.monotonic()
        with self._lease(key) as acquired:
            previous = self._lookup(key)
            if not acquired:
                return self._last_known(previous, "A new market observation is still in progress.")
            if previous and (previous[0] >= requested or not refresh and requested - previous[0] <= ttl):
                result = deepcopy(previous[1])
                source = result["source"]
                now = int(time.time())
                external = source.get("external")
                expired = (
                    now - source["observedAt"] > STALE_AFTER
                    or external is not None and now - external["observedAt"] > 60
                )
                if result["state"] != "AVAILABLE" or not expired:
                    if source["status"] == "LIVE":
                        source["status"] = "CACHED"
                    return result
            try:
                result = read()
            except (*RPC_FAILURES, ArithmeticError):
                result = unavailable("The HashKey Chain RPC could not verify the requested data.")
            if result["state"] == "NOT_AVAILABLE" and previous and previous[1]["state"] == "AVAILABLE":
                return self._last_known(previous, result["message"])
            if result["state"] not in {"NOT_AVAILABLE", "PARTIAL"}:
                with self._cache_lock:
                    self._cache[key] = (time.monotonic(), deepcopy(result))
                    self._cache.move_to_end(key)
                    if len(self._cache) > 128:
                        self._cache.popitem(last=False)
            return result

    @staticmethod
    def _last_known(previous, message):
        if previous:
            result = deepcopy(previous[1])
            result.update(state="STALE", message=message + " Values are from the last verified observation.")
            result["source"]["status"] = "STALE"
            return result
        return unavailable(message)

    def _pool(self, refresh):
        return self._cached(("pool",), self._snapshot, self.ttl, refresh)

    def _snapshot(self):
        response = self.provider_factory().get_pool_state(POOL, include_tokens=True)
        pool = observed(response)
        block, timestamp = response["block_number"], pool["block_timestamp"]
        if (
            pool["pool"] != POOL or {pool["token0"], pool["token1"]} != {BASE, CASH}
            or type(block) is not int or block < 0
            or not 0 < timestamp <= int(time.time()) + 60
            or not 0 <= pool["fee"] < 10**6
            or not 0 <= int(pool["active_liquidity"]) < 2**128
            or any(type(pool["token_decimals"].get(token)) is not int or not 0 <= pool["token_decimals"][token] <= 36 for token in (BASE, CASH))
        ):
            raise ValueError("unexpected pool state")
        source = evidence(block, timestamp, "LIVE")
        spot = sqrt_price(pool)
        fee = units(pool["fee"], 6)
        token0, token1 = pool["token0"], pool["token1"]
        symbols = {BASE: "WHSK", CASH: "USDT"}
        balances = {
            token: number(units(pool[key], pool["token_decimals"][token]))
            for token, key in ((token0, "token0_balance"), (token1, "token1_balance"))
        }
        facts = {
            "Pair": "WHSK / USDT",
            "Spot price": f"{rounded(spot, 12)} USDT per WHSK",
            "Pool fee": number(fee * 100) + "%",
            "Active liquidity (L)": pool["active_liquidity"],
            "Pool WHSK balance": balances[BASE] + " WHSK",
            "Pool USDT balance": balances[CASH] + " USDT",
            "Token order": f"{symbols[token0]} ({pool['token_decimals'][token0]}) / {symbols[token1]} ({pool['token_decimals'][token1]})",
        }
        latest = source["fetchedAt"] - timestamp <= STALE_AFTER
        if not latest:
            source["status"] = "STALE"
        return {
            "state": "AVAILABLE" if latest else "STALE", "facts": facts, "source": source,
            "message": (
                "Balances show tokens held by the pool. Active liquidity uses the pool's internal L units."
                if latest else "The RPC returned a stale block. These figures describe only that block."
            ),
            "data": {
                **pool, "spot_price": number(spot), "fee_rate": number(fee), "balances": balances,
                "block_number": block, "block_hash": response["block_hash"],
                "fetched_at": source["fetchedAt"], "data_source": source["network"], "chain_id": CHAIN_ID,
            },
        }

    def _swaps(self, hours, refresh):
        snapshot = self._pool(refresh)
        if snapshot["state"] != "AVAILABLE":
            return unavailable("A current verified pool snapshot is required for swap coverage.", source=snapshot["source"])
        pool = snapshot["data"]
        source = evidence(pool["block_number"], pool["block_timestamp"], "LIVE")
        source["anchorStatus"] = snapshot["source"]["status"]
        provider = self.provider_factory()
        coverage = self._activity.read(
            provider.rpc, hours, head=pool["block_number"], head_timestamp=pool["block_timestamp"],
            head_hash=pool["block_hash"], token0=pool["token0"],
        )
        if coverage.covered_end is None:
            return unavailable("No swap block range could be verified.", source=source)
        buys = [event for event in coverage.swaps if event.whsk < 0 < event.cash]
        sells = [event for event in coverage.swaps if event.cash < 0 < event.whsk]
        cash_decimals = pool["token_decimals"][CASH]
        buy_raw = sum(abs(event.cash) for event in buys)
        sell_raw = sum(abs(event.cash) for event in sells)
        total_raw = sum(abs(event.cash) for event in coverage.swaps)
        classified_raw = buy_raw + sell_raw
        buy_cash, sell_cash, total_cash = (units(raw, cash_decimals) for raw in (buy_raw, sell_raw, total_raw))
        observed_label = "" if coverage.complete else "Observed "
        facts = {
            "Analysis window": f"{hours} hours",
            "Window start (UTC)": utc_at(coverage.requested_at),
            "Window end (UTC)": utc_at(pool["block_timestamp"]),
            "Requested blocks": f"{coverage.start}–{coverage.end}",
            "Verified blocks": f"{coverage.start}–{coverage.covered_end}",
            "Coverage": "Complete" if coverage.complete else "Partial",
            f"{observed_label}Swaps": str(len(coverage.swaps)),
            f"{observed_label}WHSK buys": str(len(buys)),
            f"{observed_label}WHSK sells": str(len(sells)),
            f"{observed_label}Buy turnover": f"{number(buy_cash)} USDT",
            f"{observed_label}Sell turnover": f"{number(sell_cash)} USDT",
            f"{observed_label}Total turnover": f"{number(total_cash)} USDT",
        }
        if len(buys) + len(sells) != len(coverage.swaps):
            facts["Unclassified swaps"] = str(len(coverage.swaps) - len(buys) - len(sells))
            facts["Unclassified turnover"] = f"{number(units(total_raw - classified_raw, cash_decimals))} USDT"
        if classified_raw:
            facts["Buy share of classified turnover"] = rounded(100 * Decimal(buy_raw) / classified_raw, 4) + "%"
            facts["Sell share of classified turnover"] = rounded(100 * Decimal(sell_raw) / classified_raw, 4) + "%"
        last_swap_age = None
        if coverage.last_swap_at is not None:
            last_swap_age = pool["block_timestamp"] - coverage.last_swap_at
            facts["Last observed swap (UTC)"] = utc_at(coverage.last_swap_at)
            facts["Seconds since last observed swap"] = str(last_swap_age)
        elif coverage.complete:
            facts["Last observed swap"] = "No swap in this window"
        note = "Buy and sell turnover describe swaps in this pool during the verified interval."
        if not coverage.complete:
            note = "Coverage is partial, so amounts cover only the listed verified block range. " + note
        return {
            "state": "AVAILABLE" if coverage.complete else "PARTIAL", "facts": facts, "source": source, "message": note,
            "data": {
                "hours": hours, "complete": coverage.complete, "start_block": coverage.start,
                "end_block": coverage.end, "covered_end_block": coverage.covered_end,
                "requested_at": coverage.requested_at, "end_timestamp": pool["block_timestamp"],
                "swaps": len(coverage.swaps), "buys": len(buys), "sells": len(sells),
                "buy_turnover_usdt": number(buy_cash), "sell_turnover_usdt": number(sell_cash),
                "total_turnover_usdt": number(total_cash), "last_swap_at": coverage.last_swap_at, "last_swap_age": last_swap_age,
            },
        }

    def _prices(self, side, quantities, refresh):
        return self._cached(("impact", side, quantities), lambda: self._impact(side, quantities, refresh), self.ttl, refresh)

    def _impact(self, side, quantities, refresh):
        snapshot = self._pool(refresh)
        if snapshot["state"] != "AVAILABLE":
            return unavailable("A current verified pool snapshot is required for a mainnet quote.", source=snapshot["source"])
        pool = snapshot["data"]
        provider = self.provider_factory()
        source = evidence(pool["block_number"], pool["block_timestamp"], "LIVE")
        source["anchorStatus"] = snapshot["source"]["status"]
        with ThreadPoolExecutor(max_workers=5) as workers:
            futures = [workers.submit(self._quote, provider, side, quantity, pool) for quantity in quantities]
            gas_price_job = workers.submit(self._gas_price, provider.rpc)
            quotes = [future.result() for future in futures]
            gas_price = gas_price_job.result()
        available = [row for row in quotes if row is not None]
        facts = {
            "Direction": side,
            "Reference spot price": snapshot["facts"]["Spot price"],
            "Pool fee": snapshot["facts"]["Pool fee"],
        }
        for quantity, quote in zip(quantities, quotes):
            label = quantity + " WHSK"
            if quote is None:
                facts[label] = "Verified quote unavailable"
                continue
            action = "estimated receive" if side == "SELL" else "estimated pay"
            facts[f"{label} · {action}"] = quote["cash_usdt"] + " USDT"
            facts[f"{label} · average price"] = quote["average_price"] + " USDT per WHSK"
            facts[f"{label} · deviation incl. fee"] = quote["fee_included_deviation_pct"] + "%"
            facts[f"{label} · estimated impact excl. fee"] = quote["estimated_price_impact_pct"] + "%"
            facts[f"{label} · Quoter gas estimate"] = quote["gas_units"] + " gas units"
            if gas_price is not None:
                gas_cost = number(units(int(quote["gas_units"]) * gas_price, 18))
                quote["estimated_l2_gas_hsk"] = gas_cost
                facts[f"{label} · estimated L2 gas cost"] = gas_cost + " HSK"
        if not available:
            return unavailable("No verified HSKSwap Quoter result was available for those trade sizes.", source=source, facts=facts)
        return {
            "state": "AVAILABLE" if len(available) == len(quotes) else "PARTIAL", "facts": facts, "source": source,
            "message": "Mainnet Quoter amounts include the swap fee. L2 cost estimates multiply Quoter gas units by the current suggested gas price. Fee-adjusted impact is approximate. Gas estimates exclude L1 data, approval and settlement costs.",
            "data": {"side": side, "quantities": list(quantities), "quotes": available},
        }

    @staticmethod
    def _gas_price(rpc):
        try:
            value = int(rpc.one("eth_gasPrice", []), 16)
            return value if 0 < value < 2**256 else None
        except RPC_FAILURES:
            return None

    @staticmethod
    def _quote(provider, side, quantity, pool):
        try:
            selling = side == "SELL"
            token_in, token_out = (BASE, CASH) if selling else (CASH, BASE)
            method = provider.get_dex_quote_exact_in if selling else provider.get_dex_quote_exact_out
            base_decimals, cash_decimals = pool["token_decimals"][BASE], pool["token_decimals"][CASH]
            with localcontext() as ctx:
                ctx.prec = 90
                base_raw = Decimal(quantity) * 10**base_decimals
                if base_raw != base_raw.to_integral_value():
                    return None
                row = observed(method(token_in, token_out, int(base_raw), pool["block_number"]),
                               pool["block_number"], pool["block_hash"])
                if (
                    row["pool"] != POOL or (row["token_in"], row["token_out"]) != (token_in, token_out)
                    or row["fee"] != pool["fee"] or int(row["amount_in" if selling else "amount_out"]) != base_raw
                    or int(row["quoter_gas"]) < 0
                ):
                    raise ValueError("unexpected quote")
                cash = units(row["amount_out" if selling else "amount_in"], cash_decimals)
                if cash <= 0:
                    return None
                avg = cash / Decimal(quantity)
                spot = Decimal(pool["spot_price"])
                multiplier = 1 - Decimal(pool["fee_rate"])
                ex_fee = avg / multiplier if selling else avg * multiplier
                direction = -1 if selling else 1
                impact = direction * 100 * (ex_fee / spot - 1)
                return {
                    "quantity": quantity, "cash_usdt": number(cash), "average_price": rounded(avg, 12),
                    "fee_included_deviation_pct": rounded(direction * 100 * (avg / spot - 1), 6),
                    "estimated_price_impact_pct": rounded(impact, 6),
                    "estimated_price_impact_pct_raw": number(impact),
                    "gas_units": str(row["quoter_gas"]),
                }
        except (*RPC_FAILURES, ArithmeticError):
            return None

    def _twap(self, minutes, refresh):
        snapshot = self._pool(refresh)
        if snapshot["state"] != "AVAILABLE":
            return unavailable("A current verified pool snapshot is required for TWAP.", source=snapshot["source"])
        pool = snapshot["data"]
        source = evidence(pool["block_number"], pool["block_timestamp"], "LIVE")
        source["anchorStatus"] = snapshot["source"]["status"]
        try:
            row = observed(
                self.provider_factory().get_pool_twap(minutes * 60, pool["block_number"]),
                pool["block_number"], pool["block_hash"],
            )
        except RPC_FAILURES:
            return unavailable("The HSKSwap oracle did not provide a verified observation for the requested period.", source=source)
        with localcontext() as ctx:
            ctx.prec = 90
            twap = rounded(spot_price(pool, Decimal("1.0001") ** row["mean_tick"]), 12)
        return {
            "state": "AVAILABLE", "source": source,
            "facts": {"Oracle window": f"{minutes} minutes", "TWAP": f"{twap} USDT per WHSK", "Spot price": snapshot["facts"]["Spot price"]},
            "data": {"minutes": minutes, "twap": twap, "mean_tick": row["mean_tick"]},
            "message": "The pool oracle computes a mean tick over the selected interval. Similar spot and TWAP readings can reflect infrequent trading.",
        }

    def _price_gap(self, refresh):
        return self._cached(("gap",), lambda: self._external_gap(refresh), self.ttl, refresh)

    def _external_gap(self, refresh):
        snapshot = self._pool(refresh)
        if snapshot["state"] != "AVAILABLE":
            return unavailable("A current verified pool observation is required for external price comparison.", source=snapshot["source"])
        pool = snapshot["data"]
        source = evidence(pool["block_number"], pool["block_timestamp"], "LIVE")
        source["anchorStatus"] = snapshot["source"]["status"]
        if pool["token_decimals"][BASE] != 18:
            return unavailable("WHSK decimals do not match the verified wrapping contract.", source=source)

        provider = self.provider_factory()
        rpc = provider.rpc
        block = pool["block_number"]
        with ThreadPoolExecutor(max_workers=2) as workers:
            code_job = workers.submit(rpc.one, "eth_getCode", [BASE, hex(block)])
            price_job = workers.submit(self._exchange_price)
            code, (bid, ask, observed_at) = code_job.result(), price_job.result()
        if (
            not code.startswith("0x") or keccak(bytes.fromhex(code[2:])).hex() != WRAPPER_CODE_HASH
            or rpc.block(block)["hash"] != pool["block_hash"]
        ):
            return unavailable("The WHSK 1:1 wrapper could not be verified at the comparison block.", source=source)
        if abs(observed_at - pool["block_timestamp"] * 1000) > 60_000:
            return unavailable("The exchange and pool observations were more than 60 seconds apart.", source=source)
        with localcontext() as ctx:
            ctx.prec = 80
            midpoint = (bid + ask) / 2
            exact_gap = 100 * (Decimal(pool["spot_price"]) / midpoint - 1)
            gap = rounded(exact_gap, 6)
        source["external"] = {
            "venue": "HashKey Global", "symbol": "HSK/USDT", "observedAt": observed_at // 1000, "url": PAIR_PAGE,
        }
        return {
            "state": "AVAILABLE", "source": source,
            "facts": {
                "External market": "HashKey Global HSK/USDT spot",
                "External best bid": number(bid) + " USDT per HSK",
                "External best ask": number(ask) + " USDT per HSK",
                "External midpoint": number(midpoint) + " USDT per HSK",
                "External observation (UTC)": utc_at(observed_at // 1000),
                "Pool spot price": snapshot["facts"]["Spot price"],
                "Pool difference versus external midpoint": gap + "%",
            },
            "data": {
                "external_midpoint": number(midpoint), "gap_pct": gap,
                "gap_pct_raw": number(exact_gap), "external_observed_at": observed_at,
            },
            "message": "Conversion uses the verified 1:1 WHSK wrapper. The comparison excludes execution, transfer and network costs.",
        }

    def _risk(self, side, quantities, refresh):
        # Prime shared pool cache once on refresh, then collect independent evidence.
        snapshot = self._pool(refresh)
        if snapshot["state"] != "AVAILABLE":
            return unavailable("Pool condition cannot be assessed without a verified current observation.", source=snapshot["source"])
        with ThreadPoolExecutor(max_workers=3) as workers:
            activity_job = workers.submit(self._cached, ("activity", 24), lambda: self._swaps(24, False), 45, refresh)
            quotes_job = workers.submit(self._prices, side, quantities, False)
            gap_job = workers.submit(self._price_gap, False)
            activity, quotes, gap = activity_job.result(), quotes_job.result(), gap_job.result()
        minimum_swaps = int(os.environ.get("HSK_RISK_MIN_SWAPS_24H", "10"))
        impact_limit = Decimal(os.environ.get("HSK_RISK_MAX_PRICE_IMPACT_PCT", "1"))
        inactivity_limit = int(os.environ.get("HSK_RISK_MAX_INACTIVITY_SECONDS", "3600"))
        gap_limit = Decimal(os.environ.get("HSK_RISK_MAX_EXTERNAL_GAP_PCT", "2"))
        if (
            minimum_swaps < 1 or inactivity_limit < 1
            or not (impact_limit.is_finite() and impact_limit > 0 and gap_limit.is_finite() and gap_limit > 0)
        ):
            raise ValueError("invalid risk policy")
        activity_data, quote_data = activity["data"], quotes["data"]
        current_activity = activity["state"] == "AVAILABLE"
        current_quotes = quotes["state"] in {"AVAILABLE", "PARTIAL"}
        measurements = {
            quote["quantity"]: quote
            for quote in quote_data.get("quotes", []) if current_quotes
        }
        flags = {}
        facts = {
            "24 h minimum swaps": str(minimum_swaps),
            "Inactivity threshold": f"{inactivity_limit} seconds",
            "Estimated impact threshold": f"{number(impact_limit)}%",
            "External price gap threshold": f"{number(gap_limit)}%",
            "Active liquidity (L)": snapshot["facts"]["Active liquidity (L)"],
        }
        if current_activity:
            swaps = activity_data["swaps"]
            age = activity_data["last_swap_age"]
            flags["Low swap activity"] = swaps < minimum_swaps
            if age is not None:
                flags["Infrequent trading"] = age > inactivity_limit
            elif inactivity_limit <= 86400:
                flags["Infrequent trading"] = True
            else:
                facts["Inactivity"] = "The verified interval is shorter than the threshold"
            facts["24 h observed swaps"] = str(swaps)
            facts["Activity basis"] = f"Mainnet block {activity['source']['block']}"
            facts["Last swap age"] = f"{age} seconds" if age is not None else "No swap in verified 24 h window"
        else:
            facts["24 h activity"] = "Assessment unavailable without full current coverage"
        if measurements:
            facts["Quote basis"] = f"Mainnet block {quotes['source']['block']}"
        for qty, quote in measurements.items():
            flags[f"High estimated impact · {qty} WHSK"] = Decimal(quote["estimated_price_impact_pct_raw"]) >= impact_limit
            facts[f"Estimated impact · {qty} WHSK"] = quote["estimated_price_impact_pct"] + "%"
        if len(measurements) < len(quantities):
            facts["Quote coverage"] = "Assessment unavailable for some requested sizes"
        flags["No active liquidity"] = int(snapshot["data"]["active_liquidity"]) == 0
        if gap["state"] == "AVAILABLE":
            observed_gap = gap["data"]["gap_pct"]
            facts["External price gap"] = observed_gap + "%"
            flags["Large external price gap"] = Decimal(gap["data"]["gap_pct_raw"]).copy_abs() >= gap_limit
        else:
            facts["External price gap"] = "Assessment unavailable without comparable market data"
        facts.update({label: "Triggered" if triggered else "Clear" for label, triggered in flags.items()})
        complete = current_activity and quotes["state"] == "AVAILABLE" and gap["state"] == "AVAILABLE" and "Infrequent trading" in flags
        return {
            "state": "AVAILABLE" if complete else "PARTIAL", "source": snapshot["source"], "facts": facts,
            "message": "Flags compare verified observations with configured policy thresholds. Inactivity indicates a possible stale price signal.",
            "data": {
                "flags": flags, "activity_source": activity["source"], "quote_source": quotes["source"],
                "external_source": gap["source"],
            },
        }
