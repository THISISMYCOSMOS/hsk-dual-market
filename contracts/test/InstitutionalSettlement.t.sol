// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {Vm} from "./Fixture.sol";
import {DemoDeliveryToken, InstitutionalDemo} from "./InstitutionalDemo.sol";
import {InstitutionalSettlement} from "../src/InstitutionalSettlement.sol";

/// Proposal case 3-3: institution A sells 10,000 of asset X; B bids 6,000 at $99.9 and C 4,000 at $99.8.
/// Cash is in micro-USD. A's signed floor is $99.5. The operator key (9) only relays.
contract InstitutionalSettlementTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    uint256 private constant A = 1;
    uint256 private constant B = 2;
    uint256 private constant C = 3;
    uint256 private constant D = 4;
    uint256 private constant OPERATOR = 9;
    uint256 private constant FLOOR = 99_500_000;
    DemoDeliveryToken asset;
    DemoDeliveryToken cash;
    InstitutionalSettlement settlement;
    address seller;
    address b;
    address c;
    address d;

    function setUp() public {
        asset = new DemoDeliveryToken();
        cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
        (seller, b, c, d) = (vm.addr(A), vm.addr(B), vm.addr(C), vm.addr(D));
        asset.seed(seller, address(settlement), 10000);
        cash.seed(b, address(settlement), 599400e6);
        cash.seed(d, address(settlement), 1_000_000e6);
    }

    function mandate() private view returns (InstitutionalSettlement.Mandate memory m) {
        address[] memory allowed = new address[](2);
        (allowed[0], allowed[1]) = (b, c);
        m = InstitutionalSettlement.Mandate(
            keccak256("original private order"),
            seller,
            address(asset),
            address(cash),
            false,
            10000,
            FLOOR,
            uint64(block.timestamp + 600),
            allowed
        );
    }

    function fills(uint256 bQty, uint256 bCash, uint256 cQty, uint256 cCash)
        private
        view
        returns (InstitutionalSettlement.Fill[] memory f)
    {
        f = new InstitutionalSettlement.Fill[](2);
        f[0] = InstitutionalSettlement.Fill(b, bQty, bCash);
        f[1] = InstitutionalSettlement.Fill(c, cQty, cCash);
    }

    function approvedFills() private view returns (InstitutionalSettlement.Fill[] memory) {
        return fills(6000, 599400e6, 4000, 399200e6);
    }

    function sig(uint256 key, bytes32 h) private pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, h);
        return abi.encodePacked(r, s, v);
    }

    function institutionSig(uint256 key, InstitutionalSettlement.Mandate memory m) private view returns (bytes memory) {
        return sig(key, settlement.mandateHash(m));
    }

    /// Counterparties sign the fills exactly as submitted, so only the institution's limits can reject them.
    function counterpartySigs(
        InstitutionalSettlement.Mandate memory m,
        InstitutionalSettlement.Fill[] memory f,
        uint256[] memory keys
    ) private view returns (bytes[] memory sigs) {
        bytes32 h = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", settlement.digest(m, f)));
        sigs = new bytes[](keys.length);
        for (uint256 i; i < keys.length; ++i) sigs[i] = sig(keys[i], h);
    }

    function bc() private pure returns (uint256[] memory keys) {
        keys = new uint256[](2);
        (keys[0], keys[1]) = (B, C);
    }

    function settleAs(
        InstitutionalSettlement.Mandate memory signedMandate,
        InstitutionalSettlement.Mandate memory submitted,
        InstitutionalSettlement.Fill[] memory f,
        uint256 institutionKey
    ) private {
        bytes memory approval = institutionSig(institutionKey, signedMandate);
        bytes[] memory sigs = counterpartySigs(submitted, f, bc());
        vm.prank(vm.addr(OPERATOR));
        settlement.settle(submitted, f, approval, sigs);
    }

    function testApprovedTermsSettleOnceAndMatchProposal() public {
        cash.seed(c, address(settlement), 399200e6);
        InstitutionalSettlement.Mandate memory m = mandate();
        settleAs(m, m, approvedFills(), A);
        require(asset.balanceOf(b) == 6000 && asset.balanceOf(c) == 4000 && asset.balanceOf(seller) == 0);
        require(cash.balanceOf(seller) == 998600e6 && settlement.used(m.intent));
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, approvedFills(), bc());
        vm.expectRevert(InstitutionalSettlement.InvalidBatch.selector);
        settlement.settle(m, approvedFills(), approval, sigs);
    }

    function testFillPriceBelowSignedFloorReverts() public {
        cash.seed(c, address(settlement), 399200e6);
        InstitutionalSettlement.Mandate memory m = mandate();
        // C at $99.4 < $99.5 floor. Quantity, expiry, signer and counterparties are unchanged.
        InstitutionalSettlement.Fill[] memory f = fills(6000, 599400e6, 4000, 397600e6);
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.expectRevert(InstitutionalSettlement.LimitPriceBreached.selector);
        settlement.settle(m, f, approval, sigs);
    }

    function testOperatorCannotLowerSignedFloor() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Mandate memory lowered = mandate();
        lowered.limitPrice = 99_000_000;
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(lowered, f, bc());
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(lowered, f, approval, sigs);
    }

    function testFilledQuantityMustEqualSignedQuantity() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        // 9,000 instead of the signed full 10,000, at approved prices.
        InstitutionalSettlement.Fill[] memory f = fills(6000, 599400e6, 3000, 299400e6);
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.expectRevert(InstitutionalSettlement.QuantityMismatch.selector);
        settlement.settle(m, f, approval, sigs);
        InstitutionalSettlement.Mandate memory smaller = mandate();
        smaller.qty = 9000;
        sigs = counterpartySigs(smaller, f, bc());
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(smaller, f, approval, sigs);
    }

    function testExpiredMandateReverts() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.warp(m.expiry + 1);
        vm.expectRevert(InstitutionalSettlement.Expired.selector);
        settlement.settle(m, f, approval, sigs);
        InstitutionalSettlement.Mandate memory extended = mandate();
        extended.expiry = m.expiry + 600;
        sigs = counterpartySigs(extended, f, bc());
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(extended, f, approval, sigs);
    }

    function testOperatorKeyCannotAuthorizeInstitution() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        bytes memory operatorApproval = institutionSig(OPERATOR, m);
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(m, f, operatorApproval, sigs);
        // Naming the operator as the institution changes the signed terms as well.
        InstitutionalSettlement.Mandate memory renamed = mandate();
        renamed.institution = vm.addr(OPERATOR);
        sigs = counterpartySigs(renamed, f, bc());
        bytes memory approval = institutionSig(A, m);
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(renamed, f, approval, sigs);
    }

    function testUnapprovedCounterpartyReverts() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = new InstitutionalSettlement.Fill[](2);
        f[0] = InstitutionalSettlement.Fill(b, 6000, 599400e6);
        f[1] = InstitutionalSettlement.Fill(d, 4000, 398400e6);
        uint256[] memory keys = new uint256[](2);
        (keys[0], keys[1]) = (B, D);
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, keys);
        vm.expectRevert(InstitutionalSettlement.CounterpartyNotPermitted.selector);
        settlement.settle(m, f, approval, sigs);
    }

    function testCounterpartySignatureBindsFills() public {
        cash.seed(c, address(settlement), 399200e6);
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        f[0].cash += 1;
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(m, f, approval, sigs);
    }

    function testLastLegFailureRollsBackFirst() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.expectRevert();
        settlement.settle(m, f, approval, sigs);
        require(!settlement.used(m.intent) && asset.balanceOf(seller) == 10000);
        require(cash.balanceOf(b) == 599400e6 && cash.balanceOf(seller) == 0 && asset.balanceOf(b) == 0);
    }

    function testDirectionIsSigned() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Mandate memory flipped = mandate();
        flipped.buysAsset = true;
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(flipped, f, bc());
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(flipped, f, approval, sigs);
    }

    function testBuyCeilingIsEnforced() public {
        asset.seed(b, address(settlement), 6000);
        asset.seed(c, address(settlement), 4000);
        cash.seed(seller, address(settlement), 1_010_000e6);
        InstitutionalSettlement.Mandate memory m = mandate();
        m.buysAsset = true;
        m.limitPrice = 100_500_000;
        // C asks $100.6 above the $100.5 ceiling.
        InstitutionalSettlement.Fill[] memory f = fills(6000, 600600e6, 4000, 402400e6);
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.expectRevert(InstitutionalSettlement.LimitPriceBreached.selector);
        settlement.settle(m, f, approval, sigs);
        f = fills(6000, 600600e6, 4000, 400800e6);
        settlement.settle(m, f, approval, counterpartySigs(m, f, bc()));
        // setUp already minted 10,000 to the institution; the purchase adds 10,000.
        require(asset.balanceOf(seller) == 20000 && cash.balanceOf(c) == 400800e6);
    }

    function testExpiryAndDomain() public {
        InstitutionalSettlement.Mandate memory m = mandate();
        InstitutionalSettlement.Fill[] memory f = approvedFills();
        bytes memory approval = institutionSig(A, m);
        bytes[] memory sigs = counterpartySigs(m, f, bc());
        vm.chainId(block.chainid + 1);
        vm.expectRevert(InstitutionalSettlement.Unauthorized.selector);
        settlement.settle(m, f, approval, sigs);
    }

    function testDemoDeploymentIsReusableAndOperatorFunded() public {
        vm.chainId(31337);
        vm.prank(vm.addr(OPERATOR));
        InstitutionalDemo demo = new InstitutionalDemo();
        address[] memory wallets = new address[](1);
        uint256[] memory assets = new uint256[](1);
        uint256[] memory cashes = new uint256[](1);
        (wallets[0], assets[0]) = (seller, 10000);
        vm.expectRevert();
        demo.fund(wallets, assets, cashes);
        vm.prank(vm.addr(OPERATOR));
        demo.fund(wallets, assets, cashes);
        vm.prank(vm.addr(OPERATOR));
        demo.fund(wallets, assets, cashes);
        require(demo.asset().balanceOf(seller) == 20000 && address(demo.settlement().asset()) == address(demo.asset()));
    }
}
