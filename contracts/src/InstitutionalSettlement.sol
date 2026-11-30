// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

interface IBatchToken {
    function balanceOf(address owner) external view returns (uint256);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

/// Test-token delivery versus payment.
/// The institution's own key signs an EIP-712 mandate with the terms of its original private order:
/// asset, side, full quantity, limit price, expiry and the counterparties it permits. The contract
/// settles only fills inside that mandate, so the operator that relays the transaction cannot change
/// the approved price, quantity, expiry or counterparty set. Each counterparty signs the exact fills.
contract InstitutionalSettlement {
    struct Mandate {
        bytes32 intent; // commitment hash of the institution's original private order
        address institution;
        address asset;
        address cashToken;
        bool buysAsset;
        uint256 qty; // full-fill quantity, asset base units
        uint256 limitPrice; // cash base units per asset unit: sale floor or purchase ceiling
        uint64 expiry;
        address[] counterparties; // trading permission
    }

    struct Fill {
        address counterparty;
        uint256 qty;
        uint256 cash;
    }

    bytes32 public constant MANDATE_TYPEHASH = keccak256(
        "Mandate(bytes32 intent,address institution,address asset,address cashToken,bool buysAsset,uint256 qty,uint256 limitPrice,uint64 expiry,address[] counterparties)"
    );
    bytes32 private constant DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");
    bytes32 private constant NAME_HASH = keccak256("HSK Institutional Settlement");
    bytes32 private constant VERSION_HASH = keccak256("1");
    uint256 private constant HALF_N = 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;

    IBatchToken public immutable asset;
    IBatchToken public immutable cashToken;
    /// Settled original orders, keyed by the intent commitment the institution signed.
    mapping(bytes32 => bool) public used;
    bool private entered;

    event Settled(bytes32 indexed intent, bytes32 digest);

    error InvalidBatch();
    error Unauthorized();
    error TransferFailed();
    error Expired();
    error QuantityMismatch();
    error LimitPriceBreached();
    error CounterpartyNotPermitted();

    constructor(IBatchToken asset_, IBatchToken cash_) {
        if (address(asset_) == address(cash_) || address(asset_).code.length == 0 || address(cash_).code.length == 0) {
            revert InvalidBatch();
        }
        asset = asset_;
        cashToken = cash_;
    }

    function domainSeparator() public view returns (bytes32) {
        return keccak256(abi.encode(DOMAIN_TYPEHASH, NAME_HASH, VERSION_HASH, block.chainid, address(this)));
    }

    /// EIP-712 digest the institution signs.
    function mandateHash(Mandate calldata m) public view returns (bytes32) {
        bytes32 structHash = keccak256(
            abi.encode(
                MANDATE_TYPEHASH,
                m.intent,
                m.institution,
                m.asset,
                m.cashToken,
                m.buysAsset,
                m.qty,
                m.limitPrice,
                m.expiry,
                keccak256(abi.encodePacked(m.counterparties))
            )
        );
        return keccak256(abi.encodePacked("\x19\x01", domainSeparator(), structHash));
    }

    /// Final fills, bound to the signed mandate. Counterparties sign this with personal_sign.
    function digest(Mandate calldata m, Fill[] calldata fills) public view returns (bytes32) {
        return keccak256(abi.encode("HSK final institutional fills v3", block.chainid, address(this), mandateHash(m), fills));
    }

    function settle(
        Mandate calldata m,
        Fill[] calldata fills,
        bytes calldata institutionSignature,
        bytes[] calldata counterpartySignatures
    ) external {
        if (
            entered || used[m.intent] || fills.length == 0 || fills.length > 4
                || counterpartySignatures.length != fills.length || m.asset != address(asset)
                || m.cashToken != address(cashToken)
        ) revert InvalidBatch();
        if (block.timestamp > m.expiry) revert Expired();
        verify(mandateHash(m), institutionSignature, m.institution);
        bytes32 id = digest(m, fills);
        bytes32 message = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", id));
        uint256 total;
        for (uint256 i; i < fills.length; ++i) {
            Fill calldata f = fills[i];
            if (f.counterparty == m.institution || f.qty == 0 || f.cash == 0) revert InvalidBatch();
            for (uint256 j; j < i; ++j) if (f.counterparty == fills[j].counterparty) revert InvalidBatch();
            if (!permitted(m.counterparties, f.counterparty)) revert CounterpartyNotPermitted();
            if (m.buysAsset ? f.cash > f.qty * m.limitPrice : f.cash < f.qty * m.limitPrice) {
                revert LimitPriceBreached();
            }
            verify(message, counterpartySignatures[i], f.counterparty);
            total += f.qty;
        }
        if (total != m.qty) revert QuantityMismatch();
        entered = true;
        used[m.intent] = true;
        for (uint256 i; i < fills.length; ++i) {
            Fill calldata f = fills[i];
            (address seller, address buyer) = m.buysAsset ? (f.counterparty, m.institution) : (m.institution, f.counterparty);
            move(asset, seller, buyer, f.qty);
            move(cashToken, buyer, seller, f.cash);
        }
        entered = false;
        emit Settled(m.intent, id);
    }

    function permitted(address[] calldata allowed, address who) private pure returns (bool) {
        for (uint256 i; i < allowed.length; ++i) if (allowed[i] == who) return true;
        return false;
    }

    function verify(bytes32 message, bytes calldata sig, address owner) private pure {
        if (owner == address(0) || sig.length != 65) revert Unauthorized();
        bytes32 s = bytes32(sig[32:64]);
        uint8 v = uint8(sig[64]);
        if (uint256(s) > HALF_N || (v != 27 && v != 28) || ecrecover(message, v, bytes32(sig[:32]), s) != owner) {
            revert Unauthorized();
        }
    }

    function move(IBatchToken token, address from, address to, uint256 amount) private {
        uint256 a = token.balanceOf(from);
        uint256 b = token.balanceOf(to);
        if (
            !token.transferFrom(from, to, amount) || token.balanceOf(from) + amount != a
                || token.balanceOf(to) != b + amount
        ) revert TransferFailed();
    }
}
