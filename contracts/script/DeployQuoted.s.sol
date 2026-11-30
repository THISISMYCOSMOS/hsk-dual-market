// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {DeployVm} from "./Deploy.s.sol";
import {QuotedRetailSettlement} from "../src/QuotedRetailSettlement.sol";
import {HSKMainnet, HSKTestnet, Market} from "../src/Market.sol";

contract DeployQuoted {
    DeployVm constant vm = DeployVm(address(uint160(uint256(keccak256("hevm cheat code")))));

    /// 177: the pinned mainnet market. 133: HSKSwap testnet periphery plus the test USDT and
    /// WHSK/USDT 0.3% pool from DeployTestnetMarket (TESTNET_USDT, TESTNET_POOL).
    function run() external returns (QuotedRetailSettlement deployed) {
        Market memory market;
        if (block.chainid == 177) {
            market = HSKMainnet.market();
        } else if (block.chainid == 133) {
            market = HSKTestnet.market(vm.envAddress("TESTNET_USDT"), vm.envAddress("TESTNET_POOL"));
        } else {
            revert("HSK mainnet or testnet required");
        }
        address sender = vm.envAddress("DEPLOYER");
        address admin = vm.envAddress("PAUSE_ADMIN");
        address operator = vm.envAddress("SETTLEMENT_OPERATOR");
        address collector = vm.envAddress("FEE_RECIPIENT");
        uint256 limit = vm.envUint("DEPLOY_BUDGET_WEI");
        uint256 cap = vm.envUint("GAS_PRICE_CAP_WEI");
        require(sender.balance >= limit && limit > 0 && cap > 0 && tx.gasprice <= cap, "budget");
        vm.startBroadcast(sender);
        uint256 start = gasleft();
        deployed = new QuotedRetailSettlement(market, admin, operator, collector);
        vm.stopBroadcast();
        require((start - gasleft() + 100000) * cap <= limit, "deployment budget");
    }
}
