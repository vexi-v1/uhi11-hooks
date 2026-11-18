// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {RangeCallMockBuyer} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

/// @notice Expiry, knock-out claims and paying once (X1-X3, L6, L10 with exercise; I11, I12, I13, I21).
abstract contract RangeCallExpiryTest is RangeCallSoldFixture {
    function _knockOut() internal returns (uint256 claimFunded) {
        _swapToDocTick(750);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        claimFunded = hook.receipt(id).claimFunded;
        uint256 base0 = _baseOut(lo, hi, liq);
        uint256 uncapped = _fullY(lo, hi, liq) - _strikeQuote(lo, hi, base0);
        uint256 cap = _capQuote(lo, hi, base0);
        assertEq(claimFunded, uncapped < cap ? uncapped : cap, "I7 claimFunded");
        assertGt(claimFunded, 0);
    }

    /// X1 (I12): exercise works at `expiry - 1` and reverts with `WrongPhase(Lapsed)` at `expiry` and
    /// `expiry + 1`; `close` reverts at `expiry - 1` and works at `expiry`.
    function test_I12_exerciseAndCloseAtTheExpiryBoundary() public {
        _toInside(400);
        vm.warp(expiry - 1);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.close(id);
        uint256 snap = vm.snapshotState();
        Ex memory e = _expectExercise(id, type(uint128).max);
        _exerciseAs(holder, type(uint128).max);
        _assertExercised(id, e);
        vm.revertToState(snap);

        vm.warp(expiry);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.warp(expiry + 1);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.exercise(id, 0, 0, 0, "");
        hook.close(id);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Expired), "closed at expiry");
    }

    /// Exercise after expiry reverts also for a holder contract with a callback, and the callback never runs.
    function test_I12_exerciseAfterExpiry_reverts_callbackNeverRuns() public {
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        vm.warp(expiry);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        buyer.exercise(id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SellPool, 0));
        assertEq(buyer.calls(), 0, "no callback");
        assertEq(_positionLiquidity(id), liq, "position untouched");
    }

    /// X2 (I12, I18): in the money at expiry and not exercised: a swap past the cap does not latch, the right
    /// cannot move, `close` gives the whole position to the LPs, the holder receives nothing, and
    /// `lpVsPlain == premium`.
    function test_I12_I18_inTheMoneyAtExpiry_holderGetsNothing() public {
        _toInside(400);
        vm.warp(expiry);
        uint256 hq = _erc20(quoteC, holder);
        uint256 hb = _erc20(base, holder);
        _swapToDocTick(800);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Lapsed), "not latched after expiry");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.RightNotTransferable.selector);
        hook.transfer(stranger, id, 1);

        (uint256 x, uint256 y) = _principal(lo, hi, liq);
        (uint256 fb, uint256 fq) = _pendingFees(id);
        assertEq(x, 0, "all base sold");
        hook.close(id);
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.Expired));
        assertEq(r.lpBase, x + fb, "LPs: the whole position, base");
        assertEq(r.lpQuote, y + fq, "LPs: the whole position, quote");
        assertEq(r.claimFunded + r.baseBought + r.strikePaid, 0, "nothing for the holder");
        assertEq(hook.lpVsPlain(id), int256(premium), "receipt +premium");
        assertEq(_erc20(quoteC, holder), hq, "holder quote unchanged");
        assertEq(_erc20(base, holder), hb, "holder base unchanged");
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
        _assertCustody(id);
    }

    /// X3 (I13): a knock-out claim is paid long after expiry and after every LP has redeemed.
    function test_I13_claimLongAfterExpiry_afterEveryLpRedeemed() public {
        uint256 claimFunded = _knockOut();
        vm.warp(expiry + 365 days);
        vm.prank(lpA);
        hook.redeem(id);
        vm.prank(lpB);
        hook.redeem(id);
        assertGe(hook.harnessSeries(id).unpaidQuote, claimFunded, "the claim is still set aside");
        uint256 before = _erc20(quoteC, holder);
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded, "claim");
        assertEq(_erc20(quoteC, holder) - before, claimFunded, "paid");
        assertLe(hook.harnessSeries(id).unpaidQuote, 2, "only LP dust left");
        _assertCustody(id);
    }

    /// I11: a knocked-out right cannot be exercised; it is claimed once, and afterwards it does not exist.
    function test_I11_exerciseAfterKnockOut_revertsAndTheClaimPaysOnce() public {
        uint256 claimFunded = _knockOut();
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exercise(id, 0, 0, 0, "");
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, 0, 0, 0, "");
        assertEq(hook.balanceOf(holder, id), 0, "gone");
    }

    /// I11, I21: an exercised right is burned: a second exercise, a claim and a transfer revert with
    /// `NotHolder`; supply is 1 while live and 0 afterwards.
    function test_I11_I21_exercisedRight_paysOnce() public {
        _toInside(400);
        assertEq(hook.balanceOf(holder, id), 1, "supply 1 while live");
        _exerciseAs(holder, 0);
        assertEq(hook.balanceOf(holder, id), 0, "supply 0 after exercise");
        vm.startPrank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, 0, 0, 0, "");
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transfer(stranger, id, 1);
        vm.stopPrank();
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Exercised));
    }

    /// L6 (I13, I7): after the knock-out the price falls back below the strike; `claimFunded` is unchanged and
    /// `claim` pays it.
    function test_I13_crossingAndReversal_claimUnchanged() public {
        uint256 claimFunded = _knockOut();
        _swapToDocTick(-100);
        assertFalse(_entered(_tick(), lo, hi), "back below the strike");
        assertEq(hook.receipt(id).claimFunded, claimFunded, "unchanged");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut));
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded, "paid in full");
    }
}

contract RangeCallExpiryBase0Test is RangeCallExpiryTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallExpiryBase1Test is RangeCallExpiryTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
