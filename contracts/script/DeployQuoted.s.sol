// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {DeployVm} from "./Deploy.s.sol";
import {QuotedRetailSettlement} from "../src/QuotedRetailSettlement.sol";
import {HSKMainnet, Market} from "../src/Market.sol";
import {IRouter, IQuoter} from "../interfaces/IHSKSwap.sol";

interface IDeploymentFeeOracle {
    function getL1FeeUpperBound(uint256 size) external view returns (uint256);
    function getOperatorFee(uint256 gasUsed) external view returns (uint256);
}

contract DeployQuoted {
    DeployVm constant vm = DeployVm(address(uint160(uint256(keccak256("hevm cheat code")))));

    function run() external returns (QuotedRetailSettlement deployed) {
        require(block.chainid == 177 || block.chainid == 133, "HSK mainnet or testnet required");
        address sender = vm.envAddress("DEPLOYER");
        address admin = vm.envAddress("PAUSE_ADMIN");
        address operator = vm.envAddress("SETTLEMENT_OPERATOR");
        address collector = vm.envAddress("FEE_RECIPIENT");
        uint256 limit = vm.envUint("DEPLOY_BUDGET_WEI");
        uint256 cap = vm.envUint("GAS_PRICE_CAP_WEI");
        require(sender.balance >= limit && limit > 0 && cap > 0 && tx.gasprice <= cap, "budget");
        require(sender != address(0) && admin != address(0) && operator != address(0) && collector != address(0), "roles");
        vm.startBroadcast(sender);
        uint256 start = gasleft();
        deployed = new QuotedRetailSettlement(_market(), admin, operator, collector);
        vm.stopBroadcast();
        uint256 gasBound = start - gasleft() + 100000;
        IDeploymentFeeOracle oracle = IDeploymentFeeOracle(0x420000000000000000000000000000000000000F);
        uint256 size = type(QuotedRetailSettlement).creationCode.length + 8 * 32 + 256;
        uint256 total = gasBound * cap + oracle.getL1FeeUpperBound(size) + oracle.getOperatorFee(gasBound);
        require(total <= limit, "deployment budget");
        require(deployed.admin() == admin && deployed.operator() == operator && deployed.feeRecipient() == collector && !deployed.paused(), "configuration");
    }

    /// Mainnet keeps the pinned market. Testnet takes the market from the environment; nothing is hardcoded.
    function _market() private view returns (Market memory) {
        if (block.chainid == 177) return HSKMainnet.market();
        Market memory m = Market(
            vm.envAddress("HSK_TESTNET_WHSK"),
            vm.envAddress("HSK_TESTNET_USDT"),
            vm.envAddress("HSK_TESTNET_POOL"),
            IRouter(vm.envAddress("HSK_TESTNET_ROUTER")),
            IQuoter(vm.envAddress("HSK_TESTNET_QUOTER"))
        );
        require(m.whsk != address(0) && m.usdt != address(0) && m.pool != address(0)
            && address(m.router) != address(0) && address(m.quoter) != address(0), "testnet market");
        return m;
    }
}
