// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
interface Vm {
    function addr(uint256 key) external pure returns (address);
    function sign(uint256 key, bytes32 digest) external pure returns (uint8 v, bytes32 r, bytes32 s);
    function expectRevert() external;
}
import {DemoDeliveryToken} from "./InstitutionalDemo.sol";
import {InstitutionalSettlement} from "../src/InstitutionalSettlement.sol";

/// The same four attack scenarios as MandateEnforcement.t.sol, written for the v2 contract
/// (`settle(Batch, signatures)`), where the initiator's key signs the whole batch and nothing
/// binds it to the terms of the original order. Each test expects a revert; on v2 none happens.
contract V2AttacksTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    DemoDeliveryToken asset;
    DemoDeliveryToken cash;
    InstitutionalSettlement settlement;

    function setUp() public {
        asset = new DemoDeliveryToken();
        cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
        asset.seed(vm.addr(1), address(settlement), 20000);
        for (uint256 k = 2; k <= 4; ++k) cash.seed(vm.addr(k), address(settlement), 2_000_000e6);
    }

    function relay(uint256 nonce, uint256 bQty, uint256 bCash, uint256 secondKey, uint256 cQty, uint256 cCash, bool shouldRevert)
        private
    {
        InstitutionalSettlement.Fill[] memory f = new InstitutionalSettlement.Fill[](2);
        f[0] = InstitutionalSettlement.Fill(vm.addr(2), bQty, bCash);
        f[1] = InstitutionalSettlement.Fill(vm.addr(secondKey), cQty, cCash);
        InstitutionalSettlement.Batch memory p =
            InstitutionalSettlement.Batch(bytes32(nonce), uint64(block.timestamp + 600), vm.addr(1), false, f);
        bytes32 id = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", settlement.digest(p)));
        bytes[] memory sigs = new bytes[](3);
        for (uint256 i; i < 3; ++i) {
            (uint8 v, bytes32 r, bytes32 s) = vm.sign(i == 2 ? secondKey : i + 1, id);
            sigs[i] = abi.encodePacked(r, s, v);
        }
        if (shouldRevert) vm.expectRevert();
        settlement.settle(p, sigs);
    }

    function testLimitBreachReverts() public {
        relay(1, 6000, 599400e6, 3, 4000, 397600e6, true); // C at $99.4 under the $99.5 floor
    }

    function testQuantityMismatchReverts() public {
        relay(1, 6000, 599400e6, 3, 3000, 299400e6, true); // 9,000 of the order's 10,000
    }

    function testUnpermittedCounterpartyReverts() public {
        relay(1, 6000, 599400e6, 4, 4000, 399200e6, true); // D was never permitted
    }

    function testSameIntentCannotSettleTwiceWithOtherFills() public {
        relay(1, 6000, 599400e6, 3, 4000, 399200e6, false);
        relay(2, 5000, 499500e6, 3, 5000, 499000e6, true);
    }
}
