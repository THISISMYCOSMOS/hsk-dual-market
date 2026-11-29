// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {Vm} from "./Fixture.sol";
import {DemoDeliveryToken} from "./InstitutionalDemo.sol";
import {InstitutionalSettlement} from "../src/InstitutionalSettlement.sol";

contract InstitutionalSettlementTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    DemoDeliveryToken asset;
    DemoDeliveryToken cash;
    InstitutionalSettlement settlement;
    address seller;
    address b;
    address c;

    function setUp() public {
        asset = new DemoDeliveryToken();
        cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
        (seller, b, c) = (vm.addr(1), vm.addr(2), vm.addr(3));
        asset.seed(seller, address(settlement), 10000);
        cash.seed(b, address(settlement), 599400e6);
    }

    function batch() private view returns (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) {
        InstitutionalSettlement.Fill[] memory fills = new InstitutionalSettlement.Fill[](2);
        fills[0] = InstitutionalSettlement.Fill(b, 6000, 599400e6);
        fills[1] = InstitutionalSettlement.Fill(c, 4000, 399200e6);
        p = InstitutionalSettlement.Batch(bytes32(uint256(1)), uint64(block.timestamp + 60), seller, false, fills);
        bytes32 digest = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", settlement.digest(p)));
        sigs = new bytes[](3);
        for (uint256 i; i < 3; ++i) {
            (uint8 v, bytes32 r, bytes32 s) = vm.sign(i + 1, digest);
            sigs[i] = abi.encodePacked(r, s, v);
        }
    }

    function testAllLegsAndDuplicate() public {
        cash.seed(c, address(settlement), 399200e6);
        (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) = batch();
        settlement.settle(p, sigs);
        require(asset.balanceOf(b) == 6000 && asset.balanceOf(c) == 4000 && cash.balanceOf(seller) == 998600e6);
        vm.expectRevert(InstitutionalSettlement.InvalidBatch.selector);
        settlement.settle(p, sigs);
    }

    function testLastLegFailureRollsBackFirst() public {
        (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) = batch();
        vm.expectRevert();
        settlement.settle(p, sigs);
        require(!settlement.used(settlement.digest(p)) && asset.balanceOf(seller) == 10000);
        require(cash.balanceOf(b) == 599400e6 && cash.balanceOf(seller) == 0 && asset.balanceOf(b) == 0);
    }

    function testChangingPriceInvalidatesAuthorization() public {
        (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) = batch();
        p.fills[0].cash += 1;
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(p, sigs);
    }

    function testDirectionIsSigned() public {
        (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) = batch();
        p.buysAsset = true;
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(p, sigs);
    }

    function testExpiryAndDomain() public {
        (InstitutionalSettlement.Batch memory p, bytes[] memory sigs) = batch();
        vm.chainId(block.chainid + 1);
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(p, sigs);
        vm.warp(p.deadline + 1);
        vm.expectRevert(InstitutionalSettlement.InvalidBatch.selector);
        settlement.settle(p, sigs);
    }
}
