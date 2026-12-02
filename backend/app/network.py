"""Separate chain identity from the actions available to an API process."""
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Network:
    name: str
    action: str
    engine: str
    chain_id: int | None


def configuration(legacy=None, *, adapter=False, custom_market=False):
    legacy = legacy or os.getenv("HSK_EXECUTION_MODE", "READ_ONLY")
    defaults = {"MOCK": ("MOCK", "SIMULATION"), "FORK": ("MAINNET_FORK", "SIMULATION"),
                "READ_ONLY": ("MAINNET", "READ_ONLY")}
    name, action = defaults.get(legacy, ("", legacy))
    name = os.getenv("HSK_NETWORK", name)
    action = os.getenv("HSK_ACTION_MODE", action)
    chains = {"MOCK": None, "LOCAL": 31337, "MAINNET_FORK": 31337, "TESTNET": 133, "MAINNET": 177}
    if name not in chains or action not in {"READ_ONLY", "PREVIEW", "SIMULATION", "APPROVED_EXECUTION"}:
        raise ValueError("UNKNOWN_NETWORK_OR_ACTION")
    if action == "APPROVED_EXECUTION":
        raise ValueError("USE_ONE_SHOT_AUTHORIZED_CLI")
    if name in {"TESTNET", "LOCAL"} and not custom_market:
        raise ValueError("CHAIN_SPECIFIC_MARKET_REQUIRED")
    if name == "MAINNET_FORK" and not (custom_market and adapter):
        raise ValueError("FORK_ADAPTER_REQUIRED")
    if name in {"MAINNET", "TESTNET", "LOCAL"} and action == "SIMULATION":
        raise ValueError("CONFIGURED_SIMULATION_ADAPTER_REQUIRED")
    engine = {"MOCK": "MOCK", "MAINNET_FORK": "FORK"}.get(name, "READ_ONLY")
    return Network(name, action, engine if action == "SIMULATION" else "READ_ONLY", chains[name])
