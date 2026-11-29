// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {InstitutionalSettlement, IBatchToken} from "../src/InstitutionalSettlement.sol";

/// Disposable test balances. The bootstrapper distributes only newly issued fixture tokens.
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

contract InstitutionalDemo {
    InstitutionalSettlement public immutable settlement;

    constructor(address initiator, address[] memory counterparties, bool buysAsset) {
        require(block.chainid == 133 || block.chainid == 31337);
        DemoDeliveryToken asset = new DemoDeliveryToken();
        DemoDeliveryToken cash = new DemoDeliveryToken();
        settlement = new InstitutionalSettlement(asset, cash);
        if (buysAsset) cash.seed(initiator, address(settlement), 1000000e6);
        else asset.seed(initiator, address(settlement), 100000);
        for (uint256 i; i < counterparties.length; ++i) {
            if (buysAsset) asset.seed(counterparties[i], address(settlement), 100000);
            else cash.seed(counterparties[i], address(settlement), 1000000e6);
        }
    }
}
