"""Public, read-only HashKey Global HSK/USDT spot observations."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import time

from ..blockchain.rpc import fetch


GLOBAL_MARKET = "https://api-glb.hashkey.com"
PAIR = "HSKUSDT"
EXCHANGE_INFO = f"{GLOBAL_MARKET}/api/v1/exchangeInfo?symbol={PAIR}"
BOOK_TICKER = f"{GLOBAL_MARKET}/quote/v1/ticker/bookTicker?symbol={PAIR}"
PAIR_PAGE = "https://global.hashkey.com/en-US/spot/HSK_USDT"


def hashkey_global_book():
    with ThreadPoolExecutor(max_workers=2) as workers:
        rules_job = workers.submit(fetch, EXCHANGE_INFO, timeout=3, attempts=1)
        book_job = workers.submit(fetch, BOOK_TICKER, timeout=3, attempts=1)
        rules, book = rules_job.result(), book_job.result()
    # The filtered endpoint returns the symbol row directly.
    if (
        rules["symbol"] != PAIR or rules["baseAsset"] != "HSK"
        or rules["quoteAsset"] != "USDT" or rules["status"] != "TRADING"
        or rules.get("isAggregate") is not False or len(book) != 1 or book[0]["s"] != PAIR
    ):
        raise ValueError("incomparable external market")
    row = book[0]
    bid, ask = Decimal(row["b"]), Decimal(row["a"])
    observed = row["t"]
    now = int(time.time() * 1000)
    if (
        not (bid.is_finite() and ask.is_finite() and 0 < bid <= ask)
        or not (Decimal(row["bq"]) > 0 and Decimal(row["aq"]) > 0)
        or type(observed) is not int or not now - 60_000 <= observed <= now + 5000
    ):
        raise ValueError("external spot book is stale or incomplete")
    return bid, ask, observed
