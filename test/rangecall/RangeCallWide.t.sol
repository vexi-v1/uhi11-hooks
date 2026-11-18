// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId, PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";

/// @notice W1 (I7, I16): the wide series of the test plan (strike +200, cap +1150, width 950 ticks,
///         K2/K1 = 1.0997): sale at the price of §6.6, knock-out against the closed form, the cap formula at
///         this width, and the claim. Fees come from a twin pool without the hook that carries the same
///         liquidity and sees the same swaps.
abstract contract RangeCallWideTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    int24 internal constant WIDE_CAP = 1150;
    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    uint128 internal liq;
    PoolKey internal twin;
    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");

    /// Background option A in both pools; the wide series with two LPs (1,000 base tokens) and the same
    /// position in the twin pool.
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, WIDE_CAP);
        liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
        twin = _twinKey();
        manager.initialize(twin, SQRT_PRICE_1_1);
        _addBackground(twin, 20 * liq);
        modifyLiquidityRouter.modifyLiquidity(twin, ModifyLiquidityParams(lo, hi, int256(uint256(liq)), bytes32(uint256(1))), "");
        id = _open(STRIKE, WIDE_CAP);
        _deposit(lpA, id, liq / 3);
        _deposit(lpB, id, liq - liq / 3);
    }

    /// @dev Swaps both pools to document tick `docTick`.
    function _bothTo(int24 docTick) internal {
        _swapToDocTick(docTick);
        _swapToPrice(twin, TickMath.getSqrtPriceAtTick(_poolTick(docTick)));
        assertEq(_sqrtPrice(), TickMath.getSqrtPriceAtTick(_poolTick(docTick)), "pool at target");
    }

    /// @dev Fees the twin position has earned, by role.
    function _twinFees() internal view returns (uint256 feeBase, uint256 feeQuote) {
        (uint256 g0, uint256 g1) = manager.getFeeGrowthInside(twin.toId(), lo, hi);
        (, uint256 last0, uint256 last1) =
            manager.getPositionInfo(twin.toId(), address(modifyLiquidityRouter), lo, hi, bytes32(uint256(1)));
        uint256 f0;
        uint256 f1;
        unchecked {
            f0 = FullMath.mulDiv(g0 - last0, liq, Q128);
            f1 = FullMath.mulDiv(g1 - last1, liq, Q128);
        }
        (feeBase, feeQuote) = b0 ? (f0, f1) : (f1, f0);
    }

    /// @dev Sells the wide series at half time and checks the price and the lot.
    function _sellWide(Terms memory t) internal returns (uint256 premium) {
        uint40 start = hook.harnessSeries(id).auctionStart;
        uint40 end = hook.harnessSeries(id).auctionEnd;
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        assertEq(premium, _priceAt(t, start, end, block.timestamp), "premium of section 6.6");
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(s.base0, t.base0, "base0");
        assertEq(s.notionalQuote, t.notional, "notional");
        assertLe(s.base0, s.maxBase, "I16 baseOf(liquidity) <= maxBase");
    }

    /// Sale, knock-out and claim of the wide series, every amount `assertEq` against v4-core math.
    function test_I7_I16_wideSeries_saleKnockOutCap() public {
        assertEq(int256(hi) - int256(lo), 950, "width 950 ticks");
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        // K2/K1 = (sU/sL)^2 = 1.0001^950 = 1.09966 (1.0997 rounded), floored to four decimals here.
        assertEq(FullMath.mulDiv(FullMath.mulDiv(sU, 1e4, sL), sU, sL), 10_996, "K2/K1");

        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        uint256 premium = _sellWide(t);
        // The cap at this width: capQuote(base0) == yFull - notional up to the rounding of the two formulas.
        uint256 yFull = _fullY(lo, hi, liq);
        assertApproxEqAbs(t.cap, yFull - t.notional, 2 * _u(lo, hi) + 2, "cap == y_full - notional at width 950");

        _bothTo(800);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "inside, live");
        _bothTo(1160);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");

        (uint256 feeBase, uint256 feeQuote) = _twinFees();
        assertGt(feeQuote, 0, "quote fees");
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        uint256 claimFunded = yFull - t.notional < t.cap ? yFull - t.notional : t.cap;
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "knocked out");
        assertEq(s.claimFunded, claimFunded, "I7 claimFunded == min(capQuote(base0), y - notional)");
        assertGt(claimFunded, 0, "a real claim");
        assertEq(s.feeBase, feeBase, "feeBase");
        assertEq(s.feeQuote, feeQuote, "feeQuote");
        assertEq(s.lpBase, feeBase, "lpBase: x == 0");
        assertEq(s.lpQuote, yFull + feeQuote - claimFunded, "lpQuote");
        assertEq(s.unpaidQuote, yFull + feeQuote + premium, "ledger quote");
        assertEq(_positionLiquidity(id), 0, "position removed");
        _assertCustody(id);

        uint256 q0 = _erc20(quoteC, holder);
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded, "claim");
        assertEq(_erc20(quoteC, holder) - q0, claimFunded, "received");
        vm.prank(lpA);
        (uint256 bOut, uint256 qOut) = hook.redeem(id);
        assertEq(bOut, FullMath.mulDiv(s.lpBase, liq / 3, liq), "LP A base");
        assertEq(qOut, FullMath.mulDiv(s.lpQuote, liq / 3, liq) + FullMath.mulDiv(premium, liq / 3, liq), "LP A quote");
        _assertCustody(id);
    }
}

contract RangeCallWideBase0Test is RangeCallWideTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallWideBase1Test is RangeCallWideTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
