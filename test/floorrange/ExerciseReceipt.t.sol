// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {SafeCast} from "v4-core/src/libraries/SafeCast.sol";
import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeLens} from "../../src/floorrange/FloorRangeLens.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

abstract contract ExerciseReceiptTest is FloorRangeFixture {
    FloorRangeLens internal lens;

    function setUp() public override {
        super.setUp();
        lens = new FloorRangeLens();
    }

    function test_receiptPricesPartialExitAndPaysFeesOnAllShares() public {
        uint256 termId = _liveTermChecked(701e18 + 3, 299e18 + 1);
        _churn(2);
        (uint256 booked0, uint256 booked1) = hook.pendingLpFees(termId, lpA);
        FloorRangeLens.ExerciseReceipt memory first = lens.previewExercise(hook, termId, lpA, 11);
        (uint256 bookedBase, uint256 bookedQuote) = _baseQuote(booked0, booked1);
        assertGt(first.baseFees, bookedBase);
        assertGt(first.quoteFees, bookedQuote);
        FloorRangeLens.ExerciseReceipt memory whole = lens.previewExercise(hook, termId, lpA, 701e18 + 3);
        assertEq(first.baseFees, whole.baseFees);
        assertEq(first.quoteFees, whole.quoteFees);
        _executeReceipt(termId, lpA, 11, first);

        FloorRangeLens.ExerciseReceipt memory second = lens.previewExercise(hook, termId, lpA, 91e18);
        assertEq(second.baseFees, 0);
        assertEq(second.quoteFees, 0);
        _executeReceipt(termId, lpA, 91e18, second);
        // lpB's previously booked fees and the new pool fees are paid together on its first exercise.
        _churn(1);
        _moveBase(-1200);
        _executeReceipt(termId, lpB, 299e18 + 1, lens.previewExercise(hook, termId, lpB, 299e18 + 1));
    }

    function test_receiptUsesAccountEligibilityAndTheLiveWindow() public {
        uint256 termId = _liveTermChecked(560e18, 0);
        vm.expectRevert(IFloorRangeHook.ZeroAmount.selector);
        lens.previewExercise(hook, termId, lpA, 0);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        lens.previewExercise(hook, termId, lpA, 560e18 + 1);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        lens.previewExercise(hook, termId, lpB, 1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        lens.previewExercise(hook, termId + 1, lpA, 1);
        _moveBase(1200);
        vm.warp(expiry - 1);
        FloorRangeLens.ExerciseReceipt memory receipt = lens.previewExercise(hook, termId, lpA, 99e18);
        assertEq(receipt.baseDelivered, 0);
        assertEq(receipt.quoteFromEscrow, 0);
        _executeReceipt(termId, lpA, 99e18, receipt);
        vm.warp(expiry);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        lens.previewExercise(hook, termId, lpA, 1);
    }

    function test_receiptSeparatesWalletProceedsFromMinQuoteOut() public {
        uint256 termId = _liveTermChecked(400e18, 100e18);
        _churn(1);
        FloorRangeLens.ExerciseReceipt memory receipt = lens.previewExercise(hook, termId, lpA, 125e18);
        uint256 principal = receipt.quotePrincipal + receipt.quoteFromEscrow;
        assertGt(receipt.quoteFees, 0);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.exercise(termId, 125e18, principal + receipt.quoteFees);
        _executeReceipt(termId, lpA, 125e18, receipt);
    }

    function test_receiptChecksV4RemovalDeltaInEachCurrency() public {
        uint256 termId = _liveTermChecked(400e18, 100e18);
        _churn(1);
        (uint256 fees0, uint256 fees1) = _positionFees(termId, TL, TU);
        (uint256 baseFees, uint256 quoteFees) = _baseQuote(fees0, fees1);
        assertGt(baseFees, 0);
        assertGt(quoteFees, 0);
        uint256 limit = uint128(type(int128).max);
        // Isolate the principal input to exercise the exact v4 boundaries for each token.
        bytes memory preview = abi.encodeCall(IFloorRangeHook.previewExercise, (termId, uint128(10)));
        uint256 baseAtLimit = limit - baseFees;
        uint256 quoteAtLimit = limit - quoteFees;
        vm.mockCall(address(hook), preview, abi.encode(baseAtLimit, quoteAtLimit, limit));
        FloorRangeLens.ExerciseReceipt memory receipt = lens.previewExercise(hook, termId, lpA, 10);
        assertEq(receipt.quoteFromEscrow, limit, "escrow is outside the pool delta");
        vm.mockCall(address(hook), preview, abi.encode(baseAtLimit + 1, quoteAtLimit, 0));
        vm.expectRevert(SafeCast.SafeCastOverflow.selector);
        lens.previewExercise(hook, termId, lpA, 10);
        vm.mockCall(address(hook), preview, abi.encode(baseAtLimit, quoteAtLimit + 1, 0));
        vm.expectRevert(SafeCast.SafeCastOverflow.selector);
        lens.previewExercise(hook, termId, lpA, 10);
        vm.mockCall(address(hook), preview, abi.encode(type(uint256).max, 0, 0));
        vm.expectRevert(SafeCast.SafeCastOverflow.selector);
        lens.previewExercise(hook, termId, lpA, 10);
    }

    function _executeReceipt(uint256 termId, address lp, uint128 shares, FloorRangeLens.ExerciseReceipt memory receipt)
        private
    {
        uint256 beforeBase = _bal(base, lp);
        uint256 beforeQuote = _bal(quote, lp);
        uint256 principal = receipt.quotePrincipal + receipt.quoteFromEscrow;
        vm.prank(lp);
        (uint256 delivered, uint256 received) = hook.exercise(termId, shares, principal);
        assertEq(delivered, receipt.baseDelivered);
        assertEq(received, principal);
        assertEq(_bal(base, lp) - beforeBase, receipt.baseFees);
        assertEq(_bal(quote, lp) - beforeQuote, principal + receipt.quoteFees);
    }
}

contract ExerciseReceiptTest_Base0 is ExerciseReceiptTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract ExerciseReceiptTest_Base1 is ExerciseReceiptTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
