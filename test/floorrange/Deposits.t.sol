// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture, AtomicLp} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Vm} from "forge-std/Vm.sol";
import {FullMath as FullMathLib} from "v4-core/src/libraries/FullMath.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @notice LP deposits and withdrawals before activation, share accounting and LP-only fees.
abstract contract DepositsTest is FloorRangeFixture {
    /// @dev Several LPs, one of them holding a single unit of liquidity, deposit at different prices,
    ///      fees accrue, one LP adds more, all withdraw in the Deposit phase, one deposits again into
    ///      the empty position. Every token movement is checked to the wei against the model.
    function test_lpShares_exactToTheWei_severalLps() public {
        uint256 termId = _open();

        // First deposit of the term: sharesBefore == 0, the accumulator is not touched.
        _depositChecked(lpA, termId, 1000e18);
        assertEq(hook.getTerm(termId).lpFeeGrowth0X128, 0);
        assertEq(hook.getTerm(termId).lpFeeGrowth1X128, 0);

        _churn(3);
        _moveBase(200);
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0, "fees0 accrued");
        assertGt(f1, 0, "fees1 accrued");

        // Second LP at another price inside the range; the fees so far are credited to lpA alone.
        _depositChecked(lpB, termId, 337e18 + 123_456_789);
        assertEq(hook.getTerm(termId).lpFeeGrowth0X128, ghost[termId].g0);
        assertEq(hook.getTerm(termId).lpFeeGrowth1X128, ghost[termId].g1);
        (uint256 pa0, uint256 pa1) = hook.pendingLpFees(termId, lpA);
        assertEq(pa0, _ghostPendingAt(termId, lpA, 0));
        assertEq(pa1, _ghostPendingAt(termId, lpA, 1));
        // lpA owns every share before this deposit: it is owed the whole collection up to rounding.
        assertLe(f0 - pa0, 1);
        assertLe(f1 - pa1, 1);

        // A very small LP: one unit of liquidity.
        _moveBase(-150);
        _depositChecked(lpC, termId, 1);

        // lpA adds more: its pending fees are paid to it in the same call.
        _churn(1);
        _moveBase(-90);
        _depositChecked(lpA, termId, 5e18 + 7);
        assertEq(hook.lpAccount(termId, lpA).shares, 1005e18 + 7);

        _churn(2);
        _moveBase(-400);

        // Everybody leaves in the Deposit phase.
        _assertPhase(termId, IFloorRangeHook.Phase.Deposit);
        (uint256 c0, uint256 c1) = _withdrawChecked(lpC, termId);
        // One unit of liquidity at these prices: the add rounded up, the removal rounds down.
        assertLe(c0, 1);
        assertLe(c1, 1);
        _withdrawChecked(lpA, termId);
        _withdrawChecked(lpB, termId);
        assertEq(hook.getTerm(termId).totalShares, 0);
        assertEq(_positionLiquidity(termId, TL, TU), 0);

        // Redeposit into the emptied position after fees had accrued: sharesBefore == 0 again.
        uint256 g0 = hook.getTerm(termId).lpFeeGrowth0X128;
        uint256 g1 = hook.getTerm(termId).lpFeeGrowth1X128;
        assertGt(g0, 0);
        _depositChecked(lpB, termId, 10e18);
        assertEq(hook.getTerm(termId).lpFeeGrowth0X128, g0);
        assertEq(hook.getTerm(termId).lpFeeGrowth1X128, g1);
        (uint256 pb0, uint256 pb1) = hook.pendingLpFees(termId, lpB);
        assertEq(pb0 + pb1, 0);

        // The hook keeps exactly the rounding dust of the fee split, and nothing else.
        _assertHookHoldsOnlyDust(termId, 5);
    }

    /// @notice Withdrawal in the Deposit phase: principal is the 6.3 removal amount, fees are the LP's accrued fees (I1, I9).
    function test_withdraw_inDepositPhase() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 250e18);
        _churn(2);
        _moveBase(100);
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0);
        assertGt(f1, 0);

        vm.recordLogs();
        _withdrawChecked(lpB, termId);
        assertEq(_positionLiquidity(termId, TL, TU), 1000e18);
        _assertFeesCollectedLpOnly(vm.getRecordedLogs(), termId, f0, f1);

        // lpB has nothing left; a stranger never had anything.
        vm.prank(lpB);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);
        vm.prank(stranger);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);
        vm.prank(stranger);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        hook.withdraw(termId + 1);
    }

    /// @notice Withdrawals in the Deposit phase close halfway through the deposit window (the later half,
    ///         rounded down, is closed); deposits stay open until depositEnd; the check comes after the
    ///         phase check and before `NothingToClaim` (I10).
    function test_withdraw_closesHalfwayThroughDepositWindow() public {
        uint256 termId = _open(); // one-hour window
        uint40 withdrawEnd = hook.getTerm(termId).withdrawEnd;
        assertEq(withdrawEnd, depositEnd - 30 minutes);
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 250e18);
        vm.warp(withdrawEnd - 1);
        _withdrawChecked(lpB, termId); // the last second it is open
        vm.warp(withdrawEnd);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.WithdrawalsClosed.selector);
        hook.withdraw(termId);
        vm.prank(stranger); // the order: closed before nothing-to-claim
        vm.expectRevert(IFloorRangeHook.WithdrawalsClosed.selector);
        hook.withdraw(termId);
        _depositChecked(lpB, termId, 100e18); // deposits are still open
        vm.warp(depositEnd - 1);
        _depositChecked(lpC, termId, 1);
        vm.prank(lpC);
        vm.expectRevert(IFloorRangeHook.WithdrawalsClosed.selector);
        hook.withdraw(termId);
        // A void term pays everyone back whatever the time.
        vm.warp(auctionEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        _withdrawChecked(lpA, termId);
        _withdrawChecked(lpB, termId);
        _withdrawChecked(lpC, termId);

        // The shortest window (10 minutes) and an odd one: the closed part is half the window rounded down.
        _moveTo(key, SQRT_PRICE_1_1);
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.depositEnd = uint40(block.timestamp + 10 minutes);
        uint256 t2 = _openWith(p);
        assertEq(hook.getTerm(t2).withdrawEnd, block.timestamp + 5 minutes);
        vm.warp(depositEnd);
        _moveTo(key, SQRT_PRICE_1_1);
        p = _defaultParams();
        p.depositEnd = uint40(block.timestamp + 10 minutes + 1);
        uint256 t3 = _openWith(p);
        assertEq(hook.getTerm(t3).withdrawEnd, block.timestamp + 5 minutes + 1);
    }

    /// @notice A term with less than `minLiquidity` at depositEnd is Void; exactly `minLiquidity` reaches
    ///         its auction (section 4.1).
    function test_minLiquidity_voidBelowAuctionAt() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.minLiquidity = 500e18;
        uint256 termId = _openWith(p);
        _deposit(lpA, termId, 300e18);
        _deposit(lpB, termId, 200e18 - 1);
        uint256 snap = vm.snapshotState();
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.underwrite(termId, block.timestamp);
        vm.prank(lpA);
        hook.withdraw(termId);
        vm.revertToState(snap);
        _deposit(lpC, termId, 1); // exactly the minimum
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
        (uint256 amount,) = _underwrite(uw1, termId);
        assertEq(amount, _expectedEscrow(TL, TU, 500e18));
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
    }

    /// @notice Every revert of `deposit` in its specified order (I10).
    function test_deposit_reverts() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.maxLiquidity = 1000e18;
        uint256 termId = _openWith(p);

        vm.startPrank(lpA);
        // No such term.
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        hook.deposit(termId + 1, 1, type(uint256).max, type(uint256).max);
        // Zero liquidity.
        vm.expectRevert(IFloorRangeHook.ZeroAmount.selector);
        hook.deposit(termId, 0, type(uint256).max, type(uint256).max);
        vm.stopPrank();

        // Price outside the range on both sides and exactly on a boundary (strict inequality).
        uint256 snap = vm.snapshotState();
        _moveTo(key, _sqrt(TL - 60));
        _expectDepositRevert(lpA, termId, 1e18, IFloorRangeHook.PriceOutOfRange.selector);
        _moveTo(key, _sqrt(TU + 60));
        _expectDepositRevert(lpA, termId, 1e18, IFloorRangeHook.PriceOutOfRange.selector);
        _moveTo(key, _sqrt(TU));
        _expectDepositRevert(lpA, termId, 1e18, IFloorRangeHook.PriceOutOfRange.selector);
        _moveTo(key, _sqrt(TL));
        _expectDepositRevert(lpA, termId, 1e18, IFloorRangeHook.PriceOutOfRange.selector);
        vm.revertToState(snap);

        // Amount caps, each exceeded by one unit, then exactly met.
        (uint256 e0, uint256 e1) = _expectedAdd(TL, TU, 600e18);
        vm.startPrank(lpA);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.deposit(termId, 600e18, e0 - 1, e1);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.deposit(termId, 600e18, e0, e1 - 1);
        hook.deposit(termId, 600e18, e0, e1);
        vm.stopPrank();

        // Liquidity cap: one unit over reverts, exactly reaching it succeeds.
        _expectDepositRevert(lpB, termId, 400e18 + 1, IFloorRangeHook.LiquidityCapExceeded.selector);
        _deposit(lpB, termId, 400e18);
        assertEq(hook.getTerm(termId).totalShares, 1000e18);
        _expectDepositRevert(lpC, termId, 1, IFloorRangeHook.LiquidityCapExceeded.selector);

        // After the deposit window.
        vm.warp(depositEnd);
        _expectDepositRevert(
            lpA,
            termId,
            1,
            abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Auction)
        );
    }

    /// @notice Fees collected before activation are credited to LPs only, pro rata and exact (I6).
    function test_feesBeforeActivation_goToLpsOnly() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _churn(2);
        (uint256 first0, uint256 first1) = _positionFees(termId, TL, TU);
        assertGt(first0, 0);
        assertGt(first1, 0);
        // lpB joins: the first period's fees are collected and credited to lpA alone.
        _depositChecked(lpB, termId, 500e18);
        _assertFirstPeriod(termId, first0, first1);

        _churn(2);
        vm.warp(depositEnd);
        _churn(1); // trading during the auction also accrues to the LPs
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);

        (uint256 second0, uint256 second1) = _ghostCollect(termId, TL, TU);
        assertGt(second0, 0);
        assertGt(second1, 0);
        uint256 escrow = _activateLpOnly(termId, second0, second1);

        // Each LP is owed exactly the model's amount: lpA all of the first period, both pro rata after.
        _assertPendingMatchesModel(termId, lpA);
        (uint256 b0, uint256 b1) = _assertPendingMatchesModel(termId, lpB);
        assertGt(b0, 0);
        assertGt(b1, 0);
        // lpB's part of the second period is a third (500 of 1,500), up to rounding.
        assertApproxEqAbs(b0 * 3, second0, 3);
        assertApproxEqAbs(b1 * 3, second1, 3);
        // The hook holds the escrow plus every collected fee (the LPs' fees stay in the hook until paid).
        Ghost storage g = ghost[termId];
        assertEq(_bal(quote, address(hook)), escrow + _quoteSide(g.collected0, g.collected1));
        assertEq(_bal(base, address(hook)), _baseSide(g.collected0, g.collected1));
    }

    /// @dev Activates with uw1 and checks that the collection at activation is LP-only and that the
    ///      underwriter paid exactly the escrow and was credited no fee.
    function _activateLpOnly(uint256 termId, uint256 f0, uint256 f1) internal returns (uint256 escrow) {
        escrow = _expectedEscrow(TL, TU, 1500e18);
        uint256 uwQuote = _bal(quote, uw1);
        uint256 uwBase = _bal(base, uw1);
        vm.recordLogs();
        _underwrite(uw1, termId);
        _assertFeesCollectedLpOnly(vm.getRecordedLogs(), termId, f0, f1);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        assertEq(uwQuote - _bal(quote, uw1), escrow);
        assertEq(_bal(base, uw1), uwBase);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertEq(r.feesEarned0 + r.feesEarned1 + r.feesPaid0 + r.feesPaid1, 0);
    }

    /// @dev Non-goal 15: while the position is empty anyone can move the price for gas only and make
    ///      `openTerm` or `deposit` revert. The recovery is a contract LP that sets the price and deposits
    ///      in one transaction.
    function test_emptyPool_priceGrief() public {
        uint256 s0 = _bal(currency0, stranger);
        uint256 s1 = _bal(currency1, stranger);
        uint160 far = _sqrt(-3000);

        // Before openTerm: a 1-wei swap moves the empty pool far away; nothing changes hands.
        _strangerNudge(true, far);
        (uint160 s,) = _slot0(key);
        assertEq(s, far);
        assertEq(_bal(currency0, stranger), s0);
        assertEq(_bal(currency1, stranger), s1);
        IFloorRangeHook.TermParams memory p = _defaultParams();
        vm.prank(curator);
        vm.expectRevert(IFloorRangeHook.RangeOutsideLimits.selector);
        hook.openTerm(p);

        // Moved back (again for free), the term opens; then the stranger moves the empty pool again.
        _strangerNudge(false, SQRT_PRICE_1_1);
        uint256 termId = _open();
        _strangerNudge(true, far);
        _expectDepositRevert(lpA, termId, 1000e18, IFloorRangeHook.PriceOutOfRange.selector);
        assertEq(_bal(currency0, stranger), s0);
        assertEq(_bal(currency1, stranger), s1);

        // Recovery: a contract LP sets the price and deposits atomically, and holds the shares.
        AtomicLp atomic = new AtomicLp(hook, swapRouter);
        _fund(currency0, address(atomic), FUNDS, address(this));
        _fund(currency1, address(atomic), FUNDS, address(this));
        atomic.approve(currency0, address(hook));
        atomic.approve(currency1, address(hook));
        atomic.moveAndDeposit(key, false, SQRT_PRICE_1_1, termId, 1000e18);
        assertEq(hook.lpAccount(termId, address(atomic)).shares, 1000e18);
        assertEq(_positionLiquidity(termId, TL, TU), 1000e18);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev lpA alone held the position in the first period: it is owed the whole collection up to rounding.
    function _assertFirstPeriod(uint256 termId, uint256 first0, uint256 first1) internal view {
        (uint256 a0, uint256 a1) = hook.pendingLpFees(termId, lpA);
        assertEq(a0, FullMathView.mulDivQ128(1000e18, ghost[termId].g0));
        assertEq(a1, FullMathView.mulDivQ128(1000e18, ghost[termId].g1));
        assertLe(first0 - a0, 1);
        assertLe(first1 - a1, 1);
    }

    function _assertPendingMatchesModel(uint256 termId, address lp) internal view returns (uint256 o0, uint256 o1) {
        (uint256 e0, uint256 e1) = _ghostPending(termId, lp);
        (o0, o1) = hook.pendingLpFees(termId, lp);
        assertEq(o0, e0, "pending0");
        assertEq(o1, e1, "pending1");
    }

    function _ghostPendingAt(uint256 termId, address lp, uint256 which) internal view returns (uint256) {
        (uint256 o0, uint256 o1) = _ghostPending(termId, lp);
        return which == 0 ? o0 : o1;
    }

    function _strangerNudge(bool zeroForOne, uint160 target) internal {
        vm.prank(stranger);
        swapRouter.swap(
            key,
            SwapParams({zeroForOne: zeroForOne, amountSpecified: -1, sqrtPriceLimitX96: target}),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ZERO_BYTES
        );
    }

    function _expectDepositRevert(address lp, uint256 termId, uint128 liquidity, bytes4 err) internal {
        _expectDepositRevert(lp, termId, liquidity, abi.encodeWithSelector(err));
    }

    function _expectDepositRevert(address lp, uint256 termId, uint128 liquidity, bytes memory err) internal {
        vm.prank(lp);
        vm.expectRevert(err);
        hook.deposit(termId, liquidity, type(uint256).max, type(uint256).max);
    }

    function _quoteSide(uint256 v0, uint256 v1) internal pure returns (uint256) {
        return _baseIsCurrency0() ? v1 : v0;
    }

    function _baseSide(uint256 v0, uint256 v1) internal pure returns (uint256) {
        return _baseIsCurrency0() ? v0 : v1;
    }

    /// @dev The term's only `FeesCollected` event in `logs` carries `(f0, f1)` and nothing for underwriters.
    function _assertFeesCollectedLpOnly(Vm.Log[] memory logs, uint256 termId, uint256 f0, uint256 f1) internal view {
        uint256 found;
        for (uint256 i; i < logs.length; i++) {
            if (logs[i].emitter != address(hook) || logs[i].topics[0] != IFloorRangeHook.FeesCollected.selector) {
                continue;
            }
            assertEq(uint256(logs[i].topics[1]), termId);
            (uint256 e0, uint256 e1, uint256 u0, uint256 u1) =
                abi.decode(logs[i].data, (uint256, uint256, uint256, uint256));
            assertEq(e0, f0, "collected0");
            assertEq(e1, f1, "collected1");
            assertEq(u0, 0, "toUnderwriter0");
            assertEq(u1, 0, "toUnderwriter1");
            found++;
        }
        assertEq(found, 1, "one FeesCollected");
    }

    /// @dev With no escrow in the hook, its balances equal the fees collected minus the fees paid, which
    ///      is rounding dust bounded by `perCollection` units per collection.
    function _assertHookHoldsOnlyDust(uint256 termId, uint256 perCollection) internal view {
        Ghost storage g = ghost[termId];
        assertEq(_bal(currency0, address(hook)), g.collected0 - g.paid0, "hook dust0");
        assertEq(_bal(currency1, address(hook)), g.collected1 - g.paid1, "hook dust1");
        assertLe(g.collected0 - g.paid0, perCollection * g.collections + 1);
        assertLe(g.collected1 - g.paid1, perCollection * g.collections + 1);
    }
}

/// @dev Small view helper so the test can state the accumulator formula inline.
library FullMathView {
    function mulDivQ128(uint256 shares, uint256 growthX128) internal pure returns (uint256) {
        return FullMathLib.mulDiv(shares, growthX128, 1 << 128);
    }
}

contract DepositsTest_Base0 is DepositsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract DepositsTest_Base1 is DepositsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
