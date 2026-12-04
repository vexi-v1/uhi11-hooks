// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";

/// @notice Smoke test of the floor (floorBps 2500): the sale moves it out of the range, live exercise of range plus floor, and the
///         floor exercise after a knock-out, with the floor's settlement by `claim` and by `redeem`.
///         The full floor suite is `RangeCallFloor.t.sol`.
abstract contract RangeCallFloorSmokeTest is RangeCallSoldFixture {
    uint16 internal constant FLOOR_BPS = 2500;

    function floorBps() internal pure override returns (uint16) {
        return FLOOR_BPS;
    }

    function _series() internal view returns (RangeCallHook.Series memory) {
        return hook.harnessSeries(id);
    }

    function _knockOut() internal returns (uint256 claimFunded) {
        _swapToDocTick(750);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        claimFunded = _series().claimFunded;
        assertGt(claimFunded, 0, "claim funded");
    }

    /// The base claims the hook holds equal the floor plus the unpaid LP base of the series.
    function _assertBaseLedger() internal view {
        RangeCallHook.Series memory s = _series();
        assertEq(_claims(base), uint256(s.escrow) + s.unpaidBase, "base claims == escrow + unpaidBase");
        assertEq(_erc20(base, address(hook)), 0, "no ERC-20 in the hook");
        assertEq(_erc20(quoteC, address(hook)), 0, "no ERC-20 in the hook");
    }

    /// The LPs paid the range amount only; the sale moved the floor's liquidity out of the range and holds
    /// its base as claims; the auction priced range plus floor. On an unsold series nothing is escrowed:
    /// `maxBaseIn` binds on the range amount and a withdrawal returns it.
    function test_floor_sale_movedTheFloorOutOfTheRange() public {
        assertEq(1e36 - _erc20(base, lpA), _baseIn(lo, hi, liqA), "lpA paid the range amount");
        assertEq(1e36 - _erc20(base, lpB), _baseIn(lo, hi, liqB), "lpB paid the range amount");
        uint256 e = _baseOut(lo, hi, flLiq);
        assertGt(e, 0, "a real floor");
        RangeCallHook.Series memory s = _series();
        assertEq(s.escrow, e, "escrow == baseOf(the liquidity moved out)");
        assertEq(s.floorLiquidity, flLiq, "floorLiquidity");
        assertEq(s.liquidity, tot, "LP shares unchanged");
        assertEq(_positionLiquidity(id), liq, "the rest stays in the pool");
        _assertBaseLedger();

        // The auction priced range plus floor: bounds over `notional + strikeQuote(e)` and `cap(base0 + e)`.
        {
            Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
            uint256 plainPrice = _priceAt(t, start, end, start + 30 minutes);
            t.reserve = FullMath.mulDivRoundingUp(t.notional + _strikeQuote(lo, hi, e), RESERVE_BPS, 10_000);
            uint256 capAll = _capQuote(lo, hi, t.base0 + e);
            t.start = capAll < 4 * t.reserve ? capAll : 4 * t.reserve;
            if (t.start < t.reserve) t.start = t.reserve;
            assertEq(premium, _priceAt(t, start, end, start + 30 minutes), "premium prices the floor");
            assertGt(premium, plainPrice, "floor raises the price");
        }

        // A second, unsold series: the exact range amount passes as maxBaseIn, one wei less reverts.
        uint256 id2 = _open(STRIKE + 100, CAP + 100);
        (int24 lo2, int24 hi2) = _range(STRIKE + 100, CAP + 100);
        uint128 l2 = liq / 2;
        uint256 r2 = _baseIn(lo2, hi2, l2);
        _prepareLp(lpC);
        vm.prank(lpC);
        vm.expectRevert(IRangeCall.BaseInAboveMax.selector);
        hook.deposit(id2, l2, r2 - 1);
        vm.prank(lpC);
        assertEq(hook.deposit(id2, l2, r2), r2, "deposit returns the range amount");
        assertEq(hook.harnessSeries(id2).escrow, 0, "nothing escrowed before the sale");
        assertEq(_positionLiquidity(id2), l2, "all of it in the pool");
        uint256 before = _erc20(base, lpC);
        vm.prank(lpC);
        uint256 out = hook.withdraw(id2, l2);
        assertEq(_erc20(base, lpC) - before, out, "withdrawn amount sent");
        assertEq(out, _baseOut(lo2, hi2, l2), "the range amount comes back");
        _assertBaseLedger();
    }

    /// Live, no swaps: the holder buys range plus floor at the strike in one exercise.
    function test_floor_liveExercise_buysRangePlusFloor() public {
        RangeCallHook.Series memory s = _series();
        uint256 e = s.escrow;
        uint256 x = _baseOut(lo, hi, liq);
        (,, uint256 baseNow, uint256 strikeForAll,) = hook.quote(id);
        assertEq(baseNow, x + e, "quote baseNow includes the floor");
        assertEq(strikeForAll, _strikeQuote(lo, hi, x + e), "quote strike");
        uint256 baseBefore = _erc20(base, holder);
        uint256 quoteBefore = _erc20(quoteC, holder);
        vm.prank(holder);
        (uint256 bb, uint256 sp, uint256 c) =
            hook.exerciseWithMinBase(id, type(uint128).max, uint128(x + e), 0, strikeForAll, "");
        assertEq(bb, x + e, "bought range + floor");
        assertEq(sp, strikeForAll, "strike");
        assertEq(c, 0, "no claim untouched");
        assertEq(_erc20(base, holder) - baseBefore, x + e, "base delivered");
        assertEq(quoteBefore - _erc20(quoteC, holder), sp, "strike paid");
        s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Exercised));
        assertEq(s.escrow, 0, "floor spent");
        assertEq(s.lpBase, s.feeBase, "I9 base: x + e + feeBase == bb + lpBase");
        _assertBaseLedger();
    }

    /// A third party's swap knocks the range out; the holder still buys the floor at the strike and is paid
    /// the funded claim. The status stays KnockedOut; the right is gone; LPs redeem everything.
    function test_floor_latchThenExercise_deliversFloor() public {
        uint256 e = _series().escrow;
        uint256 claimFunded = _knockOut();
        RangeCallHook.Series memory s = _series();
        assertEq(s.escrow, e, "floor survives the knock-out");
        uint256 lpBase0 = s.lpBase;
        uint256 lpQuote0 = s.lpQuote;
        _assertBaseLedger();

        uint256 strike = _strikeQuote(lo, hi, e);
        uint256 baseBefore = _erc20(base, holder);
        uint256 quoteBefore = _erc20(quoteC, holder);
        // One atom over the floor or one atom under the strike reverts.
        vm.prank(holder);
        vm.expectRevert(IRangeCall.BaseBelowMin.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, uint128(e + 1), claimFunded, strike, "");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.StrikeAboveMax.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, uint128(e), claimFunded, strike - 1, "");
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.FloorSettled(id, e, 0);
        vm.prank(holder);
        (uint256 bb, uint256 sp, uint256 c) =
            hook.exerciseWithMinBase(id, type(uint128).max, uint128(e), claimFunded, strike, "");
        assertEq(bb, e, "bought the floor");
        assertEq(sp, strike, "at the strike");
        assertEq(c, claimFunded, "and the funded claim");
        assertEq(_erc20(base, holder) - baseBefore, e, "floor delivered");
        assertEq(int256(_erc20(quoteC, holder)) - int256(quoteBefore), int256(c) - int256(sp), "net quote");

        s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "status stays KnockedOut");
        assertTrue(s.claimPaid, "claim paid");
        assertEq(s.escrow, 0, "floor settled");
        assertEq(s.baseBought, e);
        assertEq(s.strikePaid, strike);
        assertEq(s.lpBase, lpBase0, "nothing unbought");
        assertEq(s.lpQuote, lpQuote0 + strike, "strike to the LPs");
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
        _assertBaseLedger();

        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);

        // LPs redeem before expiry; the hook ends with only rounding dust.
        vm.prank(lpA);
        hook.redeem(id);
        vm.prank(lpB);
        hook.redeem(id);
        s = _series();
        assertLe(s.unpaidBase, 2, "base dust");
        assertLe(s.unpaidQuote, 2, "quote dust");
        _assertBaseLedger();
    }

    /// Partial floor exercise: the unbought part goes to the LPs.
    function test_floor_latchThenPartialExercise() public {
        uint256 e = _series().escrow;
        uint256 claimFunded = _knockOut();
        uint256 lpBase0 = _series().lpBase;
        uint128 part = uint128(e / 3);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.FloorSettled(id, part, e - part);
        vm.prank(holder);
        (uint256 bb,, uint256 c) = hook.exerciseWithMinBase(id, part, part, claimFunded, type(uint256).max, "");
        assertEq(bb, part);
        assertEq(c, claimFunded);
        assertEq(_series().lpBase, lpBase0 + e - part, "unbought floor to the LPs");
        _assertBaseLedger();
    }

    /// Latch then claim: the cash is paid and the floor is forfeited to the LPs.
    function test_floor_latchThenClaim_forfeitsFloor() public {
        uint256 e = _series().escrow;
        uint256 claimFunded = _knockOut();
        uint256 lpBase0 = _series().lpBase;
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.FloorSettled(id, 0, e);
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded);
        RangeCallHook.Series memory s = _series();
        assertEq(s.escrow, 0);
        assertEq(s.lpBase, lpBase0 + e, "floor to the LPs");
        _assertBaseLedger();
    }

    /// Latch: redeem waits for the floor until expiry, then releases it to the LPs; the holder's floor
    /// exercise is closed at expiry but the cash claim never lapses.
    function test_floor_latchThenRedeem_pendingThenReleased() public {
        uint256 e = _series().escrow;
        uint256 claimFunded = _knockOut();
        uint256 lpBase0 = _series().lpBase;
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.FloorPending.selector);
        hook.redeem(id);

        vm.warp(expiry);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");

        vm.prank(lpA);
        (uint256 baseOut,) = hook.redeem(id);
        assertEq(baseOut, FullMath.mulDiv(lpBase0 + e, liqA, tot), "lpA's share includes the floor");
        assertEq(_series().escrow, 0);
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded, "claim still paid after expiry");
        vm.prank(lpB);
        hook.redeem(id);
        _assertBaseLedger();
    }

    /// Lapse: the floor goes back to the LPs with the range.
    function test_floor_lapse_returnsFloor() public {
        uint256 e = _series().escrow;
        vm.warp(expiry);
        hook.close(id);
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Expired));
        assertEq(s.escrow, 0);
        assertEq(s.lpBase, _baseOut(lo, hi, liq) + s.feeBase + e, "range + fees + floor");
        _assertBaseLedger();
    }
}

contract RangeCallFloorSmokeBase0Test is RangeCallFloorSmokeTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallFloorSmokeBase1Test is RangeCallFloorSmokeTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
