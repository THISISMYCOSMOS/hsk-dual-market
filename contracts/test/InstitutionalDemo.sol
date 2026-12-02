// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {InstitutionalSettlement, IBatchToken} from "../src/InstitutionalSettlement.sol";

/// Disposable test balances. The bootstrapper distributes only newly issued fixture tokens.
/// Minting also grants the settlement contract an allowance; what the settlement may move is
/// limited by the institution's signed mandate and each counterparty's signature.
contract DemoDeliveryToken is IBatchToken {
    address private immutable issuer = msg.sender;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    function seed(address owner, address spender, uint256 amount) external {
        require(msg.sender == issuer);
        balanceOf[owner] += amount;
        allowance[owner][spender] += amount;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}

/// Deployed once per chain and reused by every demo run. Only the deploying operator can mint
/// test balances; it cannot settle without the institution's and counterparties' signatures.
contract InstitutionalDemo {
    InstitutionalSettlement public immutable settlement;
    DemoDeliveryToken public immutable asset;
    DemoDeliveryToken public immutable cash;
    address public immutable operator;

    constructor() {
        require(block.chainid == 133 || block.chainid == 31337);
        operator = msg.sender;
        asset = new DemoDeliveryToken();
        cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
    }

    function fund(address[] calldata wallets, uint256[] calldata assetAmounts, uint256[] calldata cashAmounts)
        external
    {
        require(msg.sender == operator && wallets.length == assetAmounts.length && wallets.length == cashAmounts.length);
        for (uint256 i; i < wallets.length; ++i) {
            if (assetAmounts[i] != 0) asset.seed(wallets[i], address(settlement), assetAmounts[i]);
            if (cashAmounts[i] != 0) cash.seed(wallets[i], address(settlement), cashAmounts[i]);
        }
    }
}
