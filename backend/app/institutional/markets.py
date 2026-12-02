"""Legacy private-market prices and lot rules for the local limit book."""

from dataclasses import dataclass
from decimal import Decimal

# Decimal places in a tradable lot, and illustrative USD price per whole asset.
ASSETS = {
    "USD": (0, Decimal("1")),
    "WHSK": (0, Decimal("0.08")),
    "WETH": (4, Decimal("3000")),
    "WBTC": (5, Decimal("90000")),
}
FX = {"HKD": Decimal("7.8"), "USD": Decimal("1")}
LEGACY_PRICE_DECIMALS = 6


@dataclass(frozen=True)
class OfficialLimitRules:
    lot_decimals: int
    price_decimals: int
    price_tick: str
    max_quantity: int
    min_notional: int
    max_notional: int
    min_lots: int = 1

    @property
    def quantity_step(self):
        return Decimal(1).scaleb(-self.lot_decimals)

    @property
    def max_lots(self):
        return self.max_quantity * 10**self.lot_decimals


# HashKey Exchange Hong Kong spot limit rules. The price scale must represent
# a single price tick per lot.
OFFICIAL_LIMIT_PAIRS = {
    ("HSK", "USD"): OfficialLimitRules(
        lot_decimals=2, price_decimals=7, price_tick="0.00001",
        min_lots=5_000, max_quantity=500_000, min_notional=10, max_notional=100_000,
    ),
    ("BTC", "USD"): OfficialLimitRules(
        lot_decimals=5, price_decimals=7, price_tick="0.01",
        max_quantity=16, min_notional=10, max_notional=400_000,
    ),
    ("BTC", "HKD"): OfficialLimitRules(
        lot_decimals=5, price_decimals=6, price_tick="1",
        max_quantity=8, min_notional=80, max_notional=1_600_000,
    ),
    ("ETH", "USD"): OfficialLimitRules(
        lot_decimals=4, price_decimals=6, price_tick="0.01",
        max_quantity=244, min_notional=10, max_notional=400_000,
    ),
    ("ETH", "HKD"): OfficialLimitRules(
        lot_decimals=4, price_decimals=6, price_tick="0.01",
        max_quantity=122, min_notional=80, max_notional=1_600_000,
    ),
}


def is_official_limit_pair(asset, quote_currency):
    return (asset, quote_currency) in OFFICIAL_LIMIT_PAIRS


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
            if asset == currency:
                continue
            limits = {
                side: format(
                    Decimal(scale_price(tick, asset, currency))
                    / 10**LEGACY_PRICE_DECIMALS
                    / lot_size(asset),
                    "f",
                )
                for side, tick in (("Sell", 7_790_000), ("Buy", 7_810_000))
            }
            pairs.append(
                dict(
                    asset=asset,
                    currency=currency,
                    lotDecimals=decimals,
                    defaultAmount=format(10000 * lot_size(asset), "f"),
                    limits=limits,
                )
            )
    for (asset, currency), rules in OFFICIAL_LIMIT_PAIRS.items():
        quantity_step = format(rules.quantity_step, "f")
        min_quantity = format((rules.quantity_step * rules.min_lots).normalize(), "f")
        pairs.append(dict(
            asset=asset,
            currency=currency,
            lotDecimals=rules.lot_decimals,
            defaultAmount=min_quantity,
            limits={"Buy": "", "Sell": ""},
            official=True,
            quantityStep=quantity_step,
            priceTick=rules.price_tick,
            minQuantity=min_quantity,
            maxQuantity=str(rules.max_quantity),
            minNotional=str(rules.min_notional),
            maxNotional=str(rules.max_notional),
            priceDecimals=rules.price_decimals,
        ))
    return pairs
