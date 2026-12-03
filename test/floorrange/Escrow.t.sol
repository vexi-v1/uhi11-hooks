// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Vm} from "forge-std/Vm.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";

/// @notice The escrow target, the fee-share auction, activation and the void path.
abstract contract EscrowTest is FloorRangeFixture {
    // ------------------------------------------------------------------------------------------------
    // Escrow target
    // ------------------------------------------------------------------------------------------------

    /// @dev The target equals the floor price times the most base the range can hold, both computed
    ///      from the ticks and the liquidity, for several liquidity amounts and two ranges.
    function test_escrowTarget_isFloorPriceTimesMaxBase() public {
        _checkEscrowForRange(TL, TU);
        _checkEscrowForRange(-1200, 600);
    }

    /// @dev Orientation check against real numbers (section 6.7): for the default range the escrow is
    ///      0.07725 quote per unit of liquidity, whichever token is the base.
    function test_escrowTarget_matchesWorkedExample() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        uint256 target = hook.escrowTarget(termId);
        assertApproxEqRel(target, 77.25e18, 0.0005e18);
        // The floor price itself is 1.0001^-840 = 0.919435 quote per base.
        assertApproxEqRel(hook.getTerm(termId).floorPriceX96, FullMath.mulDiv(0.919435e18, Q96, 1e18), 0.00001e18);
        // The LP's deposit was worth 0.08226 quote per unit of liquidity: the escrow is about 94% of it.
        (uint256 a0, uint256 a1) = _expectedAdd(TL, TU, 1000e18);
        assertApproxEqRel(target * 1e18 / (a0 + a1), 0.939e18, 0.001e18);
    }

    /// @notice The escrow views are zero without shares and floorPayout matches the formula.
    function test_escrowRequired_isZeroWithoutShares() public {
        uint256 termId = _open();
        assertEq(hook.escrowTarget(termId), 0);
        assertEq(hook.escrowRequired(termId), 0);
        assertEq(hook.floorPayout(termId, 0), 0);
        assertEq(hook.floorPayout(termId, 1000e18), FullMath.mulDiv(_maxBase(TL, TU, 1000e18, false), _floorPriceX96(TL, TU), Q96));
    }

    // ------------------------------------------------------------------------------------------------
    // Auction
    // ------------------------------------------------------------------------------------------------

    /// @notice The offered fee share at the first second, a quarter, the middle, three quarters and the last second (I7).
    function test_auction_shareCurve() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.offeredSharePips(termId);

        uint256 window = auctionEnd - depositEnd;
        assertEq(window, 3600);
        // First second, quarter, middle, three quarters, last second.
        vm.warp(depositEnd);
        assertEq(hook.offeredSharePips(termId), 100_000);
        vm.warp(depositEnd + 900);
        assertEq(hook.offeredSharePips(termId), 175_000);
        vm.warp(depositEnd + 1800);
        assertEq(hook.offeredSharePips(termId), 250_000);
        vm.warp(depositEnd + 2700);
        assertEq(hook.offeredSharePips(termId), 325_000);
        vm.warp(auctionEnd - 1);
        // 100,000 + floor(300,000 * 3,599 / 3,600) = 100,000 + 299,916
        assertEq(hook.offeredSharePips(termId), 399_916);
        assertEq(hook.offeredSharePips(termId), 100_000 + FullMath.mulDiv(300_000, 3599, 3600));
        vm.warp(auctionEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.offeredSharePips(termId);
    }

    /// @notice With minSharePips == maxSharePips the offer is flat and the fill records it (I7).
    function test_auction_flatCurveWhenMinEqualsMax() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.minSharePips = 250_000;
        p.maxSharePips = 250_000;
        uint256 termId = _openWith(p);
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        assertEq(hook.offeredSharePips(termId), 250_000);
        vm.warp(auctionEnd - 1);
        assertEq(hook.offeredSharePips(termId), 250_000);
        (, uint24 share) = _underwrite(uw1, termId);
        assertEq(share, 250_000);
    }

    // ------------------------------------------------------------------------------------------------
    // Underwriting and activation
    // ------------------------------------------------------------------------------------------------

    /// @notice One fill escrows exactly the target and activates the term; a later candidate is too late (I2, I7, I8).
    function test_underwrite_fillsWholeTargetAndActivates() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        _deposit(lpB, termId, 234e18 + 5);
        uint128 shares = 1234e18 + 5;
        uint256 expectedEscrow = _expectedEscrow(TL, TU, shares);
        vm.warp(depositEnd + 1980);
        uint24 expectedShare = uint24(100_000 + FullMath.mulDiv(300_000, 1980, 3600));
        assertEq(expectedShare, 265_000);

        uint256 uwBefore = _bal(quote, uw1);
        uint256 hookBefore = _bal(quote, address(hook));
        (, int24 tickNow) = _slot0(key);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IFloorRangeHook.TermActivated(termId, uw1, expectedEscrow, expectedShare, shares, tickNow);
        (uint256 amount, uint24 share) = _underwrite(uw1, termId);

        assertEq(amount, expectedEscrow);
        assertEq(share, expectedShare);
        assertEq(uwBefore - _bal(quote, uw1), expectedEscrow, "underwriter paid the whole target");
        assertEq(_bal(quote, address(hook)) - hookBefore, expectedEscrow, "hook holds the escrow");
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.underwriter, uw1);
        assertEq(t.sharePips, expectedShare);
        assertEq(t.escrowTotal, expectedEscrow);
        assertEq(t.activatedAt, block.timestamp);
        assertEq(t.extremeTick, tickNow);
        assertEq(hook.escrowTarget(termId), expectedEscrow);
        assertEq(hook.escrowRequired(termId), expectedEscrow);
        assertEq(hook.releasableEscrow(termId), 0);
        assertFalse(hook.floorReached(termId));
        _assertPhase(termId, IFloorRangeHook.Phase.Live);

        // A second candidate in the next block is too late.
        vm.warp(block.timestamp + 1);
        vm.prank(uw2);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.underwrite(termId, block.timestamp);
    }

    function test_underwriteWithMinPrice_staleSpotPreservesAuctionAndFunds() public {
        uint256 id = _open();
        uint128 shares = 1000e18;
        _deposit(lpA, id, shares);
        // Keep both the comparison range and the stressed market price tradeable.
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(-6000, 6000, 10_000e18, 0), "");
        vm.warp(depositEnd + 1980);
        uint256 minimum = hook.getTerm(id).floorPriceX96;
        _moveBase(-2877);
        {
            bytes32 termBefore = keccak256(abi.encode(hook.getTerm(id)));
            uint256 walletBefore = _bal(quote, uw1);
            uint256 hookBefore = _bal(quote, address(hook));
            vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
            vm.prank(uw1);
            hook.underwriteWithMinPrice(id, block.timestamp, minimum);
            assertEq(_bal(quote, uw1), walletBefore, "underwriter retains quote");
            assertEq(_bal(quote, address(hook)), hookBefore, "no escrow received");
            assertEq(keccak256(abi.encode(hook.getTerm(id))), termBefore, "term and accrued fee ledger unchanged");
            _assertPhase(id, IFloorRangeHook.Phase.Auction);
        }

        uint256 snapshot = vm.snapshotState();
        {
            _underwrite(uw1, id);
            vm.prank(lpA);
            (uint256 purchased, uint256 quotePaid) = hook.exercise(id, shares, 0);
            uint256 spot = _floorPriceX96(_poolTick(-2877), _poolTick(-2877));
            uint256 transfer = quotePaid - FullMath.mulDiv(purchased, spot, Q96);
            assertGt(transfer, 14e18, "immediate principal transfer on unguarded fill");
            emit log_named_uint("unguarded fill: immediate excess quote paid over spot, raw units", transfer);
        }

        assertTrue(vm.revertToState(snapshot));
        _moveBase(-600);
        vm.prank(uw1);
        (uint256 paid, uint24 sharePips) = hook.underwriteWithMinPrice(id, block.timestamp, minimum);
        assertEq(paid, hook.escrowTarget(id));
        assertEq(sharePips, 265_000);
        assertEq(hook.getTerm(id).feesPaid0, 0, "pre-activation fees stay with LP");
        assertEq(hook.getTerm(id).feesPaid1, 0, "pre-activation fees stay with LP");
        _assertPhase(id, IFloorRangeHook.Phase.Live);
    }

    function test_underwriteWithMinPrice_acceptsExactSpotRejectsOneUnitMore() public {
        uint256 id = _open();
        _deposit(lpA, id, 1000e18);
        vm.warp(depositEnd + 1980);
        _moveBase(321);
        uint256 spot = _floorPriceX96(_poolTick(321), _poolTick(321));
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        vm.prank(uw1);
        hook.underwriteWithMinPrice(id, block.timestamp, spot + 1);
        vm.prank(uw1);
        hook.underwriteWithMinPrice(id, block.timestamp, spot);
        _assertPhase(id, IFloorRangeHook.Phase.Live);
    }

    /// @dev Several candidate underwriters: the specification allows no partial fill (non-goal 14), so a
    ///      candidate that cannot fund the whole target fails without effect, the first full fill wins at
    ///      the share offered at that moment, and that one share is the term's only share.
    function test_underwrite_severalCandidates_oneFullFillOneShare() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        uint256 target = _expectedEscrow(TL, TU, 1000e18);
        address poor = makeAddr("poor");
        _fund(quote, poor, target - 1, address(hook));

        vm.warp(depositEnd + 600);
        vm.prank(poor);
        vm.expectRevert(bytes("TRANSFER_FROM_FAILED"));
        hook.underwrite(termId, block.timestamp);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
        assertEq(hook.getTerm(termId).escrowTotal, 0);
        assertEq(hook.getTerm(termId).underwriter, address(0));
        assertEq(_bal(quote, poor), target - 1);

        // Later, at a higher offer, the second candidate fills everything.
        vm.warp(depositEnd + 2400);
        uint24 offered = hook.offeredSharePips(termId);
        assertEq(offered, 300_000);
        (uint256 amount, uint24 share) = _underwrite(uw2, termId);
        assertEq(amount, target);
        assertEq(share, offered);

        // Nobody else can add escrow or move the share.
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.underwrite(termId, block.timestamp);
        vm.prank(poor);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.underwrite(termId, block.timestamp);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertEq(r.underwriter, uw2);
        assertEq(r.sharePips, 300_000);
        assertEq(r.escrowTotal, target);
        assertEq(_bal(quote, address(hook)), target);
    }

    /// @dev The position is minted by the deposits, once per deposit and at exactly the deposited
    ///      liquidity; activation touches it exactly once with a zero delta (fee collection only) and
    ///      leaves its liquidity unchanged.
    function test_activation_touchesThePositionOnce_liquidityUnchanged() public {
        uint256 termId = _open();
        vm.recordLogs();
        _deposit(lpA, termId, 1000e18);
        _assertOneModify(vm.getRecordedLogs(), termId, int256(1000e18));
        vm.recordLogs();
        _deposit(lpB, termId, 77e18);
        _assertOneModify(vm.getRecordedLogs(), termId, int256(77e18));
        assertEq(_positionLiquidity(termId, TL, TU), 1077e18);

        _churn(1);
        vm.warp(depositEnd);
        vm.recordLogs();
        _underwrite(uw1, termId);
        _assertOneModify(vm.getRecordedLogs(), termId, 0);
        assertEq(_positionLiquidity(termId, TL, TU), 1077e18);
        assertEq(hook.getTerm(termId).totalShares, 1077e18);
        assertEq(hook.lpAccount(termId, lpA).shares + hook.lpAccount(termId, lpB).shares, 1077e18);
    }

    /// @dev The specification puts no price condition on `underwrite` (D5 (e)): when the pool price moved
    ///      between the deposits and the fill, activation still succeeds, the escrow is unchanged (it
    ///      depends on liquidity only) and the record shows where the price was.
    function test_activation_afterPriceMovedBelowRange() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        _deposit(lpB, termId, 500e18);
        uint256 targetAtDeposit = hook.escrowTarget(termId);
        assertEq(targetAtDeposit, _expectedEscrow(TL, TU, 1500e18));

        vm.warp(depositEnd);
        _moveBase(-1200); // base price far below the floor
        (, int24 tick) = _slot0(key);
        assertTrue(_baseIsCurrency0() ? tick < TL : tick >= TU, "position holds only base");

        (uint256 amount,) = _underwrite(uw1, termId);
        assertEq(amount, targetAtDeposit);
        assertEq(hook.getTerm(termId).extremeTick, tick);
        assertTrue(hook.floorReached(termId));
        assertTrue(hook.termRecord(termId).floorReached);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
    }

    /// @notice Activation with the price above the range: same escrow, the record shows the tick (D5 (e)).
    function test_activation_afterPriceMovedAboveRange() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        uint256 targetAtDeposit = hook.escrowTarget(termId);
        vm.warp(depositEnd + 100);
        _moveBase(1200); // base price above the range: the position holds only quote
        (, int24 tick) = _slot0(key);
        (uint256 amount,) = _underwrite(uw1, termId);
        assertEq(amount, targetAtDeposit);
        assertEq(hook.getTerm(termId).extremeTick, tick);
        assertFalse(hook.floorReached(termId));
    }

    /// @notice Every revert of `underwrite` (I8, I10).
    function test_underwrite_reverts() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.startPrank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        hook.underwrite(termId + 1, block.timestamp);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.underwrite(termId, block.timestamp);
        vm.warp(depositEnd + 10);
        vm.expectRevert(IFloorRangeHook.DeadlinePassed.selector);
        hook.underwrite(termId, block.timestamp - 1);
        vm.warp(auctionEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.underwrite(termId, block.timestamp);
        vm.stopPrank();
        assertEq(hook.getTerm(termId).escrowTotal, 0);
    }

    /// @notice Nothing is releasable before any share leaves; outside Live the call reverts (I10).
    function test_releaseEscrow_nothingBeforeAnyExit() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Auction));
        hook.releaseEscrow(termId);
        _underwrite(uw1, termId);
        assertEq(hook.releasableEscrow(termId), 0);
        vm.prank(stranger);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.releaseEscrow(termId);
        vm.warp(expiry);
        assertEq(hook.releasableEscrow(termId), 0);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        hook.releaseEscrow(termId);
    }

    // ------------------------------------------------------------------------------------------------
    // Void and lock
    // ------------------------------------------------------------------------------------------------

    /// @dev Nobody fills: every LP gets back the principal of its liquidity at the price of its withdrawal
    ///      plus every fee its shares earned, to the wei, and the hook keeps only rounding dust.
    function test_void_whenNobodyUnderwrites_refundsEveryoneExactly() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _churn(2);
        _moveBase(150);
        _depositChecked(lpB, termId, 321e18 + 9);
        _depositChecked(lpC, termId, 1);
        _churn(2);
        vm.warp(depositEnd);
        _churn(1); // trading in the auction, which nobody fills
        vm.warp(auctionEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        assertEq(hook.getTerm(termId).escrowTotal, 0);
        assertEq(hook.getTerm(termId).underwriter, address(0));

        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        vm.prank(uw1);
        hook.underwrite(termId, block.timestamp);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.releaseEscrow(termId);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        vm.prank(lpA);
        hook.deposit(termId, 1, type(uint256).max, type(uint256).max);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        vm.prank(lpA);
        hook.exercise(termId, 1, 0);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        vm.prank(uw1);
        hook.claim(termId);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.settleTerm(termId);

        // LPs leave at different prices, including one where the position holds only base.
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0);
        assertGt(f1, 0);
        _withdrawChecked(lpB, termId);
        _moveBase(-1000);
        _withdrawChecked(lpA, termId);
        _withdrawChecked(lpC, termId);
        assertEq(_positionLiquidity(termId, TL, TU), 0);
        assertEq(hook.getTerm(termId).totalShares, 0);

        // Only the dust of the fee split stays in the hook; no escrow was ever taken.
        Ghost storage g = ghost[termId];
        assertEq(_bal(currency0, address(hook)), g.collected0 - g.paid0);
        assertEq(_bal(currency1, address(hook)), g.collected1 - g.paid1);
        assertLe(g.collected0 - g.paid0, 3 * g.collections);
        assertLe(g.collected1 - g.paid1, 3 * g.collections);
        assertEq(_bal(quote, uw1), FUNDS);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        // A new term can open (the empty pool's price is moved back first, for free).
        _moveTo(key, SQRT_PRICE_1_1);
        assertEq(_open(), termId + 1);
    }

    /// @notice A term without deposits is Void at depositEnd and the next term can open (I12).
    function test_void_whenNobodyDeposits() public {
        uint256 termId = _open();
        vm.warp(depositEnd - 1);
        _assertPhase(termId, IFloorRangeHook.Phase.Deposit);
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.underwrite(termId, block.timestamp);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);
        assertEq(_open(), termId + 1);
    }

    /// @notice `deposit` and `withdraw` revert in Auction, Live and Expired (I10).
    function test_lock_noJoinNoLeave() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        _assertLocked(termId, IFloorRangeHook.Phase.Auction);
        _underwrite(uw1, termId);
        _assertLocked(termId, IFloorRangeHook.Phase.Live);
        vm.warp(expiry);
        _assertLocked(termId, IFloorRangeHook.Phase.Expired);
    }

    // ------------------------------------------------------------------------------------------------
    // The afterSwap record
    // ------------------------------------------------------------------------------------------------

    /// @notice The afterSwap record follows the lowest base price during the live window only (I14).
    function test_afterSwap_recordsLowestBasePrice() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        // Before activation swaps do not write the record.
        _moveBase(-600);
        _moveBase(500);
        assertEq(hook.getTerm(termId).extremeTick, 0);
        _moveTo(key, SQRT_PRICE_1_1);

        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        (, int24 t0) = _slot0(key);
        assertEq(hook.getTerm(termId).extremeTick, t0);

        // Live: follows the lowest base price only.
        _moveBase(-300);
        (, int24 t1) = _slot0(key);
        assertEq(hook.getTerm(termId).extremeTick, t1);
        _moveBase(400);
        assertEq(hook.getTerm(termId).extremeTick, t1);
        assertFalse(hook.floorReached(termId));

        // Just inside the range: not reached.
        _moveBase(-780);
        (, int24 t2) = _slot0(key);
        assertEq(hook.getTerm(termId).extremeTick, t2);
        assertFalse(hook.floorReached(termId));

        // A swap that stops exactly on the floor boundary price leaves the position holding only base.
        _moveBase(-840);
        (uint160 s3, int24 t3) = _slot0(key);
        assertEq(s3, _sqrt(_baseIsCurrency0() ? TL : TU));
        assertEq(hook.getTerm(termId).extremeTick, t3);
        assertEq(t3, _baseIsCurrency0() ? TL - 1 : TU);
        assertTrue(hook.floorReached(termId));

        // Back up: the record keeps the extreme.
        _moveTo(key, SQRT_PRICE_1_1);
        assertEq(hook.getTerm(termId).extremeTick, t3);
        assertTrue(hook.floorReached(termId));

        // After expiry swaps do not write the record.
        vm.warp(expiry);
        _moveBase(-2000);
        assertEq(hook.getTerm(termId).extremeTick, t3);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _checkEscrowForRange(int24 tl, int24 tu) internal {
        uint128[5] memory amounts = [uint128(1), 1_000_003, 1_234_567_891_011_121, 1000e18, MAX_LIQ];
        for (uint256 i; i < amounts.length; i++) {
            uint256 snap = vm.snapshotState();
            IFloorRangeHook.TermParams memory p = _defaultParams();
            (p.tickLower, p.tickUpper) = (tl, tu);
            uint256 termId = _openWith(p);
            // Some LPs deposit the amount in two parts.
            uint128 first = amounts[i] / 3;
            if (first != 0) _deposit(lpA, termId, first);
            _deposit(lpB, termId, amounts[i] - first);

            uint256 expected = _expectedEscrow(tl, tu, amounts[i]);
            // Floor price and max base, independently: K = price at the floor boundary.
            uint256 k = _floorPriceX96(tl, tu);
            assertEq(hook.getTerm(termId).floorPriceX96, k);
            assertEq(expected, FullMath.mulDivRoundingUp(_maxBase(tl, tu, amounts[i], true), k, Q96));
            assertGt(expected, 0);
            assertEq(hook.escrowTarget(termId), expected, "view in Deposit");
            vm.warp(depositEnd);
            assertEq(hook.escrowTarget(termId), expected, "view in Auction");
            uint256 before = _bal(quote, uw1);
            (uint256 amount,) = _underwrite(uw1, termId);
            assertEq(amount, expected, "amount pulled");
            assertEq(before - _bal(quote, uw1), expected, "balance change");
            assertEq(hook.escrowTarget(termId), expected, "view when Live");
            // The escrow covers the floor payout of the whole liquidity.
            assertGe(expected, hook.floorPayout(termId, amounts[i]));
            vm.revertToState(snap);
        }
    }

    /// @dev Exactly one `ModifyLiquidity` of the hook's term position in `logs`, with `delta`.
    function _assertOneModify(Vm.Log[] memory logs, uint256 termId, int256 delta) internal view {
        uint256 found;
        for (uint256 i; i < logs.length; i++) {
            if (logs[i].emitter != address(manager) || logs[i].topics[0] != IPoolManager.ModifyLiquidity.selector) {
                continue;
            }
            assertEq(logs[i].topics[1], PoolId.unwrap(poolId));
            assertEq(address(uint160(uint256(logs[i].topics[2]))), address(hook));
            (int24 tl, int24 tu, int256 d, bytes32 salt) = abi.decode(logs[i].data, (int24, int24, int256, bytes32));
            assertEq(tl, TL);
            assertEq(tu, TU);
            assertEq(d, delta);
            assertEq(salt, bytes32(termId));
            found++;
        }
        assertEq(found, 1, "one ModifyLiquidity");
    }

    function _assertLocked(uint256 termId, IFloorRangeHook.Phase ph) internal {
        _assertPhase(termId, ph);
        bytes memory err = abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, ph);
        vm.startPrank(lpA);
        vm.expectRevert(err);
        hook.deposit(termId, 1, type(uint256).max, type(uint256).max);
        vm.expectRevert(err);
        hook.withdraw(termId);
        vm.stopPrank();
        vm.prank(lpB);
        vm.expectRevert(err);
        hook.deposit(termId, 1e18, type(uint256).max, type(uint256).max);
        assertEq(hook.lpAccount(termId, lpA).shares, 1000e18);
    }
}

contract EscrowTest_Base0 is EscrowTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract EscrowTest_Base1 is EscrowTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
