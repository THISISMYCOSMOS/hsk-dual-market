// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;
import {QuotedRetailSettlement} from "../src/QuotedRetailSettlement.sol";
import {Market} from "../src/Market.sol";
import {IERC20, IRouter, IQuoter} from "../interfaces/IHSKSwap.sol";

/// HashKey testnet (133) only. There is no official testnet USDT, so this script deploys a
/// clearly named test stablecoin, opens a WHSK/tUSDT 0.30% pool on the testnet HSKSwap factory,
/// seeds it, and deploys QuotedRetailSettlement against that market.
/// Every amount, tick and liquidity value is computed off-chain from the live balance (a fixed
/// ratio of it, never the whole faucet amount) and passed in through the environment.
interface RetailTestnetVm {
    function envAddress(string calldata name) external view returns (address);
    function envUint(string calldata name) external view returns (uint256);
    function envInt(string calldata name) external view returns (int256);
    function envAddress(string calldata name, string calldata delim) external view returns (address[] memory);
    function startBroadcast(address sender) external;
    function stopBroadcast() external;
}

interface IWrappedHSK {
    function deposit() external payable;
}

interface IPoolFactory {
    function createPool(address a, address b, uint24 fee) external returns (address);
}

interface ISeedPool {
    function initialize(uint160 sqrtPriceX96) external;
    function mint(address recipient, int24 lower, int24 upper, uint128 amount, bytes calldata data)
        external
        returns (uint256, uint256);
    function token0() external view returns (address);
    function token1() external view returns (address);
}

/// Test-only stablecoin. Not USDT and has no value. Only the deployer can mint.
contract TestUSDT {
    string public constant name = "OptiMarket Test USDT (HashKey testnet only)";
    string public constant symbol = "tUSDT";
    uint8 public constant decimals = 6;
    address public immutable minter;
    uint256 public totalSupply;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    constructor(address minter_) {
        minter = minter_;
    }

    function mint(address to, uint256 value) external {
        require(msg.sender == minter, "minter");
        totalSupply += value;
        balanceOf[to] += value;
        emit Transfer(address(0), to, value);
    }

    function approve(address spender, uint256 value) external returns (bool) {
        allowance[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function transfer(address to, uint256 value) external returns (bool) {
        _move(msg.sender, to, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) external returns (bool) {
        uint256 allowed = allowance[from][msg.sender];
        require(allowed >= value, "allowance");
        if (allowed != type(uint256).max) allowance[from][msg.sender] = allowed - value;
        _move(from, to, value);
        return true;
    }

    function _move(address from, address to, uint256 value) private {
        require(balanceOf[from] >= value, "balance");
        balanceOf[from] -= value;
        balanceOf[to] += value;
        emit Transfer(from, to, value);
    }
}

/// Pays the pool from the owner's approved balances during mint. The position belongs to the owner.
contract SeedLiquidity {
    address public immutable owner;
    address private active;

    constructor(address owner_) {
        owner = owner_;
    }

    function provide(address pool, int24 lower, int24 upper, uint128 liquidity) external {
        require(msg.sender == owner, "owner");
        active = pool;
        ISeedPool(pool).mint(owner, lower, upper, liquidity, "");
        active = address(0);
    }

    function uniswapV3MintCallback(uint256 amount0, uint256 amount1, bytes calldata) external {
        require(msg.sender == active && active != address(0), "pool");
        if (amount0 > 0) require(IERC20(ISeedPool(active).token0()).transferFrom(owner, active, amount0));
        if (amount1 > 0) require(IERC20(ISeedPool(active).token1()).transferFrom(owner, active, amount1));
    }
}

contract DeployRetailTestnet {
    RetailTestnetVm constant vm = RetailTestnetVm(address(uint160(uint256(keccak256("hevm cheat code")))));
    uint24 constant FEE = 3000;

    struct Deployed {
        address tusdt;
        address pool;
        address settlement;
        address seeder;
    }

    function run() external returns (Deployed memory d) {
        require(block.chainid == 133, "HSK testnet only");
        address deployer = vm.envAddress("DEPLOYER");
        address whsk = vm.envAddress("HSK_TESTNET_WHSK");
        IRouter router = IRouter(vm.envAddress("HSK_TESTNET_ROUTER"));
        IQuoter quoter = IQuoter(vm.envAddress("HSK_TESTNET_QUOTER"));
        uint256 wrapWei = vm.envUint("SEED_WHSK_WEI");
        uint256 seedUsdt = vm.envUint("SEED_TUSDT_RAW");
        uint256 traderUsdt = vm.envUint("TRADER_TUSDT_RAW");
        address[] memory traders = vm.envAddress("TRADERS", ",");
        uint160 sqrtPrice = uint160(vm.envUint("SQRT_PRICE_X96"));
        int24 lower = int24(vm.envInt("TICK_LOWER"));
        int24 upper = int24(vm.envInt("TICK_UPPER"));
        uint128 liquidity = uint128(vm.envUint("LIQUIDITY"));
        // The off-chain sqrt price assumed this token order; refuse if the deployment differs.
        address expectedTusdt = vm.envAddress("TUSDT_EXPECTED");
        require(router.factory() == quoter.factory(), "factory");
        require(wrapWei > 0 && wrapWei < deployer.balance, "ratio");

        vm.startBroadcast(deployer);
        TestUSDT tusdt = new TestUSDT(deployer);
        require(address(tusdt) == expectedTusdt, "tUSDT address");
        SeedLiquidity seeder = new SeedLiquidity(deployer);
        tusdt.mint(deployer, seedUsdt + traderUsdt * traders.length);
        IWrappedHSK(whsk).deposit{value: wrapWei}();
        address pool = IPoolFactory(router.factory()).createPool(whsk, address(tusdt), FEE);
        ISeedPool(pool).initialize(sqrtPrice);
        IERC20(whsk).approve(address(seeder), wrapWei);
        tusdt.approve(address(seeder), seedUsdt);
        seeder.provide(pool, lower, upper, liquidity);
        for (uint256 i; i < traders.length; i++) {
            tusdt.transfer(traders[i], traderUsdt);
        }
        QuotedRetailSettlement settlement =
            new QuotedRetailSettlement(Market(whsk, address(tusdt), pool, router, quoter), deployer, deployer, deployer);
        vm.stopBroadcast();

        require(settlement.pool() == pool && settlement.usdt() == address(tusdt) && settlement.whsk() == whsk, "market");
        require(settlement.operator() == deployer && !settlement.paused(), "roles");
        d = Deployed(address(tusdt), pool, address(settlement), address(seeder));
    }
}
