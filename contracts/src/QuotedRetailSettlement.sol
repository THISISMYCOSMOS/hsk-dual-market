// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

import {Settlement} from "./Settlement.sol";
import {Market} from "./Market.sol";
import {Order} from "./OrderValidation.sol";

/// Pin the inputs of the off-chain savings comparison again at transaction inclusion.
contract QuotedRetailSettlement is Settlement {
    error QuoteChanged();

    constructor(Market memory market, address admin_, address operator_, address feeRecipient_)
        Settlement(market, admin_, operator_, feeRecipient_)
    {}

    function settleQuoted(ExecutionPlan calldata plan, uint256[] calldata benchmarks) external returns (Result) {
        if (
            msg.sender != operator || benchmarks.length != plan.legs.length || benchmarks.length == 0
                || benchmarks.length > 8
        ) revert InvalidPlan();
        for (uint256 i; i < benchmarks.length; ++i) {
            Leg calldata leg = plan.legs[i];
            Order calldata o = leg.signedOrder.order;
            uint256 size = leg.directWHSK + (i == 0 ? plan.dexWHSK : 0);
            if (_quote(o.tokenIn, o.tokenOut, o.orderKind == 0, size) != benchmarks[i]) revert QuoteChanged();
            if (
                i == 0 && plan.dexWHSK != 0
                    && _quote(o.tokenIn, o.tokenOut, o.orderKind == 0, plan.dexWHSK) != plan.dexCashLimit
            ) revert QuoteChanged();
        }
        return settle(plan);
    }
}
