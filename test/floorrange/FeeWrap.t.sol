// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeLens} from "../../src/floorrange/FloorRangeLens.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

/// @notice Section 6.6: the LP fee accumulator wraps modulo 2^256, as the PoolManager's fee growth does.
///         A term with one unit of liquidity receives donations of about 2^126 per collection, so the
///         accumulator passes 2^256 within a few collections. The wrap is made to happen inside each
///         function that collects fees (`deposit`, `withdraw`, `underwrite`, `exercise`, `settleTerm`), and
///         every LP and the underwriter are then paid exactly what the independent model says. With checked
///         arithmetic the wrapping collection would revert and the term's funds would be stuck.
abstract contract FeeWrapTest is FloorRangeFixture {
    /// @dev One donation of the first loop: under 2^127 (the PoolManager casts fees to int128) and not a
    ///      power of two, so the wrap does not land on zero.
    uint256 internal constant DONATION = (1 << 126) + 12_345;
    /// @dev Room left below 2^256 when the accumulator is "near the top".
    uint256 internal constant ROOM = 1 << 250;
    /// @dev Donation that takes a near-top accumulator past 2^256 in one collection with two shares.
    uint256 internal constant WRAP = 1 << 125;

    /// @dev The LP that alone holds the term's one unit of liquidity between two rounds, and the other one.
    address internal holder;
    address internal other;

    /// @notice Wraps both accumulators in each fee-collecting function and drains the hook to dust.
    function test_lpFeeAccumulator_wrapsInEveryCollection() public {
        // Term 1: wrap in deposit, then in withdraw, then in underwrite.
        uint256 t1 = _openWrapTerm();
        _wrapInDeposit(t1);
        _wrapInWithdraw(t1);
        _raiseNearTop(t1);
        _depositChecked(other, t1, 1);
        vm.warp(depositEnd);
        _donate(WRAP);
        uint256 g = _growth0(t1);
        _underwriteChecked(uw1, t1);
        _assertWrapped(t1, g);
        _exerciseChecked(other, t1, 1);
        vm.warp(expiry);
        _settleChecked(t1);
        _withdrawSettledChecked(holder, t1);
        _claimChecked(uw1, t1);

        // Term 2: wrap in exercise (activated: the underwriter takes its share first).
        uint256 t2 = _openWrapTerm();
        _raiseNearTop(t2);
        _depositChecked(other, t2, 1);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, t2); // no fees since the last collection: the accumulator does not move
        _donate(WRAP);
        g = _growth0(t2);
        _exerciseWithReceipt(t2);
        _assertWrapped(t2, g);
        vm.warp(expiry);
        _settleChecked(t2);
        _withdrawSettledChecked(holder, t2);
        _claimChecked(uw1, t2);

        // Term 3: wrap in settleTerm, with fees accrued after expiry.
        uint256 t3 = _openWrapTerm();
        _raiseNearTop(t3);
        _depositChecked(other, t3, 1);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, t3);
        vm.warp(expiry);
        _donate(WRAP);
        g = _growth0(t3);
        _settleChecked(t3);
        _assertWrapped(t3, g);
        _withdrawSettledChecked(holder, t3);
        _withdrawSettledChecked(other, t3);
        _claimChecked(uw1, t3);

        // Every party was paid exactly the model's amounts; only rounding dust is left in the hook.
        _assertSolvent(_actors());
        uint256 dust = 2;
        for (uint256 id = t1; id <= t3; id++) {
            dust += 2 * (ghost[id].collections + ghost[id].ops);
        }
        assertLe(_bal(currency0, address(hook)), dust, "residue0 is dust");
        assertLe(_bal(currency1, address(hook)), dust, "residue1 is dust");
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _exerciseWithReceipt(uint256 termId) internal {
        FloorRangeLens lens = new FloorRangeLens();
        FloorRangeLens.ExerciseReceipt memory receipt = lens.previewExercise(hook, termId, other, 1);
        uint256 beforeBase = _bal(base, other);
        uint256 beforeQuote = _bal(quote, other);
        (uint256 delivered, uint256 principal) = _exerciseChecked(other, termId, 1);
        assertEq(receipt.baseDelivered, delivered);
        assertEq(receipt.quotePrincipal + receipt.quoteFromEscrow, principal);
        assertGt(receipt.baseFees, 0);
        assertGt(receipt.quoteFees, 0);
        assertEq(receipt.baseFees, _bal(base, other) - beforeBase);
        assertEq(receipt.quoteFees + principal, _bal(quote, other) - beforeQuote);
    }

    /// @dev Opens a default term in which `lpA` holds the one unit of liquidity.
    function _openWrapTerm() internal returns (uint256 termId) {
        _moveTo(key, SQRT_PRICE_1_1);
        termId = _open();
        (holder, other) = (lpA, lpB);
        _depositChecked(holder, termId, 1);
    }

    /// @dev The loop of the finding: donate about 2^126 of each token to the one unit of liquidity, then
    ///      collect with a one-unit deposit by the other LP, until the accumulator has decreased.
    function _wrapInDeposit(uint256 termId) internal {
        bool wrapped;
        for (uint256 i; i < 8 && !wrapped; i++) {
            _donate(DONATION);
            uint256 g = _growth0(termId);
            _depositChecked(other, termId, 1); // collection with sharesBefore == 1
            wrapped = _growth0(termId) < g;
            // The model value modulo 2^256 is the hook's value, and the holder's pending fees are exactly
            // the one donation it earned alone since its mark (the PoolManager pays the full amount).
            _assertAccumulatorsMatchModel(termId);
            (uint256 p0, uint256 p1) = hook.pendingLpFees(termId, holder);
            (uint256 m0, uint256 m1) = _ghostPending(termId, holder);
            assertEq(p0, m0, "pending0 == model");
            assertEq(p1, m1, "pending1 == model");
            assertEq(p0, DONATION, "pending0 == the donation");
            assertEq(p1, DONATION, "pending1 == the donation");
            _withdrawChecked(holder, termId);
            (holder, other) = (other, holder);
        }
        assertTrue(wrapped, "the accumulator wrapped in a deposit");
    }

    /// @dev Raises the accumulator near 2^256, then wraps it in a withdrawal with two shares in the term.
    function _wrapInWithdraw(uint256 termId) internal {
        _raiseNearTop(termId);
        _depositChecked(other, termId, 1);
        _donate(WRAP);
        uint256 g = _growth0(termId);
        _withdrawChecked(other, termId); // collection with sharesBefore == 2
        _assertWrapped(termId, g);
    }

    /// @dev Rounds of (donation, one-unit deposit by the other LP, withdrawal by the holder) that take the
    ///      accumulator to within `ROOM` (plus less than 2^128) below 2^256. Each LP's growth between two of
    ///      its marks stays one donation, so every payout is the exact amount earned.
    function _raiseNearTop(uint256 termId) internal {
        for (uint256 i; i < 16; i++) {
            uint256 gap = type(uint256).max - _growth0(termId);
            if (gap <= ROOM) return;
            uint256 f = (gap - ROOM) >> 128;
            if (f == 0) return;
            if (f > 1 << 126) f = 1 << 126;
            _donate(f);
            _depositChecked(other, termId, 1);
            _withdrawChecked(holder, termId);
            (holder, other) = (other, holder);
        }
        revert("accumulator not raised");
    }

    function _donate(uint256 amount) internal {
        donateRouter.donate(key, amount, amount, ZERO_BYTES);
    }

    function _growth0(uint256 termId) internal view returns (uint256) {
        return hook.getTerm(termId).lpFeeGrowth0X128;
    }

    function _assertAccumulatorsMatchModel(uint256 termId) internal view {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.lpFeeGrowth0X128, ghost[termId].g0, "lpFeeGrowth0 == model mod 2^256");
        assertEq(t.lpFeeGrowth1X128, ghost[termId].g1, "lpFeeGrowth1 == model mod 2^256");
    }

    /// @dev The accumulators fell below their value before the call (they passed 2^256) and match the model.
    function _assertWrapped(uint256 termId, uint256 before) internal view {
        assertGt(before, type(uint256).max - ROOM - (1 << 128), "was near the top");
        assertLt(_growth0(termId), before, "wrapped");
        assertLt(hook.getTerm(termId).lpFeeGrowth1X128, before, "wrapped (1)");
        _assertAccumulatorsMatchModel(termId);
    }
}

contract FeeWrapTest_Base0 is FeeWrapTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract FeeWrapTest_Base1 is FeeWrapTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
