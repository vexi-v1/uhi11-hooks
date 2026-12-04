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
    function balanceOf(address who) external view returns (uint256);
}

interface IV3PoolMin {
    function token0() external view returns (address);
    function token1() external view returns (address);
    function swap(address recipient, bool zeroForOne, int256 amountSpecified, uint160 sqrtPriceLimitX96, bytes calldata data)
        external
        returns (int256 amount0, int256 amount1);
}

/// @notice The smallest swap router the live run needs: one exact-input swap toward a price limit, paid by
///         the caller from its own allowance and delivered to the caller. It holds no funds between calls,
///         has no owner and can only pull tokens from the account that calls it.
///         `buyV3` buys an exact amount from a v3-style pool the same way, so one account holding only the quote
///         currency can obtain the stock it deposits.
contract LiveSwapper is IUnlockCallback {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    IPoolManager public immutable manager;

    error NotManager();
    error TransferFailed();
    error NotActivePool();
    error CostAboveMax();
    error OutputShort();

    /// @dev The v3 pool being swapped on and the account paying, set only for the duration of `buyV3`.
    address private _v3Pool;
    address private _v3Payer;
    uint256 private _v3MaxIn;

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

    /// @notice Buys exactly `amountOut` of `tokenOut` from a v3-style `pool`, paid by the caller, at most `maxIn`
    ///         of the other token. The output goes to the caller.
    function buyV3(address pool, address tokenOut, uint256 amountOut, uint256 maxIn) external returns (uint256 paid) {
        bool zeroForOne = IV3PoolMin(pool).token1() == tokenOut;
        if (!zeroForOne && IV3PoolMin(pool).token0() != tokenOut) revert NotActivePool();
        (_v3Pool, _v3Payer, _v3MaxIn) = (pool, msg.sender, maxIn);
        uint256 before = IERC20Min(tokenOut).balanceOf(msg.sender);
        (int256 a0, int256 a1) = IV3PoolMin(pool).swap(
            msg.sender,
            zeroForOne,
            -int256(amountOut),
            zeroForOne ? TickMath.MIN_SQRT_PRICE + 1 : TickMath.MAX_SQRT_PRICE - 1,
            ""
        );
        (_v3Pool, _v3Payer, _v3MaxIn) = (address(0), address(0), 0);
        // Judged by what the caller actually received, not by what the pool reports.
        if (IERC20Min(tokenOut).balanceOf(msg.sender) < before + amountOut) revert OutputShort();
        int256 cost = zeroForOne ? a0 : a1;
        paid = cost > 0 ? uint256(cost) : 0;
    }

    /// @notice The v3 pool asks for its input here. Only the pool `buyV3` is swapping on may call, and only the
    ///         account that called `buyV3` pays.
    function uniswapV3SwapCallback(int256 amount0Delta, int256 amount1Delta, bytes calldata) external {
        if (msg.sender != _v3Pool || msg.sender == address(0)) revert NotActivePool();
        (address token, uint256 owed) = amount0Delta > 0
            ? (IV3PoolMin(msg.sender).token0(), uint256(amount0Delta))
            : (IV3PoolMin(msg.sender).token1(), uint256(amount1Delta));
        if (owed > _v3MaxIn) revert CostAboveMax();
        _v3MaxIn -= owed; // the maximum is for the whole call, however many times the pool calls back
        (bool ok, bytes memory ret) = token.call(abi.encodeCall(IERC20Min.transferFrom, (_v3Payer, msg.sender, owed)));
        if (!ok || (ret.length != 0 && !abi.decode(ret, (bool)))) revert TransferFailed();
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
