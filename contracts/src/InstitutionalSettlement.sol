// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

interface IBatchToken {
    function balanceOf(address owner) external view returns (uint256);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

/// Test-token delivery versus payment. Only final fill terms enter calldata.
contract InstitutionalSettlement {
    struct Fill {
        address counterparty;
        uint256 qty;
        uint256 cash;
    }

    struct Batch {
        bytes32 nonce;
        uint64 deadline;
        address initiator;
        bool buysAsset;
        Fill[] fills;
    }
    IBatchToken public immutable asset;
    IBatchToken public immutable cashToken;
    mapping(bytes32 => bool) public used;
    bool private entered;
    uint256 private constant HALF_N = 0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;
    event Settled(bytes32 indexed digest);
    error InvalidBatch();
    error Unauthorized();
    error TransferFailed();

    constructor(IBatchToken asset_, IBatchToken cash_) {
        if (address(asset_) == address(cash_) || address(asset_).code.length == 0 || address(cash_).code.length == 0) {
            revert InvalidBatch();
        }
        asset = asset_;
        cashToken = cash_;
    }

    function digest(Batch calldata batch) public view returns (bytes32) {
        return keccak256(
            abi.encode("HSK final institutional fills v2", block.chainid, address(this), asset, cashToken, batch)
        );
    }

    function settle(Batch calldata batch, bytes[] calldata signatures) external {
        bytes32 id = digest(batch);
        if (
            entered || used[id] || batch.deadline < block.timestamp || batch.fills.length == 0 || batch.fills.length > 4
                || signatures.length != batch.fills.length + 1
        ) revert InvalidBatch();
        bytes32 message = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", id));
        verify(message, signatures[0], batch.initiator);
        entered = true;
        used[id] = true;
        for (uint256 i; i < batch.fills.length; ++i) {
            Fill calldata f = batch.fills[i];
            if (f.counterparty == batch.initiator || f.qty == 0 || f.cash == 0) revert InvalidBatch();
            for (uint256 j; j < i; ++j) if (f.counterparty == batch.fills[j].counterparty) revert InvalidBatch();
            verify(message, signatures[i + 1], f.counterparty);
            (address seller, address buyer) = batch.buysAsset
                ? (f.counterparty, batch.initiator) : (batch.initiator, f.counterparty);
            move(asset, seller, buyer, f.qty);
            move(cashToken, buyer, seller, f.cash);
        }
        entered = false;
        emit Settled(id);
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
