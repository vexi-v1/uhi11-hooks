// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {FixedPoint96} from "v4-core/src/libraries/FixedPoint96.sol";
import {FixedPoint128} from "v4-core/src/libraries/FixedPoint128.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";

/// @title FloorMath
/// @notice The pure formulas of the FloorRange hook. Every amount the hook pays out is rounded down and
///         every amount it requires is rounded up.
library FloorMath {
    /// @notice One hundred percent in pips.
    uint256 internal constant PIPS = 1_000_000;

    /// @notice Floor price, quote per base, times 2^96, rounded down.
    /// @dev Base is currency0: the price of currency0 at the lower tick, `sL^2 / 2^96`.
    ///      Base is currency1: the price of currency1 at the upper tick, `2^288 / sU^2`. The intermediate
    ///      `2^288 / sU` fits in 256 bits because `sU > 2^32`.
    /// @param sL Sqrt price at the lower tick.
    /// @param sU Sqrt price at the upper tick.
    /// @param baseIsCurrency0 True if the base token is currency0.
    /// @return The floor price times 2^96.
    function floorPriceX96(uint160 sL, uint160 sU, bool baseIsCurrency0) internal pure returns (uint256) {
        if (baseIsCurrency0) return FullMath.mulDiv(sL, sL, FixedPoint96.Q96);
        return FullMath.mulDiv(1 << 192, FixedPoint96.Q96, sU) / sU;
    }

    /// @notice The most base tokens `liquidity` can hold over the whole range.
    /// @param sL Sqrt price at the lower tick.
    /// @param sU Sqrt price at the upper tick.
    /// @param liquidity Liquidity units.
    /// @param roundUp Round up when true, down when false.
    /// @param baseIsCurrency0 True if the base token is currency0.
    /// @return Base tokens.
    function maxBase(uint160 sL, uint160 sU, uint128 liquidity, bool roundUp, bool baseIsCurrency0)
        internal
        pure
        returns (uint256)
    {
        return baseIsCurrency0
            ? SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, roundUp)
            : SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, roundUp);
    }

    /// @notice Quote tokens needed to buy every base token `liquidity` can hold at the floor price,
    ///         rounded up twice. Zero for zero liquidity.
    /// @param sL Sqrt price at the lower tick.
    /// @param sU Sqrt price at the upper tick.
    /// @param liquidity Liquidity units.
    /// @param floorPrice Floor price times 2^96.
    /// @param baseIsCurrency0 True if the base token is currency0.
    /// @return Quote tokens.
    function escrowRequired(uint160 sL, uint160 sU, uint128 liquidity, uint256 floorPrice, bool baseIsCurrency0)
        internal
        pure
        returns (uint256)
    {
        if (liquidity == 0) return 0;
        return FullMath.mulDivRoundingUp(maxBase(sL, sU, liquidity, true, baseIsCurrency0), floorPrice, FixedPoint96.Q96);
    }

    /// @notice Quote paid for exercising `liquidity` when the position holds only base, rounded down twice.
    /// @param sL Sqrt price at the lower tick.
    /// @param sU Sqrt price at the upper tick.
    /// @param liquidity Liquidity units.
    /// @param floorPrice Floor price times 2^96.
    /// @param baseIsCurrency0 True if the base token is currency0.
    /// @return Quote tokens.
    function floorPayout(uint160 sL, uint160 sU, uint128 liquidity, uint256 floorPrice, bool baseIsCurrency0)
        internal
        pure
        returns (uint256)
    {
        return quoteForBase(maxBase(sL, sU, liquidity, false, baseIsCurrency0), floorPrice);
    }

    /// @notice Quote paid from the escrow for `base` base tokens, rounded down.
    /// @param base Base tokens.
    /// @param floorPrice Floor price times 2^96.
    /// @return Quote tokens.
    function quoteForBase(uint256 base, uint256 floorPrice) internal pure returns (uint256) {
        return FullMath.mulDiv(base, floorPrice, FixedPoint96.Q96);
    }

    /// @notice Principal the PoolManager returns for removing `liquidity` from `[tickLower, tickUpper)` when
    ///         the pool is at `(sqrtPriceX96, tick)`, rounded down (section 6.3). Used by the preview only;
    ///         the hook's payouts use the amounts the PoolManager actually returns.
    /// @param sqrtPriceX96 Current pool sqrt price.
    /// @param tick Current pool tick.
    /// @param tickLower Lower tick of the range.
    /// @param tickUpper Upper tick of the range.
    /// @param sL Sqrt price at the lower tick.
    /// @param sU Sqrt price at the upper tick.
    /// @param liquidity Liquidity units removed.
    /// @return amount0 Currency0 returned.
    /// @return amount1 Currency1 returned.
    function removalAmounts(
        uint160 sqrtPriceX96,
        int24 tick,
        int24 tickLower,
        int24 tickUpper,
        uint160 sL,
        uint160 sU,
        uint128 liquidity
    ) internal pure returns (uint256 amount0, uint256 amount1) {
        if (tick < tickLower) {
            amount0 = SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, false);
        } else if (tick < tickUpper) {
            amount0 = SqrtPriceMath.getAmount0Delta(sqrtPriceX96, sU, liquidity, false);
            amount1 = SqrtPriceMath.getAmount1Delta(sL, sqrtPriceX96, liquidity, false);
        } else {
            amount1 = SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, false);
        }
    }

    /// @notice Part of `amount` fees credited to the underwriter at `sharePips`, rounded down.
    /// @param amount Fee units collected.
    /// @param sharePips Fee share in pips.
    /// @return Fee units for the underwriter.
    function underwriterFees(uint256 amount, uint24 sharePips) internal pure returns (uint256) {
        return FullMath.mulDiv(amount, sharePips, PIPS);
    }

    /// @notice An LP's pro-rata part of an amount settled for `totalShares` shares, rounded down.
    /// @param amount Amount settled.
    /// @param shares Shares of the LP.
    /// @param totalShares Shares at settlement; non-zero whenever `shares` is.
    /// @return The LP's part.
    function proRata(uint256 amount, uint128 shares, uint128 totalShares) internal pure returns (uint256) {
        return FullMath.mulDiv(amount, shares, totalShares);
    }

    /// @notice The fee share offered at time `t` of a rising-offer auction, rounded down.
    /// @dev Requires `depositEnd <= t` and `depositEnd < auctionEnd`, which the caller's phase check ensures.
    /// @param minShare Share at the start of the auction.
    /// @param maxShare Share approached at the end of the auction.
    /// @param depositEnd Start of the auction.
    /// @param auctionEnd End of the auction (exclusive).
    /// @param t The time.
    /// @return Fee share in pips.
    function offeredSharePips(uint24 minShare, uint24 maxShare, uint40 depositEnd, uint40 auctionEnd, uint256 t)
        internal
        pure
        returns (uint24)
    {
        uint256 rise = FullMath.mulDiv(maxShare - minShare, t - depositEnd, auctionEnd - depositEnd);
        return uint24(minShare + rise);
    }

    /// @notice Growth of the LP fee accumulator for `amount` fees over `shares` shares, rounded down.
    /// @param amount Fee units credited to LPs.
    /// @param shares Shares before the change; must be non-zero.
    /// @return Growth times 2^128.
    function feeGrowthX128(uint256 amount, uint256 shares) internal pure returns (uint256) {
        return FullMath.mulDiv(amount, FixedPoint128.Q128, shares);
    }

    /// @notice Fees owed to `shares` shares between two accumulator values, rounded down.
    /// @dev The difference wraps, as the PoolManager's own fee growth does.
    /// @param shares Shares of the LP.
    /// @param growthX128 Current accumulator.
    /// @param lastX128 The LP's mark.
    /// @return Fee units.
    function pendingFees(uint128 shares, uint256 growthX128, uint256 lastX128) internal pure returns (uint256) {
        unchecked {
            return FullMath.mulDiv(shares, growthX128 - lastX128, FixedPoint128.Q128);
        }
    }
}
