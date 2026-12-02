// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

import "./Fixture.sol";
import {Token} from "./Settlement.t.sol";
import {QuotedRetailSettlement} from "../src/QuotedRetailSettlement.sol";

/// Same pricing as MockDex in Settlement.t.sol (exact-in 99/1e15, exact-out 101/1e15) but the rates can move.
contract MovingDex is IRouter, IQuoter {
    address public immutable factory = address(this);
    uint256 public inRate = 99;
    uint256 public outRate = 101;

    function setRates(uint256 inRate_, uint256 outRate_) external {
        inRate = inRate_;
        outRate = outRate_;
    }

    function getPool(address, address, uint24) external view returns (address) {
        return address(this);
    }

    function quoteExactInputSingle(Quote calldata p) external view returns (uint256, uint160, uint32, uint256) {
        return (p.amount * inRate / 1e15, 2 ** 96, 0, 0);
    }

    function quoteExactOutputSingle(Quote calldata p) external view returns (uint256, uint160, uint32, uint256) {
        return (p.amount * outRate / 1e15, 2 ** 96, 0, 0);
    }

    function exactInputSingle(Swap calldata p) external payable returns (uint256 cash) {
        cash = p.amount * inRate / 1e15;
        require(cash >= p.limit);
        IERC20(p.tokenIn).transferFrom(msg.sender, address(this), p.amount);
        IERC20(p.tokenOut).transfer(p.recipient, cash);
    }

    function exactOutputSingle(Swap calldata p) external payable returns (uint256 cash) {
        cash = p.amount * outRate / 1e15;
        require(cash <= p.limit);
        IERC20(p.tokenIn).transferFrom(msg.sender, address(this), cash);
        IERC20(p.tokenOut).transfer(p.recipient, p.amount);
    }
}

contract QuotedRetailSettlementTest is Fixture {
    MovingDex dex;
    QuotedRetailSettlement q;

    function setUp() public {
        dex = new MovingDex();
        m = Market(address(new Token()), address(new Token()), address(dex), dex, dex);
        // This test contract is admin and operator, and the signed orders name it as allowedExecutor.
        q = new QuotedRetailSettlement(m, address(this), address(this), TREASURY);
        s = q;
        for (uint256 i = A; i <= C; ++i) {
            Token(m.whsk).mint(vm.addr(i), 2000 ether);
            Token(m.usdt).mint(vm.addr(i), 2000e6);
            approveWallet(i);
        }
        Token(m.whsk).mint(address(dex), 2000 ether);
        Token(m.usdt).mint(address(dex), 2000e6);
    }

    // --- helpers ---------------------------------------------------------------------------------

    /// Direct cross: A sells 600 WHSK, B buys 600 WHSK for 60 USDT.
    function direct() internal view returns (Settlement.ExecutionPlan memory) {
        return plan(true, 600 ether, 60e6, 0);
    }

    /// Hybrid: 600 WHSK direct, 400 WHSK to the DEX. dexCashLimit is the live quote, as the off-chain planner pins it.
    function hybrid() internal returns (Settlement.ExecutionPlan memory p) {
        p = plan(true, 600 ether, 60e6, 400 ether);
        p.dexCashLimit = quote(true, 400 ether);
    }

    function benchmarksFor(Settlement.ExecutionPlan memory p) internal returns (uint256[] memory b) {
        b = new uint256[](p.legs.length);
        for (uint256 i; i < b.length; ++i) {
            Order memory o = p.legs[i].signedOrder.order;
            bool sell = o.orderKind == 0;
            b[i] = quote(sell, p.legs[i].directWHSK + (i == 0 ? p.dexWHSK : 0));
        }
    }

    struct Snap {
        uint256 aW;
        uint256 aU;
        uint256 bW;
        uint256 bU;
        uint256 recipientU;
        uint256 treasuryU;
        uint256 settlementW;
        uint256 settlementU;
        uint256 dexW;
        uint256 dexU;
        uint256 filledA;
        uint256 filledB;
        bool executed;
    }

    function snap(Settlement.ExecutionPlan memory p) internal view returns (Snap memory x) {
        IERC20 w = IERC20(m.whsk);
        IERC20 u = IERC20(m.usdt);
        x.aW = w.balanceOf(vm.addr(A));
        x.aU = u.balanceOf(vm.addr(A));
        x.bW = w.balanceOf(vm.addr(B));
        x.bU = u.balanceOf(vm.addr(B));
        x.recipientU = u.balanceOf(RECIPIENT);
        x.treasuryU = u.balanceOf(TREASURY);
        x.settlementW = w.balanceOf(address(q));
        x.settlementU = u.balanceOf(address(q));
        x.dexW = w.balanceOf(address(dex));
        x.dexU = u.balanceOf(address(dex));
        x.filledA = q.filledAmount(q.orderHash(p.legs[0].signedOrder.order));
        x.filledB = q.filledAmount(q.orderHash(p.legs[1].signedOrder.order));
        x.executed = q.executedPlan(p.planId);
    }

    function assertUnchanged(Snap memory a, Snap memory b) internal pure {
        require(
            a.aW == b.aW && a.aU == b.aU && a.bW == b.bW && a.bU == b.bU && a.recipientU == b.recipientU
                && a.treasuryU == b.treasuryU && a.settlementW == b.settlementW && a.settlementU == b.settlementU
                && a.dexW == b.dexW && a.dexU == b.dexU,
            "balances moved"
        );
        require(a.filledA == b.filledA && a.filledB == b.filledB && a.filledA == 0 && a.filledB == 0, "filled moved");
        require(!b.executed, "plan marked executed");
    }

    /// Reverts with `err`, and leaves every balance, filled amount and the plan-executed flag untouched.
    function expectNoEffect(
        Settlement.ExecutionPlan memory p,
        uint256[] memory b,
        bytes4 err
    ) internal {
        Snap memory before_ = snap(p);
        vm.expectRevert(err);
        q.settleQuoted(p, b);
        assertUnchanged(before_, snap(p));
    }

    // --- 1. benchmarks still match ----------------------------------------------------------------

    /// Happy path, direct cross. Covers lines 21-25 (loop passes, no revert) and 31 (settle). Reaching
    /// Optimized and the balance moves below prove the call is forwarded to settle(plan).
    function testSettleQuotedDirectSucceedsWithCorrectBenchmarks() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory b = benchmarksFor(p);
        require(b[0] == 59_400_000 && b[1] == 60_600_000, "benchmarks");
        require(q.settleQuoted(p, b) == Settlement.Result.Optimized, "not optimized");
        // Same outcome as Settlement.t.sol testFuzzPartialBounds / testFullDirect: seller gets 60 USDT, buyer pays 60.
        require(IERC20(m.usdt).balanceOf(RECIPIENT) == 60e6, "recipient cash");
        require(IERC20(m.whsk).balanceOf(vm.addr(A)) == 2000 ether - 600 ether, "A whsk");
        require(IERC20(m.usdt).balanceOf(vm.addr(B)) == 2000e6 - 60e6, "B usdt");
        require(IERC20(m.whsk).balanceOf(vm.addr(B)) == 2000 ether + 600 ether, "B whsk");
        require(q.filledAmount(q.orderHash(p.legs[0].signedOrder.order)) == 600 ether, "filled A");
        require(q.filledAmount(q.orderHash(p.legs[1].signedOrder.order)) == 600 ether, "filled B");
        require(q.executedPlan(p.planId), "executed");
        clean();
    }

    /// Happy path, hybrid plan (direct + DEX remainder). Covers lines 26-29 (dexCashLimit equals the
    /// live quote for dexWHSK, so no revert) and 31. Same expected cash as Settlement.t.sol testHybridSell.
    function testSettleQuotedHybridSucceedsWithCorrectBenchmarksAndCashLimit() public {
        Settlement.ExecutionPlan memory p = hybrid();
        uint256[] memory b = benchmarksFor(p);
        require(b[0] == 99e6 && b[1] == 60_600_000, "benchmarks");
        require(p.dexCashLimit == 39_600_000, "limit");
        require(q.settleQuoted(p, b) == Settlement.Result.Optimized, "not optimized");
        require(IERC20(m.usdt).balanceOf(RECIPIENT) == 99_600_000, "recipient cash");
        require(q.filledAmount(q.orderHash(p.legs[0].signedOrder.order)) == 1000 ether, "filled A");
        require(IERC20(m.usdt).balanceOf(address(dex)) == 2000e6 - 39_600_000, "dex usdt");
        clean();
    }

    // --- 2. quote moved after the benchmarks were pinned ------------------------------------------

    /// Covers line 25 (i == 0). Exact-in rate drops 99 -> 98 after pinning. Without line 25 settle() would still
    /// return Optimized (direct 60 USDT >= new DEX quote 58.8), so expectRevert would fail.
    function testQuoteChangedOnPrimaryLegReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory b = benchmarksFor(p);
        dex.setRates(98, 101);
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    /// Covers line 25 (i == 1, the counterparty leg). Only the exact-out rate moves 101 -> 102. Proves every
    /// leg is re-quoted, not only leg 0. Without line 25 settle() would still return Optimized (buyer pays 60 USDT).
    function testQuoteChangedOnCounterpartyLegReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory b = benchmarksFor(p);
        dex.setRates(99, 102);
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    /// Covers line 25 on a hybrid plan: the primary size is direct + dex (1000 WHSK), so a rate move is caught.
    function testQuoteChangedOnHybridPlanReverts() public {
        Settlement.ExecutionPlan memory p = hybrid();
        uint256[] memory b = benchmarksFor(p);
        dex.setRates(98, 101);
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    /// Covers line 25 for a stale benchmark with an unchanged market: benchmark off by one wei.
    function testStaleBenchmarkWithUnchangedMarketReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory b = benchmarksFor(p);
        b[0] += 1;
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    // --- 3. other guards in settleQuoted itself ---------------------------------------------------

    /// Covers lines 26-29. Benchmarks are correct but dexCashLimit (1, the fixture default) differs from the live
    /// quote for dexWHSK (39.6 USDT). Without lines 26-29 settle() accepts limit 1 on a sell and succeeds.
    function testWrongDexCashLimitOnHybridReverts() public {
        Settlement.ExecutionPlan memory p = plan(true, 600 ether, 60e6, 400 ether);
        require(p.dexCashLimit == 1, "fixture limit");
        uint256[] memory b = benchmarksFor(p);
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    /// Covers lines 26-29 when the market moves only the DEX-side quote after the limit was pinned: pinned limit
    /// and leg-0 benchmark both come from 99; the rate then moves, so line 25 fires first. This asserts the
    /// combined behaviour (revert with QuoteChanged, nothing moved), not an additional guard.
    function testHybridRateMoveAfterPinningReverts() public {
        Settlement.ExecutionPlan memory p = hybrid();
        uint256[] memory b = benchmarksFor(p);
        dex.setRates(100, 101);
        expectNoEffect(p, b, QuotedRetailSettlement.QuoteChanged.selector);
    }

    /// Covers line 18, `msg.sender != operator`. Selector is InvalidPlan (not settle()'s Forbidden), so removing the
    /// operator check from settleQuoted changes the selector and the test fails.
    function testNonOperatorCallerReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory b = benchmarksFor(p);
        Snap memory before_ = snap(p);
        vm.prank(vm.addr(B));
        vm.expectRevert(Settlement.InvalidPlan.selector);
        q.settleQuoted(p, b);
        assertUnchanged(before_, snap(p));
    }

    /// Covers line 18, `benchmarks.length != plan.legs.length` (fewer benchmarks). Without it the loop checks leg 0
    /// only and settle() succeeds, so expectRevert fails.
    function testFewerBenchmarksThanLegsReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory full = benchmarksFor(p);
        uint256[] memory b = new uint256[](1);
        b[0] = full[0];
        expectNoEffect(p, b, Settlement.InvalidPlan.selector);
    }

    /// Covers line 18, `benchmarks.length != plan.legs.length` (more benchmarks). Without it plan.legs[2] is read
    /// out of bounds and the revert is a Panic, not InvalidPlan.
    function testMoreBenchmarksThanLegsReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        uint256[] memory full = benchmarksFor(p);
        uint256[] memory b = new uint256[](3);
        b[0] = full[0];
        b[1] = full[1];
        b[2] = full[1];
        expectNoEffect(p, b, Settlement.InvalidPlan.selector);
    }

    /// Covers line 19, `benchmarks.length > 8`. Nine legs with all-zero (wrong) benchmarks: with the guard the call
    /// reverts InvalidPlan; without it the loop would reach leg 0 first and revert QuoteChanged. (With correct
    /// benchmarks settle() rejects nine legs with the same selector, so wrong ones are needed to isolate this line.)
    function testNineLegsReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        Settlement.Leg[] memory legs = new Settlement.Leg[](9);
        for (uint256 i; i < 9; ++i) {
            legs[i] = p.legs[i % 2];
        }
        p.legs = legs;
        uint256[] memory b = new uint256[](9);
        Snap memory before_ = snap(direct());
        vm.expectRevert(Settlement.InvalidPlan.selector);
        q.settleQuoted(p, b);
        assertUnchanged(before_, snap(direct()));
    }

    /// Boundary for line 19: exactly eight legs is not rejected by the settleQuoted length guard. Eight legs
    /// with wrong benchmarks reaches the loop and reverts QuoteChanged (not InvalidPlan), so `> 8` is not `>= 8`.
    function testEightLegsPassesLengthGuard() public {
        Settlement.ExecutionPlan memory p = direct();
        Settlement.Leg[] memory legs = new Settlement.Leg[](8);
        for (uint256 i; i < 8; ++i) {
            legs[i] = p.legs[i % 2];
        }
        p.legs = legs;
        uint256[] memory b = new uint256[](8);
        vm.expectRevert(QuotedRetailSettlement.QuoteChanged.selector);
        q.settleQuoted(p, b);
    }

    /// Covers line 18, `benchmarks.length == 0` with an empty plan. NOTE: settle() also rejects an empty plan with
    /// InvalidPlan, so removing this clause is not detectable by selector. Kept as documentation of the path.
    function testEmptyPlanAndBenchmarksReverts() public {
        Settlement.ExecutionPlan memory p = direct();
        p.legs = new Settlement.Leg[](0);
        uint256[] memory b = new uint256[](0);
        vm.expectRevert(Settlement.InvalidPlan.selector);
        q.settleQuoted(p, b);
    }
}
