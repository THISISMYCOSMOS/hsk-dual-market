"""Direct settlement fee policy. All values are integer quote-token units."""
from dataclasses import replace
from .bounds import allocate


def required_revenue(expense, profit):
    if any(type(value) is not int or value < 0 for value in (expense, profit)):
        raise ValueError("INVALID_OPERATOR_POLICY")
    return expense + profit


def fee_capacity(primary, makers, residual, signed_caps):
    participants = [primary, *makers]
    caps = []
    for term, signed in zip(participants, signed_caps, strict=True):
        cap = min(signed, term.max_cost - term.cost.upper)
        if not term.selling:
            cap = min(cap, term.boundary - 1)
        caps.append(cap)
    edge = sum(max(1, m.boundary) if m.selling else m.boundary for m in makers) + residual
    surplus = (edge - primary.boundary) * (1 if primary.selling else -1)
    return caps, min(sum(caps), surplus)


def price_with_fees(primary, makers, residual, signed_caps, expense, profit):
    """Recover exactly the required revenue, then balance after-fee savings."""
    if expense is None:
        return None, "OPERATOR_COST_UNKNOWN"
    required = required_revenue(expense, profit)
    participants = [primary, *makers]
    caps, upper = fee_capacity(primary, makers, residual, signed_caps)
    if min(caps) < 0 or sum(caps) < required:
        return None, "FEE_CAP_OR_COST_LIMIT"
    if required > upper:
        return None, "INSUFFICIENT_SAVING"
    # Equal shares until a signed cap binds. Distribute every indivisible unit.
    fees = [0] * len(caps)
    left = required
    for k, i in enumerate(sorted(range(len(caps)), key=caps.__getitem__)):
        count = len(caps) - k
        fees[i] = min(caps[i], (left + count - 1) // count)
        left -= fees[i]
    charged = [replace(t, cost=replace(t.cost, service=f))
               for t, f in zip(participants, fees)]
    cash = allocate(charged[0], charged[1:], residual)
    if cash is None:
        return None, "INSUFFICIENT_SAVING"
    return (charged, cash), None
