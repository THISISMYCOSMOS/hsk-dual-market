// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

import {HSKTestnet} from "../src/Market.sol";

interface TestnetVm {
    function envAddress(string calldata name) external view returns (address);
    function envUint(string calldata name) external view returns (uint256);
    function envOr(string calldata name, address fallback_) external view returns (address);
    function envOr(string calldata name, uint256 fallback_) external view returns (uint256);
    function startBroadcast(address sender) external;
    function stopBroadcast() external;
}

interface IWHSK {
    function deposit() external payable;
    function transfer(address to, uint256 value) external returns (bool);
    function balanceOf(address owner) external view returns (uint256);
}

interface IPoolFactory {
    function getPool(address, address, uint24) external view returns (address);
    function createPool(address, address, uint24) external returns (address);
}

interface IPool {
    function token0() external view returns (address);
    function token1() external view returns (address);
    function initialize(uint160 sqrtPriceX96) external;
    function mint(address recipient, int24 tickLower, int24 tickUpper, uint128 amount, bytes calldata data)
        external
        returns (uint256 amount0, uint256 amount1);
}

/// Test-only USDT stand-in for HSK testnet: 6 decimals, minted by its deployer. No value.
contract TestUSDT {
    string public constant name = "HSK Dual-Market Test USDT";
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
        _transfer(msg.sender, to, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) external returns (bool) {
        uint256 allowed = allowance[from][msg.sender];
        if (allowed != type(uint256).max) {
            require(allowed >= value, "allowance");
            allowance[from][msg.sender] = allowed - value;
        }
        _transfer(from, to, value);
        return true;
    }

    function _transfer(address from, address to, uint256 value) private {
        require(balanceOf[from] >= value, "balance");
        balanceOf[from] -= value;
        balanceOf[to] += value;
        emit Transfer(from, to, value);
    }
}

/// Adds one full-range position from tokens sent to it, pays the pool in the mint callback,
/// and returns everything unused to the owner. Holds no funds after seed().
contract LiquiditySeeder {
    int24 internal constant FULL_RANGE = 887220; // largest multiple of tick spacing 60
    address public immutable owner;
    address private active;

    constructor(address owner_) {
        owner = owner_;
    }

    function seed(IPool pool, uint160 sqrtPriceX96) external returns (uint128 liquidity) {
        require(msg.sender == owner, "owner");
        address t0 = pool.token0();
        address t1 = pool.token1();
        uint256 b0 = IWHSK(t0).balanceOf(address(this));
        uint256 b1 = IWHSK(t1).balanceOf(address(this));
        // Full range: amount0 ~ L / sqrtP, amount1 ~ L * sqrtP. Keep 1% for rounding.
        uint256 l0 = b0 * sqrtPriceX96 / 2 ** 96;
        uint256 l1 = b1 * 2 ** 96 / sqrtPriceX96;
        uint256 l = (l0 < l1 ? l0 : l1) * 99 / 100;
        require(l > 0 && l <= type(uint128).max, "liquidity");
        liquidity = uint128(l);
        active = address(pool);
        pool.mint(owner, -FULL_RANGE, FULL_RANGE, liquidity, "");
        active = address(0);
        _refund(t0);
        _refund(t1);
    }

    function uniswapV3MintCallback(uint256 owed0, uint256 owed1, bytes calldata) external {
        require(msg.sender == active && active != address(0), "pool");
        if (owed0 > 0) require(IWHSK(IPool(msg.sender).token0()).transfer(msg.sender, owed0), "pay0");
        if (owed1 > 0) require(IWHSK(IPool(msg.sender).token1()).transfer(msg.sender, owed1), "pay1");
    }

    function _refund(address token) private {
        uint256 left = IWHSK(token).balanceOf(address(this));
        if (left > 0) require(IWHSK(token).transfer(owner, left), "refund");
    }
}

/// HSK testnet (133) retail market: test USDT + WHSK/tUSDT 0.3% pool on the testnet HSKSwap
/// factory, initialized at USDT_MICRO_PER_WHSK and seeded with LIQUIDITY_WHSK of wrapped HSK.
/// Optional: MINT_TO receives MINT_USDT_MICRO test USDT (e.g. the buyer test wallet).
contract DeployTestnetMarket {
    TestnetVm constant vm = TestnetVm(address(uint160(uint256(keccak256("hevm cheat code")))));
    uint24 constant FEE = 3000;

    function run() external returns (address usdt, address pool, uint128 liquidity) {
        require(block.chainid == 133, "HSK testnet required");
        address sender = vm.envAddress("DEPLOYER");
        uint256 price = vm.envUint("USDT_MICRO_PER_WHSK"); // micro-USDT per 1 WHSK
        uint256 whskAmount = vm.envUint("LIQUIDITY_WHSK"); // wei of HSK to wrap and deposit
        address mintTo = vm.envOr("MINT_TO", address(0));
        uint256 mintAmount = vm.envOr("MINT_USDT_MICRO", uint256(0));
        require(price > 0 && whskAmount > 0 && sender.balance > whskAmount, "inputs");
        IPoolFactory factory = IPoolFactory(HSKTestnet.FACTORY);

        vm.startBroadcast(sender);
        TestUSDT token = new TestUSDT(sender);
        usdt = address(token);
        pool = factory.createPool(HSKTestnet.WHSK, usdt, FEE);
        bool whskFirst = IPool(pool).token0() == HSKTestnet.WHSK;
        // token1/token0 in raw units: WHSK has 18 decimals, tUSDT 6.
        uint160 sqrtPriceX96 =
            uint160(whskFirst ? sqrt(price * 2 ** 192 / 1e18) : sqrt(uint256(1e18) * 2 ** 192 / price));
        IPool(pool).initialize(sqrtPriceX96);
        LiquiditySeeder seeder = new LiquiditySeeder(sender);
        IWHSK(HSKTestnet.WHSK).deposit{value: whskAmount}();
        require(IWHSK(HSKTestnet.WHSK).transfer(address(seeder), whskAmount), "wrap");
        token.mint(address(seeder), whskAmount * price / 1e18 * 101 / 100 + 1);
        liquidity = seeder.seed(IPool(pool), sqrtPriceX96);
        if (mintTo != address(0) && mintAmount > 0) token.mint(mintTo, mintAmount);
        vm.stopBroadcast();
        require(factory.getPool(HSKTestnet.WHSK, usdt, FEE) == pool, "pool");
    }

    function sqrt(uint256 x) internal pure returns (uint256 y) {
        if (x == 0) return 0;
        uint256 z = (x + 1) / 2;
        y = x;
        while (z < y) {
            y = z;
            z = (x / z + z) / 2;
        }
    }
}
