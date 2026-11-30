"""Illustrative private-market prices. All order math uses integer lots and micro-fiat."""

from decimal import Decimal

# Decimal places in a tradable lot, and illustrative USD price per whole asset.
ASSETS = {
    "USD": (0, Decimal("1")),
    "WHSK": (0, Decimal("0.08")),
    "WETH": (4, Decimal("3000")),
    "WBTC": (5, Decimal("90000")),
    # Proposal 3-3 "asset X": a test token on the demo chain, priced around $100.
    "X": (0, Decimal("100")),
}
FX = {"HKD": Decimal("7.8"), "USD": Decimal("1")}
# Pairs with fixed proposal limits instead of FX-derived defaults (sale floor, purchase ceiling).
FIXED_LIMITS = {("X", "USD"): ("99.5", "100.5")}


def lot_size(asset):
    return Decimal(1).scaleb(-ASSETS[asset][0])


def scale_price(tick, asset, currency):
    return int(
        Decimal(tick) * ASSETS[asset][1] * lot_size(asset) * FX[currency] / FX["HKD"]
    )


def market_catalog():
    pairs = []
    for asset, (decimals, _) in ASSETS.items():
        for currency in FX:
            if asset == currency or (asset == "X" and currency != "USD"):
                continue
            limits = {
                side: format(
                    Decimal(scale_price(tick, asset, currency))
                    / 10**6
                    / lot_size(asset),
                    "f",
                )
                for side, tick in (("Sell", 7_790_000), ("Buy", 7_810_000))
            }
            if (asset, currency) in FIXED_LIMITS:
                limits = dict(zip(("Sell", "Buy"), FIXED_LIMITS[asset, currency]))
            pairs.append(
                dict(
                    asset=asset,
                    currency=currency,
                    lotDecimals=decimals,
                    defaultAmount=format(10000 * lot_size(asset), "f"),
                    limits=limits,
                )
            )
    return pairs
