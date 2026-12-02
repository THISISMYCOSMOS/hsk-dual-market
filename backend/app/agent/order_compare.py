"""Compare a draft with the form values without changing them."""
from decimal import Decimal, InvalidOperation


def compare(current, proposed):
    result = {}
    for field, value in proposed.items():
        old = current.get(field)
        relation, effect = "conflict", "change"
        if old is None or old == "":
            relation, effect = "new", "change"
        elif str(old).lower() == str(value).lower():
            relation, effect = "same", "unchanged"
        else:
            try:
                before, after = Decimal(str(old)), Decimal(str(value))
                if before == after:
                    relation, effect = "same", "unchanged"
                elif field in {"fee", "serviceFee", "hours"}:
                    effect = "weaken" if after > before else "strengthen"
                elif field == "saving":
                    effect = "strengthen" if after > before else "weaken"
                elif field == "price" and str(current.get("side", "")).upper() in {"BUY", "SELL"}:
                    higher_is_stricter = str(current["side"]).upper() == "SELL"
                    effect = "strengthen" if (after > before) == higher_is_stricter else "weaken"
            except (InvalidOperation, ValueError):
                if field in {"allowPartial", "allowDex", "allowAutoExecution"} and isinstance(value, bool) and isinstance(old, bool):
                    effect = "weaken" if value else "strengthen"
        result[field] = {"relation":relation, "effect":effect}
    return result
