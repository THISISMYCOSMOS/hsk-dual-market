// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {Vm} from "./Fixture.sol";
import {DemoDeliveryToken} from "./InstitutionalDemo.sol";
import {InstitutionalSettlement} from "../src/InstitutionalSettlement.sol";

/// Attacks by the operator that relays a settlement, against the institution's signed mandate:
/// a fill below the signed floor, a different total quantity, a counterparty the institution did
/// not permit or whose signature is forged, and a second settlement of the same private order.
/// scripts/integration/v2_attacks.sh runs the same four scenarios against the previous v2 contract,
/// where each of them settles.
contract MandateEnforcementTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    uint256 private constant A = 1;
    uint256 private constant B = 2;
    uint256 private constant C = 3;
    uint256 private constant D = 4;
    uint256 private constant FLOOR = 99_500_000;
    DemoDeliveryToken asset;
    DemoDeliveryToken cash;
    InstitutionalSettlement settlement;

    function setUp() public {
        asset = new DemoDeliveryToken();
        cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
        asset.seed(vm.addr(A), address(settlement), 20000);
        for (uint256 k = B; k <= D; ++k) cash.seed(vm.addr(k), address(settlement), 2_000_000e6);
    }

    function mandate() private view returns (InstitutionalSettlement.Mandate memory m) {
        address[] memory allowed = new address[](2);
        (allowed[0], allowed[1]) = (vm.addr(B), vm.addr(C));
        m = InstitutionalSettlement.Mandate(
            keccak256("original private order"), vm.addr(A), address(asset), address(cash), false, 10000, FLOOR,
            uint64(block.timestamp + 600), allowed
        );
    }

    function fill(uint256 key, uint256 qty, uint256 cashAmount) private pure returns (InstitutionalSettlement.Fill memory) {
        return InstitutionalSettlement.Fill(vm.addr(key), qty, cashAmount);
    }

    function pair(InstitutionalSettlement.Fill memory x, InstitutionalSettlement.Fill memory y)
        private
        pure
        returns (InstitutionalSettlement.Fill[] memory f)
    {
        f = new InstitutionalSettlement.Fill[](2);
        (f[0], f[1]) = (x, y);
    }

    function sign(uint256 key, bytes32 h) private pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, h);
        return abi.encodePacked(r, s, v);
    }

    /// The institution signs the mandate; each counterparty signs the exact fills.
    function relay(InstitutionalSettlement.Fill[] memory f, uint256 keyOne, uint256 keyTwo, bytes4 expected) private {
        InstitutionalSettlement.Mandate memory m = mandate();
        bytes32 id = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", settlement.digest(m, f)));
        bytes[] memory sigs = new bytes[](2);
        (sigs[0], sigs[1]) = (sign(keyOne, id), sign(keyTwo, id));
        bytes memory approval = sign(A, settlement.mandateHash(m));
        if (expected != bytes4(0)) vm.expectRevert(expected);
        settlement.settle(m, f, approval, sigs);
    }

    function testLimitBreachReverts() public {
        relay(pair(fill(B, 6000, 599400e6), fill(C, 4000, 397600e6)), B, C, InstitutionalSettlement.LimitPriceBreached.selector); // C at $99.4 < $99.5
    }

    function testQuantityMismatchReverts() public {
        relay(pair(fill(B, 6000, 599400e6), fill(C, 3000, 299400e6)), B, C, InstitutionalSettlement.QuantityMismatch.selector); // 9,000 of 10,000
    }

    function testUnpermittedCounterpartyReverts() public {
        relay(pair(fill(B, 6000, 599400e6), fill(D, 4000, 399200e6)), B, D, InstitutionalSettlement.CounterpartyNotPermitted.selector);
    }

    function testForgedCounterpartySignatureReverts() public {
        relay(pair(fill(B, 6000, 599400e6), fill(C, 4000, 399200e6)), B, D, InstitutionalSettlement.Unauthorized.selector); // C's signature made by D
    }

    function testSameIntentCannotSettleTwiceWithOtherFills() public {
        relay(pair(fill(B, 6000, 599400e6), fill(C, 4000, 399200e6)), B, C, bytes4(0));
        // Same signed order, different valid fills: the intent is used up.
        relay(pair(fill(B, 5000, 499500e6), fill(C, 5000, 499000e6)), B, C, InstitutionalSettlement.InvalidBatch.selector);
    }
}
