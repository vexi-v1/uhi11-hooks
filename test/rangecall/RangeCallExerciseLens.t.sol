// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";

abstract contract RangeCallExerciseLensTest is RangeCallSoldFixture {
    RangeCallExerciseLens private lens;

    function setUp() public override {
        super.setUp();
        lens = new RangeCallExerciseLens();
    }

    function _checkExecution(uint128 requested, uint16 tolerance) private {
        (RangeCallExerciseLens.ExerciseQuote memory q, bytes memory callData) =
            lens.prepareExercise(hook, id, requested, tolerance, "");
        assertEq(q.minClaim, (q.claimAmount * (10_000 - tolerance) + 9_999) / 10_000);
        assertEq(q.maxStrike, q.strikePaid * (10_000 + uint256(tolerance)) / 10_000);

        uint256 baseBefore = _erc20(base, holder);
        uint256 quoteBefore = _erc20(quoteC, holder);
        vm.prank(holder);
        (bool ok, bytes memory result) = address(hook).call(callData);
        assertTrue(ok, "holder can execute prepared bytes");
        (uint256 bought, uint256 paid, uint256 claim) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, q.baseBought);
        assertEq(paid, q.strikePaid);
        assertEq(claim, q.claimAmount);
        assertEq(_erc20(base, holder), baseBefore + bought);
        assertEq(_erc20(quoteC, holder), quoteBefore + q.quoteReceived - q.quoteDue);
        assertTrue(q.quoteReceived == 0 || q.quoteDue == 0);
    }

    function test_quoteCashOnlyDustPartialAndFullMatchSettlement() public {
        _toInside(400);
        uint128[4] memory requests = [uint128(0), 1, 123e18, type(uint128).max];
        for (uint256 i; i < requests.length; ++i) {
            uint256 snapshot = vm.snapshotState();
            _checkExecution(requests[i], 0);
            vm.revertToState(snapshot);
        }
    }

    function testFuzz_partialQuoteMatchesSettlement(uint128 requested, uint16 tolerance) public {
        _toInside(400);
        (,, uint256 remaining,,) = hook.quote(id);
        _checkExecution(uint128(bound(requested, 1, remaining - 1)), uint16(bound(tolerance, 0, 10_000)));
    }

    function test_quoteBeforeRangeAndAtExpiredOrKnockedOutSeries() public {
        vm.expectRevert(IRangeCall.NothingToExercise.selector);
        lens.prepareExercise(hook, id, 0, 0, "");
        uint256 snapshot = vm.snapshotState();
        _checkExecution(type(uint128).max, 10_000);
        vm.revertToState(snapshot);

        vm.warp(expiry);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.Lapsed));
        lens.prepareExercise(hook, id, 1, 0, "");
        vm.revertToState(snapshot);
        _swapToDocTick(CAP + 10);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.KnockedOut));
        lens.prepareExercise(hook, id, 1, 0, "");
    }

    function test_rejectsInvalidToleranceAndEncodesHolderCallback() public {
        vm.expectRevert(RangeCallExerciseLens.InvalidTolerance.selector);
        lens.prepareExercise(hook, id, 1, 10_001, "");
        bytes memory callbackData = hex"deadbeef";
        (RangeCallExerciseLens.ExerciseQuote memory q, bytes memory data) =
            lens.prepareExercise(hook, id, 1, 25, callbackData);
        assertEq(data, abi.encodeCall(IRangeCall.exercise, (id, 1, q.minClaim, q.maxStrike, callbackData)));
    }

    function test_staleBaseMinimumPreservesRightAndLegacyExerciseCanFillLess() public {
        _toInside(400);
        uint128 requested = type(uint128).max;
        (RangeCallExerciseLens.ExerciseQuote memory beforeMove,) = lens.prepareExercise(hook, id, requested, 10_000, "");
        uint128 minimum = uint128(beforeMove.baseBought);
        // A wallet cannot implement a callback. A BaseBelowMin failure also proves the guard precedes it.
        (, bytes memory guarded) = lens.prepareExerciseWithMinBase(hook, id, requested, minimum, 10_000, hex"01");
        _swapToDocTick(415);
        (,, uint256 remaining,,) = hook.quote(id);
        assertLt(remaining, minimum);
        vm.prank(holder);
        (bool ok, bytes memory reason) = address(hook).call(guarded);
        assertFalse(ok);
        assertEq(bytes4(reason), IRangeCall.BaseBelowMin.selector);
        assertEq(hook.balanceOf(holder, id), 1);
        assertEq(uint256(hook.phase(id)), uint256(IRangeCall.Phase.Live));

        // Bytes generated against the original published five-argument ABI still work.
        bytes memory legacy = abi.encodeWithSignature(
            "exercise(uint256,uint128,uint256,uint256,bytes)", id, requested, 0, type(uint256).max, bytes("")
        );
        vm.prank(holder);
        (bool filled, bytes memory result) = address(hook).call(legacy);
        assertTrue(filled);
        (uint256 bought,,) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, remaining);
    }

    function test_guardedPartialRequiresHolderAndFillsAtExactMinimum() public {
        _toInside(400);
        uint128 requested = 51e18 + 3;
        vm.expectRevert(IRangeCall.BaseBelowMin.selector);
        lens.prepareExerciseWithMinBase(hook, id, requested, requested + 1, 0, "");
        (RangeCallExerciseLens.ExerciseQuote memory q, bytes memory data) =
            lens.prepareExerciseWithMinBase(hook, id, requested, requested, 0, "");

        (bool unauthorized, bytes memory reason) = address(hook).call(data);
        assertFalse(unauthorized);
        assertEq(bytes4(reason), IRangeCall.NotHolder.selector);
        vm.prank(holder);
        (bool ok, bytes memory result) = address(hook).call(data);
        assertTrue(ok);
        (uint256 bought, uint256 paid, uint256 claim) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, requested);
        assertEq(paid, q.strikePaid);
        assertEq(claim, q.claimAmount);
        assertEq(hook.balanceOf(holder, id), 0);
    }

    function test_staleClaimLimitCanRejectWithoutConsumingTheRight() public {
        _toInside(400);
        (, bytes memory callData) = lens.prepareExercise(hook, id, 0, 0, "");
        _swapToDocTick(390);
        vm.prank(holder);
        (bool ok, bytes memory reason) = address(hook).call(callData);
        assertFalse(ok);
        assertEq(bytes4(reason), IRangeCall.ClaimBelowMin.selector);
        assertEq(hook.balanceOf(holder, id), 1);
        _checkExecution(0, 0);
    }
}

contract RangeCallExerciseLensBase0Test is RangeCallExerciseLensTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallExerciseLensBase1Test is RangeCallExerciseLensTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
