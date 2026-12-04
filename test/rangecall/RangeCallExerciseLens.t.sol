// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";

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

/// @notice The lens on a hook with a floor (`floorBps = 2500`): a live quote covers the range and the escrowed
///         floor, and after a knock-out the lens quotes the pending floor plus the funded cash claim, and the
///         prepared bytes settle on the hook's latched path.
abstract contract RangeCallExerciseLensFloorTest is RangeCallSoldFixture {
    uint16 internal constant FLOOR_BPS = 2500;

    RangeCallExerciseLens private lens;

    function floorBps() internal pure override returns (uint16) {
        return FLOOR_BPS;
    }

    function setUp() public override {
        super.setUp();
        lens = new RangeCallExerciseLens();
    }

    function _receipt() private view returns (IRangeCall.Receipt memory) {
        return lens.receipt(IRangeCall(address(hook)), id);
    }

    /// @dev The floor the sale moved out of the range: the base of `flLiq`, the liquidity it removed.
    function _expectedEscrow() private view returns (uint256) {
        return _baseOut(lo, hi, flLiq);
    }

    /// @dev Knocks the series out inside a third party's swap and checks the floor is still pending.
    function _knockOut() private returns (uint256 escrow) {
        _swapToDocTick(CAP + 10);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        IRangeCall.Receipt memory r = _receipt();
        assertEq(uint8(r.status), uint8(IRangeCall.Status.KnockedOut), "status KnockedOut");
        assertFalse(r.claimPaid, "claim not paid");
        escrow = r.escrow;
        assertGt(escrow, 0, "floor pending");
    }

    /// @dev Prepares with the lens, sends the bytes from the holder and checks the hook's settlement matches.
    function _executePrepared(uint128 requested, uint16 tolerance)
        private
        returns (RangeCallExerciseLens.ExerciseQuote memory q)
    {
        bytes memory callData;
        (q, callData) = lens.prepareExercise(hook, id, requested, tolerance, "");
        assertEq(q.minClaim, (q.claimAmount * (10_000 - tolerance) + 9_999) / 10_000);
        assertEq(q.maxStrike, q.strikePaid * (10_000 + uint256(tolerance)) / 10_000);
        assertTrue(q.quoteReceived == 0 || q.quoteDue == 0);

        uint256 baseBefore = _erc20(base, holder);
        uint256 quoteBefore = _erc20(quoteC, holder);
        vm.prank(holder);
        (bool ok, bytes memory result) = address(hook).call(callData);
        assertTrue(ok, "holder can execute prepared bytes");
        (uint256 bought, uint256 paid, uint256 claim) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, q.baseBought, "base bought");
        assertEq(paid, q.strikePaid, "strike paid");
        assertEq(claim, q.claimAmount, "claim");
        assertEq(_erc20(base, holder), baseBefore + bought, "holder base");
        assertEq(_erc20(quoteC, holder), quoteBefore + q.quoteReceived - q.quoteDue, "holder quote");
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
    }

    function test_floor_receiptReportsEscrowAtSale() public view {
        IRangeCall.Receipt memory r = _receipt();
        assertEq(r.escrow, _expectedEscrow(), "escrow");
        assertGt(r.escrow, 0, "floor escrowed");
        assertEq(r.floorLiquidity, flLiq, "liquidity the sale moved out");
        assertEq(r.liquidity, tot, "liquidity is still every LP share");
        assertEq(_positionLiquidity(id), tot - flLiq, "the rest is in the pool");
        // The floor is held as the hook's base claims; nothing else is base before a settlement.
        assertEq(_claims(base), r.escrow, "escrow held as claims");
    }

    function test_floor_liveQuoteCoversRangeAndFloor() public {
        _toInside(400);
        IRangeCall.Receipt memory r = _receipt();
        (uint256 x,) = _principal(lo, hi, r.liquidity - r.floorLiquidity);
        uint256 e = r.escrow;
        assertGt(e, 0, "floor escrowed");
        (RangeCallExerciseLens.ExerciseQuote memory all,) =
            lens.prepareExercise(hook, id, type(uint128).max, 0, "");
        assertEq(all.baseBought, x + e, "live quote buys the range and the floor");
        assertEq(all.strikePaid, _strikeQuote(lo, hi, x + e), "strike for all");

        // Requests below the range, between the range and range + floor, and above it all settle as quoted.
        uint128[5] memory requests = [uint128(0), 1, uint128(x - 1), uint128(x + e / 2), type(uint128).max];
        for (uint256 i; i < requests.length; ++i) {
            uint256 snapshot = vm.snapshotState();
            RangeCallExerciseLens.ExerciseQuote memory q = _executePrepared(requests[i], 0);
            uint256 expectedBought = requests[i] < x + e ? requests[i] : x + e;
            assertEq(q.baseBought, expectedBought, "bought");
            assertEq(q.strikePaid, _strikeQuote(lo, hi, expectedBought), "strike");
            assertEq(_receipt().escrow, 0, "floor taken by the live exercise");
            vm.revertToState(snapshot);
        }
    }

    function test_floor_latchedQuoteToCalldataExerciseDeliversTheFloor() public {
        uint256 e = _knockOut();
        uint256 funded = _receipt().claimFunded;

        RangeCallExerciseLens.ExerciseQuote memory q = _executePrepared(type(uint128).max, 0);
        assertEq(q.baseBought, e, "the whole floor");
        assertEq(q.strikePaid, _strikeQuote(lo, hi, e), "at the strike");
        assertEq(q.claimAmount, funded, "plus the funded claim");

        IRangeCall.Receipt memory r = _receipt();
        assertEq(uint8(r.status), uint8(IRangeCall.Status.KnockedOut), "status stays KnockedOut");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "phase stays KnockedOut");
        assertTrue(r.claimPaid, "claim paid");
        assertEq(r.escrow, 0, "floor settled");
        assertEq(r.baseBought, e, "baseBought");
        assertEq(r.strikePaid, q.strikePaid, "strikePaid");

        // Settled: nothing is left to quote.
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.KnockedOut));
        lens.prepareExercise(hook, id, type(uint128).max, 0, "");
    }

    function test_floor_latchedCashOnlyDustPartialAndFullMatchSettlement() public {
        uint256 e = _knockOut();
        uint128[5] memory requests = [uint128(0), 1, uint128(e / 3), uint128(e - 1), type(uint128).max];
        for (uint256 i; i < requests.length; ++i) {
            uint256 snapshot = vm.snapshotState();
            RangeCallExerciseLens.ExerciseQuote memory q = _executePrepared(requests[i], 0);
            uint256 expectedBought = requests[i] < e ? requests[i] : e;
            assertEq(q.baseBought, expectedBought, "bought");
            assertEq(q.strikePaid, _strikeQuote(lo, hi, expectedBought), "strike");
            IRangeCall.Receipt memory r = _receipt();
            assertEq(r.escrow, 0, "unbought floor released");
            assertEq(uint8(r.status), uint8(IRangeCall.Status.KnockedOut), "status stays KnockedOut");
            vm.revertToState(snapshot);
        }
    }

    function testFuzz_latchedPartialQuoteMatchesSettlement(uint128 requested, uint16 tolerance) public {
        uint256 e = _knockOut();
        _executePrepared(uint128(bound(requested, 1, e - 1)), uint16(bound(tolerance, 0, 10_000)));
    }

    function test_floor_latchedMinBaseGuardAtExactFloor() public {
        uint256 e = _knockOut();
        uint128 requested = type(uint128).max;
        vm.expectRevert(IRangeCall.BaseBelowMin.selector);
        lens.prepareExerciseWithMinBase(hook, id, requested, uint128(e + 1), 0, "");

        (RangeCallExerciseLens.ExerciseQuote memory q, bytes memory data) =
            lens.prepareExerciseWithMinBase(hook, id, requested, uint128(e), 0, "");
        assertEq(
            data,
            abi.encodeCall(IRangeCall.exerciseWithMinBase, (id, requested, uint128(e), q.minClaim, q.maxStrike, ""))
        );
        (bool unauthorized, bytes memory reason) = address(hook).call(data);
        assertFalse(unauthorized);
        assertEq(bytes4(reason), IRangeCall.NotHolder.selector);

        vm.prank(holder);
        (bool ok, bytes memory result) = address(hook).call(data);
        assertTrue(ok, "minimum equal to the floor fills");
        (uint256 bought, uint256 paid, uint256 claim) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, e);
        assertEq(paid, q.strikePaid);
        assertEq(claim, q.claimAmount);
    }

    function test_floor_latchedLegacyFiveArgumentAbi() public {
        uint256 e = _knockOut();
        uint256 funded = _receipt().claimFunded;
        bytes memory legacy = abi.encodeWithSignature(
            "exercise(uint256,uint128,uint256,uint256,bytes)", id, type(uint128).max, 0, type(uint256).max, bytes("")
        );
        uint256 baseBefore = _erc20(base, holder);
        vm.prank(holder);
        (bool ok, bytes memory result) = address(hook).call(legacy);
        assertTrue(ok, "five-argument exercise works after the knock-out");
        (uint256 bought, uint256 paid, uint256 claim) = abi.decode(result, (uint256, uint256, uint256));
        assertEq(bought, e);
        assertEq(paid, _strikeQuote(lo, hi, e));
        assertEq(claim, funded);
        assertEq(_erc20(base, holder), baseBefore + e);
    }

    function test_floor_latchedStaleProtectionsRejectWithoutConsumingTheRight() public {
        _knockOut();
        (RangeCallExerciseLens.ExerciseQuote memory q,) = lens.prepareExercise(hook, id, type(uint128).max, 0, "");
        // One atom tighter than the quote on each side: the hook refuses and the right survives.
        bytes memory lowStrike = abi.encodeCall(
            IRangeCall.exercise, (id, type(uint128).max, q.minClaim, q.maxStrike - 1, bytes(""))
        );
        vm.prank(holder);
        (bool ok, bytes memory reason) = address(hook).call(lowStrike);
        assertFalse(ok);
        assertEq(bytes4(reason), IRangeCall.StrikeAboveMax.selector);
        bytes memory highClaim = abi.encodeCall(
            IRangeCall.exercise, (id, type(uint128).max, q.minClaim + 1, q.maxStrike, bytes(""))
        );
        vm.prank(holder);
        (ok, reason) = address(hook).call(highClaim);
        assertFalse(ok);
        assertEq(bytes4(reason), IRangeCall.ClaimBelowMin.selector);
        assertEq(hook.balanceOf(holder, id), 1, "right kept");
        assertGt(_receipt().escrow, 0, "floor still pending");
        _executePrepared(type(uint128).max, 0);
    }

    function test_floor_latchedQuoteRejectedAtExpiryAndAfterClaim() public {
        _knockOut();
        uint256 snapshot = vm.snapshotState();
        vm.warp(expiry);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.KnockedOut));
        lens.prepareExercise(hook, id, type(uint128).max, 0, "");
        vm.revertToState(snapshot);

        vm.prank(holder);
        hook.claim(id);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.KnockedOut));
        lens.prepareExercise(hook, id, 0, 0, "");
    }
}

contract RangeCallExerciseLensFloorBase0Test is RangeCallExerciseLensFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallExerciseLensFloorBase1Test is RangeCallExerciseLensFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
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
