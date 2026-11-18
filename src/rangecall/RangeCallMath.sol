// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";

/// @title RangeCallMath
/// @notice Pure formulas of the RangeCall hook. Every function takes sqrt prices (Q64.96), not ticks, and
///         the token order (`baseIsCurrency0`). `sL` and `sU` are the sqrt prices of the lower and upper tick
///         of the range. Prices in this library are quote per base, in raw token units.
library RangeCallMath {
    /// @notice 2^96.
    uint256 internal constant Q96 = 0x1000000000000000000000000;

    /// @notice Base held by liquidity `liquidity` over the whole range, rounded down like a removal.
    /// @param liquidity Pool liquidity units.
    /// @param sL Sqrt price of the lower tick.
    /// @param sU Sqrt price of the upper tick.
    /// @param baseIsCurrency0 Token order.
    /// @return Base amount.
    function baseOf(uint128 liquidity, uint160 sL, uint160 sU, bool baseIsCurrency0) internal pure returns (uint256) {
        return baseIsCurrency0
            ? SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, false)
            : SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, false);
    }

    /// @notice `ceil(K1 * n)`, rounded up twice: the quote paid for `n` base at the strike.
    /// @param n Base amount.
    /// @param sL Sqrt price of the lower tick.
    /// @param sU Sqrt price of the upper tick.
    /// @param baseIsCurrency0 Token order.
    /// @return Quote amount.
    function strikeQuote(uint256 n, uint160 sL, uint160 sU, bool baseIsCurrency0) internal pure returns (uint256) {
        if (baseIsCurrency0) {
            return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, sL, Q96), sL, Q96);
        }
        return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, Q96, sU), Q96, sU);
    }

    /// @notice `floor(b * (sqrt(K1*K2) - K1))`: the largest claim for `b` base.
    /// @param b Base amount.
    /// @param sL Sqrt price of the lower tick.
    /// @param sU Sqrt price of the upper tick.
    /// @param baseIsCurrency0 Token order.
    /// @return Quote amount.
    function capQuote(uint256 b, uint160 sL, uint160 sU, bool baseIsCurrency0) internal pure returns (uint256) {
        if (baseIsCurrency0) {
            return FullMath.mulDiv(FullMath.mulDiv(b, sL, Q96), sU - sL, Q96);
        }
        return FullMath.mulDiv(FullMath.mulDiv(FullMath.mulDiv(b, Q96, sU), Q96, sL), sU - sL, sU);
    }

    /// @notice Value of `n` base at sqrt price `sP`, rounded down. Reporting only.
    /// @param sP Pool sqrt price.
    /// @param n Base amount.
    /// @param baseIsCurrency0 Token order.
    /// @return Quote amount.
    function valueQuote(uint160 sP, uint256 n, bool baseIsCurrency0) internal pure returns (uint256) {
        if (baseIsCurrency0) return FullMath.mulDiv(FullMath.mulDiv(n, sP, Q96), sP, Q96);
        return FullMath.mulDiv(FullMath.mulDiv(n, Q96, sP), Q96, sP);
    }

    /// @notice Cash claim: `min(cap, max(0, y - strikeQuote(sold)))` with a saturating subtraction.
    /// @param y Quote the range collected (principal only).
    /// @param strikeOfSold `strikeQuote(sold)`.
    /// @param cap `capQuote(base0)`.
    /// @return The claim.
    function claim(uint256 y, uint256 strikeOfSold, uint256 cap) internal pure returns (uint256) {
        uint256 c = y > strikeOfSold ? y - strikeOfSold : 0;
        return c < cap ? c : cap;
    }

    /// @notice Auction reserve and start price.
    /// @param notional `strikeQuote(base0)`.
    /// @param cap `capQuote(base0)`.
    /// @param reserveBps Reserve in basis points of the notional.
    /// @param startMultiple Start price multiple of the reserve.
    /// @return reserve `R = ceil(notional * reserveBps / 10_000)`.
    /// @return start `S = max(R, min(cap, startMultiple * R))`.
    function auctionBounds(uint256 notional, uint256 cap, uint256 reserveBps, uint256 startMultiple)
        internal
        pure
        returns (uint256 reserve, uint256 start)
    {
        reserve = FullMath.mulDivRoundingUp(notional, reserveBps, 10_000);
        uint256 m = startMultiple * reserve;
        start = cap < m ? cap : m;
        if (start < reserve) start = reserve;
    }

    /// @notice Linear auction price, rounded up (the decrement is rounded down).
    /// @param reserve `R`.
    /// @param start `S`.
    /// @param auctionStart Start time.
    /// @param auctionEnd End time.
    /// @param t Current time, `auctionStart <= t < auctionEnd`.
    /// @return The price at `t`.
    function auctionPrice(uint256 reserve, uint256 start, uint256 auctionStart, uint256 auctionEnd, uint256 t)
        internal
        pure
        returns (uint256)
    {
        return start - FullMath.mulDiv(start - reserve, t - auctionStart, auctionEnd - auctionStart);
    }
}
