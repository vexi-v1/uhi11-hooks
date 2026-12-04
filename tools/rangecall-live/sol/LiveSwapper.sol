// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {LiquidityAmounts} from "v4-periphery/src/libraries/LiquidityAmounts.sol";

interface IERC20Min {
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

/// @notice The smallest swap router the live run needs: one exact-input swap toward a price limit, paid by
///         the caller from its own allowance and delivered to the caller. It holds no funds between calls,
///         has no owner and can only pull tokens from the account that calls it.
contract LiveSwapper is IUnlockCallback {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    IPoolManager public immutable manager;

    error NotManager();
    error TransferFailed();

    constructor(IPoolManager m) {
        manager = m;
    }

    /// @notice Swaps at most `maxIn` of the input currency toward `sqrtPriceLimitX96`.
    /// @return amount0 The caller's change in currency0 (negative = paid).
    /// @return amount1 The caller's change in currency1 (negative = paid).
    function swapTo(PoolKey calldata key, uint160 sqrtPriceLimitX96, uint256 maxIn)
        external
        returns (int128 amount0, int128 amount1)
    {
        bytes memory out = manager.unlock(abi.encode(msg.sender, key, sqrtPriceLimitX96, maxIn));
        return abi.decode(out, (int128, int128));
    }

    function unlockCallback(bytes calldata data) external returns (bytes memory) {
        if (msg.sender != address(manager)) revert NotManager();
        (address payer, PoolKey memory key, uint160 limit, uint256 maxIn) =
            abi.decode(data, (address, PoolKey, uint160, uint256));
        (uint160 price,,,) = manager.getSlot0(key.toId());
        BalanceDelta d = manager.swap(key, SwapParams(limit < price, -int256(maxIn), limit), "");
        _settle(key.currency0, d.amount0(), payer);
        _settle(key.currency1, d.amount1(), payer);
        return abi.encode(d.amount0(), d.amount1());
    }

    function _settle(Currency c, int128 delta, address payer) internal {
        if (delta < 0) {
            manager.sync(c);
            (bool ok, bytes memory ret) = Currency.unwrap(c).call(
                abi.encodeCall(IERC20Min.transferFrom, (payer, address(manager), uint256(uint128(-delta))))
            );
            if (!ok || (ret.length != 0 && !abi.decode(ret, (bool)))) revert TransferFailed();
            manager.settle();
        } else if (delta > 0) {
            manager.take(c, payer, uint256(uint128(delta)));
        }
    }

    /// @notice The largest liquidity whose single-sided range amount is at most `amount` of the base.
    function liquidityFor(int24 lo, int24 hi, uint256 amount, bool baseIsCurrency0) external pure returns (uint128) {
        uint160 sL = TickMath.getSqrtPriceAtTick(lo);
        uint160 sU = TickMath.getSqrtPriceAtTick(hi);
        return baseIsCurrency0
            ? LiquidityAmounts.getLiquidityForAmount0(sL, sU, amount)
            : LiquidityAmounts.getLiquidityForAmount1(sL, sU, amount);
    }

    function sqrtAt(int24 tick) external pure returns (uint160) {
        return TickMath.getSqrtPriceAtTick(tick);
    }
}
