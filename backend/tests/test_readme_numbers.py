"""Every quantitative claim in README.md is recomputed from the repo's evidence files (offline).

Each test renders the number from evidence with the README's own rounding and asserts that exact
string appears in README.md, so it fails if either the README or the evidence moves.
"""

import ast
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
EV = ROOT / "reports" / "dual-market"


def load(name):
    return json.loads((EV / name).read_text(encoding="utf-8"))


DEMO = load("retail-testnet-trade-demo.json")
FIRST = load("retail-testnet-trade.json")
DEPLOY = load("retail-testnet-deployment.json")
BYTECODE = load("retail-bytecode-check.json")
INSTITUTION = load("institution-testnet-evidence.json")
MAINNET = load("mainnet-177-price-impact-20261203.json")


def rnd(value, places):
    q = Decimal(1).scaleb(-places)
    return format(Decimal(value).quantize(q, rounding=ROUND_HALF_UP), "f")


def pct(numerator, denominator, places=1):
    return rnd(Decimal(numerator) * 100 / Decimal(denominator), places)


def comma(n):
    return f"{int(n):,}"


def has(text):
    assert text in README, f"README does not contain {text!r}"


def sides(record):
    fills = list(record["report"]["fills"].values())
    seller = next(f for f in fills if f["spent"] == f["cumulativeWHSK"])
    buyer = next(f for f in fills if f["received"] == f["cumulativeWHSK"])
    return seller, buyer


def mainnet_row(side, qty):
    return next(r for r in MAINNET["quotes"][side]["rows"] if r["quantity"] == str(qty))


def mid(qty):
    # spot is "0.080393629285 USDT per WHSK"; the README gap percentages are against the mid value
    spot = Decimal(MAINNET["quotes"]["SELL"]["spot"].split()[0])
    return spot * qty


def gap(qty):
    return Decimal(mainnet_row("BUY", qty)["cash_usdt"]) - Decimal(mainnet_row("SELL", qty)["cash_usdt"])


# ---------------------------------------------------------------- mainnet estimate (pitch)

def test_pitch_quotes_gap_and_percentage():
    sell, buy = Decimal(mainnet_row("SELL", 1000)["cash_usdt"]), Decimal(mainnet_row("BUY", 1000)["cash_usdt"])
    has(f"{rnd(buy - sell, 3)} USDT ({buy.normalize():f} - {sell.normalize():f}, {rnd(gap(1000) * 100 / mid(1000), 2)}%)")


def test_pitch_quote_blocks():
    sell_block = MAINNET["quotes"]["SELL"]["source"]["block"]
    buy_block = MAINNET["quotes"]["BUY"]["source"]["block"]
    assert int(buy_block) - int(sell_block) == 5
    has(f"{sell_block} and {buy_block}")
    has("5 blocks apart")
    assert MAINNET["quotes"]["SELL"]["source"]["chainId"] == 177


def gas_usdt():
    spot = Decimal(MAINNET["quotes"]["SELL"]["spot"].split()[0])
    row = mainnet_row("SELL", 1000)
    # evidence gives HSK per gas as estimated_l2_gas_hsk / gas_units
    per_gas = Decimal(row["estimated_l2_gas_hsk"]) / Decimal(row["gas_units"])
    return DEMO["gasUsed"], per_gas, spot


def test_pitch_gas_price_per_gas_matches_quote_file():
    for side in ("SELL", "BUY"):
        for row in MAINNET["quotes"][side]["rows"]:
            assert rnd(Decimal(row["estimated_l2_gas_hsk"]) / Decimal(row["gas_units"]), 9) == "0.000000500"
    has("5e-7 HSK/gas")


def test_pitch_hsk_price_and_gas_cost():
    gas, per_gas, spot = gas_usdt()
    has(f"{rnd(spot, 4)} USDT/HSK")
    has(f"{comma(gas)} gas")
    has(f"{rnd(gas * per_gas * spot, 3)} USDT of gas")


def test_pitch_remaining_after_gas_and_share():
    gas, per_gas, spot = gas_usdt()
    cost = gas * per_gas * spot
    left = gap(1000) - cost
    has(f"about {rnd(left, 2)} USDT ({pct(left, gap(1000), 0)}%)")


def test_pitch_gas_share_of_gap_is_about_six_percent():
    gas, per_gas, spot = gas_usdt()
    has(f"gas is about {pct(gas * per_gas * spot, gap(1000), 0)}% of the gap")


# ---------------------------------------------------------------- mainnet FAQ table

@pytest.mark.parametrize("qty,label,side_text,gap_text", [
    (1000, "1,000 WHSK (about 80 USDT)", "0.32%", "0.64%"),
    (10000, "10,000 WHSK (about 800 USDT)", "0.49%", "0.98%"),
    (100000, "100,000 WHSK (about 8,000 USDT)", "2.17% sell, 2.27% buy", "4.44%"),
])
def test_faq_table_row(qty, label, side_text, gap_text):
    sell = Decimal(mainnet_row("SELL", qty)["fee_included_deviation_pct"])
    buy = Decimal(mainnet_row("BUY", qty)["fee_included_deviation_pct"])
    if qty == 100000:
        rendered = f"{rnd(sell, 2)}% sell, {rnd(buy, 2)}% buy"
    else:
        assert rnd(sell, 2) == rnd(buy, 2)
        rendered = f"{rnd(sell, 2)}%"
    assert rendered == side_text
    rendered_gap = f"{rnd(gap(qty) * 100 / mid(qty), 2)}%"
    assert rendered_gap == gap_text
    # about N USDT in the label
    assert rnd(mid(qty) / 100, 0) == rnd(Decimal(label.split("about ")[1].split(" USDT")[0].replace(",", "")) / 100, 0)
    has(f"| {label} | {side_text} | {gap_text} |")


def test_faq_small_order_gaps_vs_gas():
    # "covers it at 100 WHSK (0.049 USDT) but not at 10 WHSK (0.005 USDT)"
    has(f"at 100 WHSK ({rnd(gap(100), 3)} USDT)")
    has(f"at 10 WHSK ({rnd(gap(10), 3)} USDT)")
    gas, per_gas, spot = gas_usdt()
    cost = gas * per_gas * spot
    assert gap(100) > cost > gap(10)


def test_faq_gas_is_about_nine_swaps():
    gas = DEMO["gasUsed"]
    swap = int(mainnet_row("SELL", 1000)["gas_units"])
    assert rnd(Decimal(gas) / swap, 0) == "9"
    has("about nine times one swap")
    has(f"{comma(gas)} gas on 133")
    has("about 0.03 USDT")


def test_faq_mainnet_quote_blocks():
    has(f"sell quotes at block {MAINNET['quotes']['SELL']['source']['block']}")
    has(f"buy quotes at block {MAINNET['quotes']['BUY']['source']['block']}")


# ---------------------------------------------------------------- demo trade on 133

def test_demo_tx_block_status_gas():
    assert DEMO["receiptStatus"] == 1 and DEMO["chainId"] == 133 and DEMO["route"] == "DIRECT_MATCH"
    tx = DEMO["settlementTx"]
    assert README.count(tx) >= 2
    has(f"tx {tx[:6]}...{tx[-4:]}")
    has(f"block {DEMO['block']}")
    has(f"gas {comma(DEMO['gasUsed'])}")
    has(f"{comma(DEMO['gasUsed'])}")


def test_demo_receipt_tx_in_pitch_has_status_1():
    has(f"(block {DEMO['block']}, status {DEMO['receiptStatus']})")


def test_demo_fills_seller_and_buyer_text():
    seller, buyer = sides(DEMO)
    has(f"received {seller['received']} micro-tUSDT against a {seller['benchmarkUSDT']} DEX quote")
    has(f"paid {buyer['spent']} against {comma(buyer['benchmarkUSDT'])}")


def test_demo_percentages():
    seller, buyer = sides(DEMO)
    up = pct(int(seller["received"]) - int(seller["benchmarkUSDT"]), seller["benchmarkUSDT"])
    down = pct(int(buyer["benchmarkUSDT"]) - int(buyer["spent"]), buyer["benchmarkUSDT"])
    has(f"**+{up}%**")
    has(f"**-{down}%**")
    has(f"| +{up}% |")
    has(f"| -{down}% |")


def test_demo_results_table_rows():
    seller, buyer = sides(DEMO)
    s_diff = int(seller["received"]) - int(seller["benchmarkUSDT"])
    b_diff = int(buyer["benchmarkUSDT"]) - int(buyer["spent"])
    has(f"received {seller['received']} | would receive {seller['benchmarkUSDT']} | +{s_diff}")
    has(f"paid {buyer['spent']} | would pay {comma(buyer['benchmarkUSDT'])} | {b_diff} less")
    has(f"| {seller['feeUSDT']} |")
    has(f"| {buyer['feeUSDT']} |")
    assert Decimal(seller["cumulativeWHSK"]) == Decimal("12000000000000000")  # 0.012 WHSK
    has("0.012 WHSK")


def test_demo_fees_sum_and_gap_split():
    seller, buyer = sides(DEMO)
    fees = int(seller["feeUSDT"]) + int(buyer["feeUSDT"])
    quote_gap = int(buyer["benchmarkUSDT"]) - int(seller["benchmarkUSDT"])
    s_gain = int(seller["received"]) - int(seller["benchmarkUSDT"])
    b_gain = int(buyer["benchmarkUSDT"]) - int(buyer["spent"])
    has(f"{fees} collected in fees")
    has(f"({seller['feeUSDT']} + {buyer['feeUSDT']})")
    has(f"were {quote_gap} apart")
    has(f"were {quote_gap} apart ({comma(buyer['benchmarkUSDT'])} - {seller['benchmarkUSDT']})")
    # both sides settle at the same price: seller received + fee == buyer paid - fee
    price = int(seller["received"]) + int(seller["feeUSDT"])
    assert price == int(buyer["spent"]) - int(buyer["feeUSDT"])
    has(f"settled both sides at {price}")
    has(f"kept {s_gain + b_gain} of the {quote_gap} ({s_gain} each)")
    assert s_gain == b_gain
    assert s_gain + b_gain + fees == quote_gap
    has(f"the service fee took {fees}")
    has(f"the {s_gain + b_gain} the users gained")
    has(f"the difference of {fees} is the service fee")


def test_demo_balance_recipe_table():
    before, after = DEMO["report"]["blockBalancesBefore"], DEMO["report"]["blockBalancesAfter"]
    block = DEMO["block"]
    rows = [
        (f"| Seller `0x09EF...256D` | {block - 1} | {before[0][0]} | {before[0][1]} |"),
        (f"| Seller | {block} | {after[0][0]} | {after[0][1]} |"),
        (f"| Buyer `0xe400...3985` | {block - 1} | {before[1][0]} | {before[1][1]} |"),
        (f"| Buyer | {block} | {after[1][0]} | {after[1][1]} |"),
    ]
    for row in rows:
        has(row)
    assert DEMO["seller"].startswith("0x09EF") and DEMO["seller"].endswith("256D")
    assert DEMO["buyer"].startswith("0xe400") and DEMO["buyer"].endswith("3985")
    has(f"`{hex(block - 1)}`")
    has(f"`{hex(block)}`")
    paid = before[1][1] - after[1][1]
    has(f"seller gains {after[0][1] - before[0][1]} and the buyer pays {paid}")


def test_demo_tokens_in_recipe_match_deployment():
    has(DEPLOY["contracts"]["whsk"])
    has(DEPLOY["contracts"]["tUSDT"])
    has(DEMO["seller"])
    has(DEMO["buyer"])


def test_demo_receipt_prose_amounts():
    seller, buyer = sides(DEMO)
    assert Decimal(buyer["spent"]) / Decimal(10 ** 6) == Decimal("0.000999")
    assert Decimal(seller["received"]) / Decimal(10 ** 6) == Decimal("0.000928")
    has("0.000999 tUSDT")
    has("0.000928 tUSDT")


def test_operator_gas_about_120_micro_tusdt_and_2_gwei():
    debit = Decimal(DEMO["operatorDebitWei"])
    price = Decimal("0.08")  # deployment: "0.08 tUSDT per WHSK (test value)"
    assert DEPLOY["testPrice"].startswith("0.08 tUSDT per WHSK")
    micro = debit / Decimal(10 ** 18) * price * Decimal(10 ** 6)
    has(f"operator gas (about {int(round(float(micro) / 10) * 10)} micro-tUSDT)")
    has(f"operator debit {comma(debit)} wei for {comma(DEMO['gasUsed'])} gas")
    assert rnd(debit / DEMO["gasUsed"] / Decimal(10 ** 9), 0) == "2"
    has("about 2 gwei")
    seller, buyer = sides(DEMO)
    assert micro > int(seller["feeUSDT"]) + int(buyer["feeUSDT"])


def test_first_trade_numbers():
    seller, buyer = sides(FIRST)
    assert FIRST["receiptStatus"] == 1
    has(f"other test wallets), block {FIRST['block']}")
    up = pct(int(seller["received"]) - int(seller["benchmarkUSDT"]), seller["benchmarkUSDT"])
    down = pct(int(buyer["benchmarkUSDT"]) - int(buyer["spent"]), buyer["benchmarkUSDT"])
    has(f"seller received {seller['received']} against {seller['benchmarkUSDT']} (+{up}%)")
    has(f"buyer paid {buyer['spent']} against {comma(buyer['benchmarkUSDT'])} (-{down}%)")
    has(f"service fee {seller['feeUSDT']} and {buyer['feeUSDT']}")
    tx = FIRST["settlementTx"]
    assert FIRST["settlementTx"].startswith(tx[:6])  # the first trade is listed by block only
    assert README.count(tx) >= 1


def test_first_trade_operator_gas_gap_about_118_against_70():
    seller, buyer = sides(FIRST)
    micro = Decimal(FIRST["operatorDebitWei"]) / Decimal(10 ** 18) * Decimal("0.08") * Decimal(10 ** 6)
    collected = int(seller["feeUSDT"]) + int(buyer["feeUSDT"])
    has(f"(about {int(micro.to_integral_value(ROUND_HALF_UP))} against {collected})")


def test_demo_wallet_and_first_wallets_differ():
    assert DEMO["seller"] != FIRST["seller"] and DEMO["buyer"] != FIRST["buyer"]


def test_frontend_public_evidence_matches_demo_report():
    front = json.loads((ROOT / "frontend/public/evidence/retail-testnet.json").read_text(encoding="utf-8"))
    for key in ("settlementTx", "block", "gasUsed", "receiptStatus", "route", "operatorDebitWei"):
        assert front[key] == DEMO[key], key
    assert front["report"]["fills"] == DEMO["report"]["fills"]


def test_realized_savings_is_null():
    assert DEMO["report"]["realizedSavings"] is None
    has("`realizedSavings` is `null`")


def test_seed_amount_and_deployment_tx_count():
    assert DEPLOY["seedWhskWei"] == "40000000000000000"
    has("0.04 WHSK (`seedWhskWei`")
    assert len(DEPLOY["transactions"]) == 13
    has("the 13 deployment transactions in `transactions[]`")


# ---------------------------------------------------------------- bytecode

def test_retail_bytecode_length_and_match():
    n = BYTECODE["chainRuntime"]["lengthBytes"]
    assert BYTECODE["allMatch"] is True
    assert BYTECODE["chainRuntime"]["keccak256"] == DEPLOY["settlementRuntimeKeccak"]
    has(f"retail {comma(n)} bytes")


def test_institution_bytecode_length_and_match():
    assert INSTITUTION["runtimeMatches"] is True
    has(f"institutional {comma(INSTITUTION['runtimeBytes'])} bytes")
    assert INSTITUTION["verification"]["transactionsSent"] == 0


def test_institution_settlement_numbers():
    s = INSTITUTION["settlement"]
    tx = s["transactionHash"]
    assert s["status"] == 1 and s["event"].startswith("Settled(")
    has(f"[tx {tx[:6]}...{tx[-3:]}]")
    has(f"block {s['blockNumber']}, event `Settled`")
    has(f"block {s['blockNumber']}")
    assert README.count(tx) >= 1
    assert INSTITUTION["chainId"] == 133


def test_frontend_institution_evidence_matches():
    front = json.loads((ROOT / "frontend/public/evidence/institution-testnet.json").read_text(encoding="utf-8"))
    assert front["settlement"] == INSTITUTION["settlement"]
    assert front["runtimeBytes"] == INSTITUTION["runtimeBytes"]


def test_all_explorer_links_point_at_recorded_txs():
    hashes = set(re.findall(r"testnet-explorer\.hskchain\.net/tx/(0x[0-9a-fA-F]{64})", README))
    book = load("institution-book-133.json")["settlement"]["txHash"]
    trades = ({t["settlementTx"] for t in TRADES} | {r["settlement"]["tx"] for r in REFUSALS + INST_REFUSALS}
              | {f["txHash"] for f in INST_FILLS})
    recorded = {DEMO["settlementTx"], FIRST["settlementTx"], INSTITUTION["settlement"]["transactionHash"], book} | trades
    assert hashes <= recorded and {DEMO["settlementTx"], book} | trades <= hashes


TRADES = [json.loads(f.read_text(encoding="utf-8"))
          for f in sorted((ROOT / "reports/dual-market/retail-trades-133").glob("trade-*.json"))]
REFUSALS = [json.loads(f.read_text(encoding="utf-8"))
            for f in sorted((ROOT / "reports/dual-market/retail-refusals-133").glob("refusal-*.json"))]


INST_FILLS = [json.loads(f.read_text(encoding="utf-8"))
              for f in sorted((ROOT / "reports/dual-market/institution-trades-133").glob("fill-*.json"))]
INST_REFUSALS = [json.loads(f.read_text(encoding="utf-8"))
                 for f in sorted((ROOT / "reports/dual-market/institution-refusals-133").glob("refusal-*.json"))]


def test_institution_tables_match_the_files():
    has(f"{len(INST_FILLS)} more institutional orders were placed in the app's private limit book")
    for i, d in enumerate(INST_FILLS, 1):
        assert d["status"] == 1 and d["chainId"] == 133
        better = d["fillPrice"] <= d["limitPrice"] if d["side"] == "Buy" else d["fillPrice"] >= d["limitPrice"]
        assert better and d["cash"] == d["quantity"] * d["fillPrice"]
        tx = d["txHash"]
        has(f"| {i} | {d['side']} | {d['quantity']:,} | {d['limitPrice'] / 1_000_000:.4f} | {d['fillPrice'] / 1_000_000:.4f} | "
            f"[{tx[:6]}...{tx[-4:]}](https://testnet-explorer.hskchain.net/tx/{tx}) | {d['block']} |")
    has(f"Refused on 133: {len(INST_REFUSALS)} institutional settlements were sent with one term broken each.")
    has(f"On HashKey testnet (chain 133): {len(TRADES) + 2} retail and {len(INST_FILLS) + 2} institutional settlements, "
        f"{len(REFUSALS) + len(INST_REFUSALS)} deliberately broken settlements refused by the contracts")
    for d in INST_REFUSALS:
        s, r = d["settlement"], d["revert"]
        assert s["status"] == 0 and r["error"] == d["expectedError"] and d["balances"]["before"] == d["balances"]["after"]
        has(f"[{s['tx'][:6]}...{s['tx'][-4:]}](https://testnet-explorer.hskchain.net/tx/{s['tx']}) | {s['block']} | 0 | `{r['error']}` |")


def test_refusals_table_matches_the_refusal_files():
    has(f"{len(REFUSALS)} settlements were sent on chain 133 on purpose with one term broken each.")
    for i, r in enumerate(REFUSALS, 1):
        s, rev = r["settlement"], r["revert"]
        assert s["status"] == 0 and rev["error"] == r["expectedError"] and r["balances"]["before"] == r["balances"]["after"]
        has(f"| {i} | ")
        has(f"[{s['tx'][:6]}...{s['tx'][-4:]}](https://testnet-explorer.hskchain.net/tx/{s['tx']}) | {s['block']} | 0 | `{rev['error']}` | none |")


def test_more_retail_trades_table_matches_the_trade_files():
    n = len(TRADES)
    has(f"| {n} more retail direct matches settled on chain 133, {n + 2} retail settlements in all |")
    has(f"The same retail flow was run {n} more times on chain 133")
    has(f"- Retail: {n + 2} settlements on chain 133, all `DIRECT_MATCH`")
    for i, t in enumerate(TRADES, 1):
        fills = list(t["report"]["fills"].values())
        seller = next(f for f in fills if f["spent"] == f["cumulativeWHSK"])
        buyer = next(f for f in fills if f["received"] == f["cumulativeWHSK"])
        assert t["receiptStatus"] == 1 and t["route"] == "DIRECT_MATCH" and t["chainId"] == 133
        tx = t["settlementTx"]
        fee = int(seller["feeUSDT"]) + int(buyer["feeUSDT"])
        has(f"| {i} | [{tx[:6]}...{tx[-4:]}](https://testnet-explorer.hskchain.net/tx/{tx}) | {t['block']} | "
            f"{seller['received']} / {seller['benchmarkUSDT']} | {buyer['spent']} / {buyer['benchmarkUSDT']} | {fee} |")
        assert int(seller["received"]) > int(seller["benchmarkUSDT"]) and int(buyer["spent"]) < int(buyer["benchmarkUSDT"])


def test_institution_book_settlement_numbers():
    ev = load("institution-book-133.json")
    fill, st = ev["bookFill"], ev["settlement"]
    assert (fill["side"], fill["quantityLots"], fill["takerLimitMicroHKD"], fill["fillPriceMicroHKD"]) == ("Sell", 10000, 7_790_000, 7_800_000)
    assert (st["status"], st["block"], st["balancesReconciled"]) == ("Confirmed", 36526290, True)
    received = st["walletDeltas"][st["institution"]]
    assert received == [-10000, fill["quantityLots"] * fill["fillPriceMicroHKD"]]
    assert "-10,000 test USD, +78,000 test HKD" in README and f"{received[1] // 10**6:,}" == "78,000"
    assert "block 36526290" in README and f"{st['gasUsed']:,}" in README


# ---------------------------------------------------------------- static test counts

TEST_DIR = ROOT / "contracts" / "test"
FN = re.compile(r"^\s*function\s+((?:test|invariant)\w*)\s*\(", re.M)


def sol_counts():
    out = {}
    for path in sorted(TEST_DIR.glob("*.t.sol")):
        if path.name == "Fork.t.sol":  # ForkTest is excluded from the run
            continue
        out[path.name] = FN.findall(path.read_text(encoding="utf-8"))
    return out


def test_solidity_54_tests_in_7_suites_excluding_fork():
    counts = sol_counts()
    total = sum(len(v) for v in counts.values())
    has(f"Solidity {total} passed (7 suites, excluding ForkTest)")
    has(f"Solidity {total} passed")
    # suites with at least one test, one per contract that holds them
    suites = len([v for v in counts.values() if v])  # one forge suite per test file with tests
    assert suites == 7
    has("(7 suites")
    has(f"full run of {total}")
    has(f"{total} passed (7 suites")


def test_solidity_quoted_retail_has_14_tests():
    n = len(sol_counts()["QuotedRetailSettlement.t.sol"])
    has(f"{n} of them for `QuotedRetailSettlement`")


def test_fork_suite_has_10_tests():
    n = len(FN.findall((TEST_DIR / "Fork.t.sol").read_text(encoding="utf-8")))
    has(f"(2 of the {n} fork tests)")


def guard_table_test_names():
    block = README.split("## Guards and tests", 1)[1].split("Commands, from the repository root", 1)[0]
    names = set()
    for line in block.splitlines():
        cells = line.split("|")
        if len(cells) < 6 or not cells[1].strip() or cells[1].strip() in ("Guard", "---"):
            continue
        names.update(re.findall(r"`(test\w+)`", cells[-2]))
    return names


def test_guard_table_names_31_solidity_tests_all_exist():
    names = guard_table_test_names()
    solidity = {n for v in sol_counts().values() for n in v}
    python_names = {n for n in names if n not in solidity}
    py_text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "backend" / "tests").glob("test_*.py"))
    missing = [n for n in python_names if f"def {n}(" not in py_text]
    assert not missing, f"guard table names a test that does not exist: {missing}"
    sol_named = {n for n in names if n in solidity}
    has(f"the {len(sol_named)} Solidity tests named in the table")


# ---------------------------------------------------------------- Copilot guardrail counts

def _guardrail_lists():
    tree = ast.parse((ROOT / "backend/tests/test_copilot_guardrails.py").read_text(encoding="utf-8"))
    outside = inside = polite = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "OUTSIDE":
                outside = ast.literal_eval(node.value)
            elif node.targets[0].id == "INSIDE":
                inside = ast.literal_eval(node.value)
        if isinstance(node, ast.FunctionDef) and node.name == "test_polite_paraphrases_are_refused_too":
            polite = ast.literal_eval(node.decorator_list[0].args[1])
    return outside, inside, polite, tree


def test_copilot_guardrail_counts_29_refusals_18_phrasings_10_allowed():
    outside, inside, polite, tree = _guardrail_lists()
    funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    # 10 phrasings through two chat paths + the institution chat case + polite paraphrases
    assert {"test_stream_chat_refuses_with_the_reason", "test_order_chat_refuses_with_the_reason",
            "test_institution_chat_refuses_too"} <= funcs
    refusals = 2 * len(outside) + 1 + len(polite)
    phrasings = len(outside) + len(polite)
    allowed = len(inside) + 1  # supported requests + the user's own proven address
    assert (refusals, phrasings, allowed) == (29, 18, 10)
    has(f"{refusals} refusal checks over {phrasings} phrasings plus {allowed} checks that allowed requests pass")
    assert README.count(f"{refusals} refusal checks over {phrasings} phrasings") == 2


# ---------------------------------------------------------------- recorded test run

def test_recorded_test_run_summary():
    text = (EV / "test-run-20261203-0435.txt").read_text(encoding="utf-8")
    has("backend pytest 360 passed, 0 failed")
    assert "pytest: 360 passed, 0 failed" in text
    specs = {name: (int(ok), int(fail)) for name, ok, fail in re.findall(r"^([\w-]+) ok=(\d+) fail=(\d+)$", text, re.M)}
    total = sum(ok + fail for ok, fail in specs.values())
    assert sum(ok for ok, _ in specs.values()) == 42 and "rerun guardrail-gaps+testnet-receipts with correct 133 build: 10 passed" in text
    rerun = specs.pop("guardrail-gaps"), specs.pop("testnet-receipts")
    assert sum(ok + fail for ok, fail in rerun) == 10  # the rerun covered both specs in full
    passed = 10 + sum(ok for ok, _ in specs.values())
    assert (passed, total) == (44, 45)
    has(f"Playwright {passed} of {total} passed")
    has("Solidity 54 passed (7 suites")
    assert "7 suites, 54 passed, 0 failed" in text


# ---------------------------------------------------------------- model tool-choice rate

def test_model_chose_a_tool_in_1_of_6_turns():
    md = (EV / "testnet-retail-validation-20261203.md").read_text(encoding="utf-8")
    section = md.split("## 실제 Ollama 경로", 1)[1]
    table = []
    for line in section.splitlines():
        if line.startswith("|"):
            table.append(line)
        elif table:
            break
    rows = [l for l in table if "modelTools" not in l and "---" not in l]
    rows = [l for l in rows if len(l.split("|")) >= 5]
    chose = [l for l in rows if not l.split("|")[2].strip().startswith("`[]`")]
    assert (len(chose), len(rows)) == (1, 6)
    has(f"the model chose a tool in {len(chose)} of {len(rows)} turns")
