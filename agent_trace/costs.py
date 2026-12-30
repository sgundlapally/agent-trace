"""Token spend from a price table with effective dates.

Past costs stay the same when prices change, because each usage row stores the
price-table version that applied on the day of the call. A run with no usage
data has cost unknown, never zero.
"""

# USD per million tokens. Versions are dated so a later price change does not
# rewrite history.
PRICE_TABLE = [
    {"version": "2026-12-01", "effective": "2026-12-01", "model": "coding-model-xl",
     "input_per_mtok": 3.0, "output_per_mtok": 15.0},
    {"version": "2026-12-01", "effective": "2026-12-01", "model": "coding-model-m",
     "input_per_mtok": 0.8, "output_per_mtok": 4.0},
    {"version": "2026-12-01", "effective": "2026-12-01", "model": "headless",
     "input_per_mtok": 3.0, "output_per_mtok": 15.0},
]


def price_for(model, at):
    """The latest price for this model whose effective date is on or before `at`."""
    day = (at or "")[:10]
    matches = [p for p in PRICE_TABLE if p["model"] == model and p["effective"] <= day]
    return max(matches, key=lambda p: p["effective"]) if matches else None


def cost_of(usage):
    """Return (cost, price table version) or (None, None) when usage is missing."""
    if not usage or usage.get("input_tokens") is None or usage.get("output_tokens") is None:
        return None, None
    price = price_for(usage.get("model"), usage.get("at"))
    if not price:
        return None, None
    cost = (usage["input_tokens"] / 1_000_000) * price["input_per_mtok"]
    cost += (usage["output_tokens"] / 1_000_000) * price["output_per_mtok"]
    return round(cost, 6), price["version"]


def attach(usage):
    cost, version = cost_of(usage)
    row = dict(usage)
    row["cost"] = cost
    row["price_table_version"] = version
    return row
