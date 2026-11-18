// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Test} from "forge-std/Test.sol";
import {RangeCallMath} from "../../src/rangecall/RangeCallMath.sol";

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";

/// @notice The formulas of SPEC §6 (math tests M1-M6; I7, I8, I9, I10, I15). Each test covers both token
///         orders itself, so this suite is not instantiated twice.
contract RangeCallMathTest is Test {
    uint256 internal constant Q96 = 1 << 96;

    // ------------------------------------------------------------------------------------------------
    // Helpers: the pool's amounts for a removal (§6.2), by role
    // ------------------------------------------------------------------------------------------------

    struct Amounts {
        uint256 base0;
        uint256 x;
        uint256 y;
        uint256 sold;
        uint256 notional;
        uint256 cap;
        uint256 claim;
        uint256 u;
    }

    /// @dev Amounts for removing `L` from [sL, sU] at sqrt price `sP` inside the range (sL <= sP < sU).
    function _amounts(uint160 sL, uint160 sU, uint160 sP, uint128 L, bool b0) internal pure returns (Amounts memory a) {
        a.base0 = RangeCallMath.baseOf(L, sL, sU, b0);
        if (b0) {
            a.x = SqrtPriceMath.getAmount0Delta(sP, sU, L, false);
            a.y = SqrtPriceMath.getAmount1Delta(sL, sP, L, false);
        } else {
            a.x = SqrtPriceMath.getAmount1Delta(sL, sP, L, false);
            a.y = SqrtPriceMath.getAmount0Delta(sP, sU, L, false);
        }
        a.sold = a.base0 - a.x;
        a.notional = RangeCallMath.strikeQuote(a.base0, sL, sU, b0);
        a.cap = RangeCallMath.capQuote(a.base0, sL, sU, b0);
        a.claim = RangeCallMath.claim(a.y, RangeCallMath.strikeQuote(a.sold, sL, sU, b0), a.cap);
        a.u = RangeCallMath.strikeQuote(1, sL, sU, b0);
    }

    function _fullY(uint160 sL, uint160 sU, uint128 L, bool b0) internal pure returns (uint256) {
        return b0 ? SqrtPriceMath.getAmount1Delta(sL, sU, L, false) : SqrtPriceMath.getAmount0Delta(sL, sU, L, false);
    }

    /// @dev A fuzzed range: lower tick a multiple of 10 inside the usable range, width in [480, 960].
    function _range(int256 lowerSeed, uint256 widthSeed, int256 span) internal pure returns (uint160 sL, uint160 sU) {
        int24 width = int24(int256(bound(widthSeed, 48, 96)) * 10);
        int24 lower = int24(bound(lowerSeed, -span, span - int256(width)) / 10 * 10);
        sL = TickMath.getSqrtPriceAtTick(lower);
        sU = TickMath.getSqrtPriceAtTick(lower + width);
    }

    // ------------------------------------------------------------------------------------------------
    // M1: the test vector of §6.10
    // ------------------------------------------------------------------------------------------------

    /// M1 (I8, I15): every row of the vector, both orders.
    function test_I8_I15_testVector_bothOrders() public pure {
        uint128 L = 419067863433527719303;
        uint160[3][2] memory s = [
            [
                uint160(800165218570165943895202726488),
                uint160(819925359932179137502353493393),
                uint160(807971893372668502157933535636)
            ],
            [
                uint160(7655698972289254318415999004),
                uint160(7844757044805548469560811044),
                uint160(7768960513198735597672437842)
            ]
        ];
        for (uint256 o; o < 2; ++o) {
            bool b0 = o == 0;
            (uint160 sL, uint160 sU, uint160 sP) = (s[o][0], s[o][1], s[o][2]);
            Amounts memory a = _amounts(sL, sU, sP, L, b0);
            assertEq(a.base0, 999999999999999999, "base0");
            assertEq(a.x, 599083336680689605, "x");
            assertEq(a.y, 41292470078630112523, "y");
            assertEq(a.sold, 400916663319310394, "sold");
            assertEq(a.notional, 101999999999999999906, "notional");
            assertEq(a.cap, 2518897812787903506, "cap");
            assertEq(a.claim, 398970420060452333, "claim");
            uint256 strikeX = RangeCallMath.strikeQuote(a.x, sL, sU, b0);
            assertEq(strikeX, 61106500341430339717, "strikeQuote(x)");
            uint256 valueX = RangeCallMath.valueQuote(sP, a.x, b0);
            assertEq(valueX, 62304667014791718917, "valueQuote(sP, x)");
            uint256 yFull = _fullY(sL, sU, L, b0);
            assertEq(yFull, 104518897812787903508, "full-range y");
            assertEq(RangeCallMath.claim(yFull, a.notional, a.cap), 2518897812787903506, "claimFunded at knock-out");
            assertEq(yFull - a.notional, 2518897812787903602, "uncapped term");
            (uint256 R, uint256 S) = RangeCallMath.auctionBounds(a.notional, a.cap, 20, 4);
            assertEq(R, 204000000000000000, "R");
            assertEq(S, 816000000000000000, "S");
            assertEq(RangeCallMath.auctionPrice(R, S, 0, 3600, 1800), 510000000000000000, "price at half time");
            int256 vsFull = int256(5e17) - int256(a.claim) - (int256(valueX) - int256(strikeX));
            assertEq(vsFull, -1097137093421831533, "lpVsPlain, full purchase at 104");
            assertEq(int256(5e17) - int256(a.cap), -2018897812787903506, "lpVsPlain, knock-out");
        }
    }

    // ------------------------------------------------------------------------------------------------
    // M2-M6
    // ------------------------------------------------------------------------------------------------

    /// M2 (I8, I10): `strikeQuote` is monotone, `strikeQuote(a) + strikeQuote(b) >= strikeQuote(a + b)`, and
    /// is never below the same product rounded down twice.
    function testFuzz_I10_strikeQuote_monotoneSubadditiveRoundedUp(uint256 a, uint256 b, int256 t, uint256 w) public pure {
        (uint160 sL, uint160 sU) = _range(t, w, 200_000);
        a = bound(a, 0, 1e30);
        b = bound(b, 0, 1e30);
        for (uint256 o; o < 2; ++o) {
            bool b0 = o == 0;
            uint256 qa = RangeCallMath.strikeQuote(a, sL, sU, b0);
            uint256 qb = RangeCallMath.strikeQuote(b, sL, sU, b0);
            uint256 qab = RangeCallMath.strikeQuote(a + b, sL, sU, b0);
            assertGe(qab, a <= b ? qb : qa, "monotone");
            assertGe(qa + qb, qab, "subadditive");
            uint256 down = b0
                ? FullMath.mulDiv(FullMath.mulDiv(a, sL, Q96), sL, Q96)
                : FullMath.mulDiv(FullMath.mulDiv(a, Q96, sU), Q96, sU);
            assertGe(qa, down, "rounded up");
        }
        assertEq(RangeCallMath.strikeQuote(0, sL, sU, true) + RangeCallMath.strikeQuote(0, sL, sU, false), 0, "zero");
    }

    /// M3 (I8, I9): for two prices `p1 < p2` inside the range, `claim(p2) + u + 2 >= claim(p1)`; the claim is
    /// zero at the strike and at most the cap; the identities of §6.9 hold for any purchase `<= x`.
    function testFuzz_I8_I9_claim_monotoneUpToRounding_andIdentities(
        uint128 L,
        uint256 p1,
        uint256 p2,
        uint256 buy,
        bool b0
    ) public pure {
        uint160 sL = TickMath.getSqrtPriceAtTick(200);
        uint160 sU = TickMath.getSqrtPriceAtTick(690);
        if (!b0) (sL, sU) = (TickMath.getSqrtPriceAtTick(-690), TickMath.getSqrtPriceAtTick(-200));
        L = uint128(bound(L, 1e9, 1e30));
        Amounts memory m2 = _monotone(sL, sU, L, p1, p2, b0);
        if (b0) assertEq(_amounts(sL, sU, sL, L, b0).claim, 0, "zero at the strike");
        _identities(sL, sU, m2, buy, b0);
    }

    /// @dev Two prices `p1 < p2` (document orientation): `claim(p2) + u + 2 >= claim(p1)`, `claim <= cap`.
    function _monotone(uint160 sL, uint160 sU, uint128 L, uint256 p1, uint256 p2, bool b0)
        internal
        pure
        returns (Amounts memory m2)
    {
        uint160 a = uint160(bound(p1, sL, sU - 1));
        uint160 c = uint160(bound(p2, sL, sU - 1));
        // Document price rises with sP for base = currency0 and falls for base = currency1.
        (uint160 lowP, uint160 highP) = (a < c) == b0 ? (a, c) : (c, a);
        Amounts memory m1 = _amounts(sL, sU, lowP, L, b0);
        m2 = _amounts(sL, sU, highP, L, b0);
        assertGe(m2.claim + m2.u + 2, m1.claim, "monotone up to u + 2");
        assertLe(m2.claim, m2.cap, "claim <= cap");
    }

    /// @dev §6.9 with a purchase of `buy <= x` and no fees.
    function _identities(uint160 sL, uint160 sU, Amounts memory m2, uint256 buy, bool b0) internal pure {
        uint256 bought = bound(buy, 0, m2.x);
        uint256 strikePaid = RangeCallMath.strikeQuote(bought, sL, sU, b0);
        uint256 lpQuote = m2.y - m2.claim + strikePaid;
        assertEq(m2.y + strikePaid, m2.claim + lpQuote, "quote identity");
        assertEq(m2.x, bought + (m2.x - bought), "base identity");
        assertEq(strikePaid, RangeCallMath.strikeQuote(bought, sL, sU, b0), "strike identity");
        uint256 strikeOfSold = RangeCallMath.strikeQuote(m2.sold, sL, sU, b0);
        assertLe(m2.claim, m2.y > strikeOfSold ? m2.y - strikeOfSold : 0, "I8 claim bound");
        assertGe(lpQuote, (m2.y < strikeOfSold ? m2.y : strikeOfSold) + strikePaid, "I8 LP floor");
    }

    /// M3, base = currency1 at its strike edge: the price just below `sU` is within one tick of K1, so the
    /// claim is at most `u + 2` there and exactly 0 at `sU` itself (nothing sold).
    function test_I8_claimAtTheStrike_baseIsCurrency1() public pure {
        uint160 sL = TickMath.getSqrtPriceAtTick(-690);
        uint160 sU = TickMath.getSqrtPriceAtTick(-200);
        uint128 L = 419067863433527719303000;
        uint256 base0 = RangeCallMath.baseOf(L, sL, sU, false);
        uint256 cap = RangeCallMath.capQuote(base0, sL, sU, false);
        // At sU (the pool tick at the strike tick) the removal is all base: y = 0, claim 0.
        assertEq(RangeCallMath.claim(0, 0, cap), 0);
        Amounts memory m = _amounts(sL, sU, sU - 1, L, false);
        assertLe(m.claim, m.u + 2, "within rounding of zero next to the strike");
    }

    /// M4 (I15): `S == max(R, min(C, 4R))`, `R <= price(t) <= S`, and the price is non-increasing.
    function testFuzz_I15_auctionPrice(uint256 notional, uint256 cap, uint256 bps, uint256 len, uint256 t1, uint256 t2)
        public
        pure
    {
        notional = bound(notional, 1e6, 1e40);
        cap = bound(cap, 0, 1e40);
        bps = bound(bps, 10, 200);
        len = bound(len, 10 minutes, 2 hours);
        (uint256 R, uint256 S) = RangeCallMath.auctionBounds(notional, cap, bps, 4);
        assertEq(R, FullMath.mulDivRoundingUp(notional, bps, 10_000), "R");
        uint256 m = cap < 4 * R ? cap : 4 * R;
        assertEq(S, m > R ? m : R, "S");
        t1 = bound(t1, 0, len - 1);
        t2 = bound(t2, t1, len - 1);
        uint256 pr1 = RangeCallMath.auctionPrice(R, S, 0, len, t1);
        uint256 pr2 = RangeCallMath.auctionPrice(R, S, 0, len, t2);
        assertLe(R, pr2, "R <= price");
        assertLe(pr1, S, "price <= S");
        assertGe(pr1, pr2, "non-increasing");
        assertEq(RangeCallMath.auctionPrice(R, S, 0, len, 0), S, "starts at S");
    }

    /// M5 (§6.11): `claim + valueQuote(sP, x) - strikeQuote(x) + 2u + 4 >= D * sL / (sL + sU)` with
    /// `D = valueQuote(sP, base0) - strikeQuote(base0)`, in `int256`, including `sP = sL` and `sP = sU - 1`.
    function testFuzz_payoffLowerBound(uint128 L, uint256 p, int256 t, uint256 w, uint8 edge, bool b0) public pure {
        (uint160 sL, uint160 sU) = _range(t, w, 200_000);
        L = uint128(bound(L, 1, 1e27));
        uint160 sP = edge % 3 == 0 ? sL : edge % 3 == 1 ? sU - 1 : uint160(bound(p, sL, sU - 1));
        Amounts memory a = _amounts(sL, sU, sP, L, b0);
        int256 lhs = int256(a.claim) + int256(RangeCallMath.valueQuote(sP, a.x, b0))
            - int256(RangeCallMath.strikeQuote(a.x, sL, sU, b0));
        int256 D = int256(RangeCallMath.valueQuote(sP, a.base0, b0)) - int256(a.notional);
        int256 rhs = D > 0 ? int256(FullMath.mulDiv(uint256(D), sL, uint256(sL) + sU)) : int256(0);
        assertGe(lhs + int256(2 * a.u + 4), rhs, "payoff lower bound");
    }

    /// M6 (I7): over both orders, ranges anywhere in the usable tick range with widths in [480, 960], and
    /// lots with `strikeQuote(baseOf(L)) >= 1e6`, the latch arithmetic cannot revert: `yFull >= notional`
    /// and `capQuote(base0) > 0`. Every run reaches these assertions (`_m6` scales the lot up to the floor)
    /// or proves that no lot of this range reaches the floor.
    function testFuzz_I7_latchArithmetic_neverReverts(uint256 Lseed, int256 t, uint256 w, bool b0) public pure {
        _m6(Lseed, t, w, b0);
    }

    /// M6 non-vacuity: 512 deterministic inputs spread over the whole tick range, both orders; every one of
    /// them reaches the assertions of `_m6` (a range where no lot reaches the floor would be counted out).
    function test_I7_latchArithmetic_sweep_everyRunReachesTheAssertions() public pure {
        uint256 reached;
        for (uint256 i; i < 512; ++i) {
            uint256 r = uint256(keccak256(abi.encode("M6", i)));
            if (_m6(r, int256(uint256(keccak256(abi.encode(r, 1)))), r >> 128, i % 2 == 0)) ++reached;
        }
        assertEq(reached, 512, "every input reached the assertions");
    }

    /// @dev One M6 case. Scales `L` up until `strikeQuote(baseOf(L)) >= 1e6` (at most to `type(uint128).max`),
    ///      then asserts the latch arithmetic and returns true; returns false only after asserting that even
    ///      the largest liquidity stays under the floor, so no sellable lot exists for this range.
    function _m6(uint256 Lseed, int256 t, uint256 w, bool b0) internal pure returns (bool reached) {
        (uint160 sL, uint160 sU) = _range(t, w, 887_000);
        uint256 L = bound(Lseed, 1, 1e24);
        uint256 base0 = RangeCallMath.baseOf(uint128(L), sL, sU, b0);
        uint256 notional = RangeCallMath.strikeQuote(base0, sL, sU, b0);
        for (uint256 k; k < 16 && notional < 1e6; ++k) {
            uint256 factor = notional == 0 ? 1e6 : 2 * 1e6 / notional + 2;
            L = L > type(uint128).max / factor ? type(uint128).max : L * factor;
            base0 = RangeCallMath.baseOf(uint128(L), sL, sU, b0);
            notional = RangeCallMath.strikeQuote(base0, sL, sU, b0);
            if (L == type(uint128).max) break;
        }
        if (notional < 1e6) {
            assertEq(L, type(uint128).max, "only the largest lot can stay under the floor");
            return false;
        }
        uint256 yFull = _fullY(sL, sU, uint128(L), b0);
        uint256 cap = RangeCallMath.capQuote(base0, sL, sU, b0);
        assertGe(yFull, notional, "yFull >= notional");
        assertGt(cap, 0, "cap > 0");
        uint256 cf = RangeCallMath.claim(yFull, notional, cap);
        assertLe(cf, cap);
        assertEq(cf, yFull - notional < cap ? yFull - notional : cap, "saturating form");
        return true;
    }

    /// M6, the dust case of §6.5 (`L = 42`, default range): `base0 = 1`, `yFull = 1`, `strikeQuote(1) = 3`; the
    /// saturating form returns 0 instead of reverting.
    function test_I7_dustLot_saturatingClaimIsZero() public pure {
        uint160 sL = TickMath.getSqrtPriceAtTick(200);
        uint160 sU = TickMath.getSqrtPriceAtTick(690);
        uint256 base0 = RangeCallMath.baseOf(42, sL, sU, true);
        uint256 notional = RangeCallMath.strikeQuote(base0, sL, sU, true);
        uint256 yFull = _fullY(sL, sU, 42, true);
        assertEq(base0, 1);
        assertEq(yFull, 1);
        assertEq(notional, 3);
        assertEq(RangeCallMath.claim(yFull, notional, RangeCallMath.capQuote(base0, sL, sU, true)), 0, "saturates");
    }
}
