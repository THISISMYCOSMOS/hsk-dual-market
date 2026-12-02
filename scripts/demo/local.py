"""Exercise the current retail preview engine against the synthetic order book."""
from backend.app.api.retail import Preview, preview

if __name__ == "__main__":
    for scenario in ("direct", "mixed", "costly", "empty"):
        result = preview(Preview(mode="simulation", amount="1000", scenario=scenario))
        print(scenario, result["mode"], result["status"], result["legs"], result["total"])
