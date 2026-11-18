// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Vm} from "forge-std/Vm.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @notice Exercise: delivery against payment, at every price, in pieces, at the edges of the live window,
///         against the whole escrow, and the early exit that a price above the range allows (Q1).
abstract contract ExerciseTest is FloorRangeFixture {
    // ------------------------------------------------------------------------------------------------
    // Exact amounts
    // ------------------------------------------------------------------------------------------------

    /// @dev Below the range the position holds only base: each piece pays exactly floorPayout(l) and no
    ///      principal in quote, and delivers exactly maxBase(l, down) base.
    function test_exercise_belowFloor_exact() public {
        uint256 termId = _liveTermChecked(1000e18, 500e18);
        _churn(2); // fees in both currencies, so the split in the exercise is not vacuous
        _moveBase(-1200);
        (, int24 tick) = _slot0(key);
        assertTrue(_baseIsCurrency0() ? tick < TL : tick >= TU, "position holds only base");
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0);
        assertGt(f1, 0);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);

        uint128[2] memory pieces = [uint128(400e18 + 3), 600e18 - 3];
        for (uint256 i; i < 2; i++) {
            (uint256 b, uint256 q) = _exerciseChecked(lpA, termId, pieces[i]);
            assertEq(b, _maxBase(TL, TU, pieces[i], false), "baseDelivered == maxBase(l, down)");
            assertEq(q, _expectedFloorPayout(termId, pieces[i]), "quoteOut == floorPayout(l)");
            assertEq(q, hook.floorPayout(termId, pieces[i]));
            _assertFunded(termId);
            _assertSolvent(_actors());
            _assertSharesAreLiquidity(termId, _actors());
        }
        assertEq(hook.lpAccount(termId, lpA).shares, 0);
        assertEq(_positionLiquidity(termId, TL, TU), 500e18);
        assertEq(hook.getTerm(termId).sharesExercised, 1000e18);
        // The hook holds the base bought for the underwriter.
        assertGe(_bal(base, address(hook)), hook.getTerm(termId).baseBought);
    }

    /// @dev Inside the range, below the deposit price: amounts equal section 6.3 and 6.4 exactly, and the
    ///      LP receives more than the floor bound (unsold base is replaced by quote worth more than K).
    function test_exercise_insideRange_exact() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        _churn(1);
        _moveBase(-400);
        (, int24 tick) = _slot0(key);
        assertTrue(tick > TL && tick < TU, "inside the range");
        (uint256 b, uint256 q) = _exerciseChecked(lpA, termId, 300e18);
        assertGt(b, 0);
        assertLt(b, _maxBase(TL, TU, 300e18, false), "less base than the full range holds");
        assertGt(q, _expectedFloorPayout(termId, 300e18), "more than the floor payout");
        _assertFunded(termId);
        _assertSolvent(_actors());
    }

    /// @dev Exact amounts at ten prices from above the range to the lowest price the pool allows; the
    ///      quote received never falls below the floor bound (I5) and rises with the base price.
    function test_exercise_atSeveralPrices_exact() public {
        uint256 termId = _liveTermChecked(1000e18, 1000e18);
        int24[9] memory baseTicks = [int24(1500), 840, 839, 300, 0, -300, -839, -840, -1500];
        uint128 l = 123e18 + 456;
        uint256 bound = _expectedFloorPayout(termId, l) - (hook.getTerm(termId).floorPriceX96 >> 96) - 2;
        uint256 previous = type(uint256).max - 2;
        for (uint256 i; i <= baseTicks.length; i++) {
            uint256 snap = vm.snapshotState();
            if (i < baseTicks.length) _moveBase(baseTicks[i]);
            else _moveTo(key, _extremeBaseSqrt(true));
            uint256 q = _exerciseAtCurrentPrice(termId, l, bound);
            // Falling base price: quoteOut never rises (up to the rounding of one base unit and two quote units).
            assertLe(q, previous + 2, "quoteOut rises with the base price");
            previous = q;
            vm.revertToState(snap);
        }
    }

    function _exerciseAtCurrentPrice(uint256 termId, uint128 l, uint256 bound) internal returns (uint256 q) {
        (uint256 pb, uint256 pq, uint256 pe) = hook.previewExercise(termId, l);
        uint256 b;
        (b, q) = _exerciseChecked(lpA, termId, l);
        assertEq(pb, b, "preview base");
        assertEq(pq + pe, q, "preview quote");
        assertGe(q, bound, "I5 bound");
        (, int24 tick) = _slot0(key);
        if (_baseIsCurrency0() ? tick < TL : tick >= TU) {
            assertEq(q, _expectedFloorPayout(termId, l), "only base: exactly the floor payout");
        }
        if (_baseIsCurrency0() ? tick >= TU : tick < TL) assertEq(b, 0, "only quote: no base delivered");
        _assertFunded(termId);
        _assertSolvent(_actors());
    }

    /// @dev The base price is pushed above the range: the exercise is a plain exit. No base, no escrow.
    function test_exercise_aboveRange_succeedsWithoutDelivery() public {
        uint256 termId = _liveTermChecked(1000e18, 200e18);
        _churn(1);
        _moveBase(1200);
        uint128 l = 700e18;
        uint256 floorPay = _expectedFloorPayout(termId, l);
        (uint256 a0, uint256 a1) = _expectedRemove(TL, TU, l);
        (uint256 eb, uint256 eq) = _baseQuote(a0, a1);
        assertEq(eb, 0);
        // The full-range quote amount of 6.3.
        uint256 fullQuote = _fullQuote(l);
        assertEq(eq, fullQuote);
        assertGt(fullQuote, floorPay, "quote held is worth more than the floor payout");

        vm.prank(lpA);
        (uint256 b, uint256 q) = hook.exercise(termId, l, floorPay);
        assertEq(b, 0, "no base delivered");
        assertEq(q, fullQuote, "quoteOut == the full-range quote amount");
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.escrowPaid, 0, "escrow untouched");
        assertEq(t.baseBought, 0);
        assertEq(t.sharesExercised, l);
        assertEq(hook.lpAccount(termId, lpA).shares, 300e18);
    }

    /// @notice Every revert of `exercise` in its specified order, including a non-LP and the edges of the window (I10).
    function test_exercise_reverts() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.startPrank(lpA);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        hook.exercise(termId + 1, 1, 0);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.exercise(termId, 1, 0);
        vm.warp(depositEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Auction));
        hook.exercise(termId, 1, 0);
        vm.stopPrank();
        _underwrite(uw1, termId);
        _moveBase(-1200);

        vm.startPrank(lpA);
        vm.expectRevert(IFloorRangeHook.ZeroAmount.selector);
        hook.exercise(termId, 0, 0);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        hook.exercise(termId, 1000e18 + 1, 0);
        uint256 exact = _expectedFloorPayout(termId, 10e18);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.exercise(termId, 10e18, exact + 1);
        vm.stopPrank();
        // A non-LP holds no shares.
        vm.prank(stranger);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        hook.exercise(termId, 1, 0);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        hook.exercise(termId, 1, 0);
        // Exactly the bound succeeds.
        vm.prank(lpA);
        (, uint256 q) = hook.exercise(termId, 10e18, exact);
        assertEq(q, exact);

        vm.warp(expiry);
        vm.prank(lpA);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        hook.exercise(termId, 1, 0);
        hook.settleTerm(termId);
        vm.prank(lpA);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Settled));
        hook.exercise(termId, 1, 0);
    }

    /// @dev The right ends at expiry: an exercise in the last second of the term pays the floor, one
    ///      second later the same call reverts and the LP is left with its principal at the settlement price.
    function test_exercise_lastSecondAndOneSecondLate() public {
        uint256 termId = _liveTermChecked(1000e18, 1000e18);
        _moveBase(-1500);
        vm.warp(expiry - 1);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        (, uint256 q) = _exerciseChecked(lpA, termId, 1000e18);
        assertEq(q, _expectedFloorPayout(termId, 1000e18));

        vm.warp(expiry);
        _assertPhase(termId, IFloorRangeHook.Phase.Expired);
        vm.prank(lpB);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        hook.exercise(termId, 1000e18, 0);
        // lpB is settled in kind: all base, no quote, and the underwriter keeps the rest of the escrow.
        _settleChecked(termId);
        (uint256 g0, uint256 g1) = _withdrawSettledChecked(lpB, termId);
        (uint256 gb, uint256 gq) = _baseQuote(g0, g1);
        assertGe(gb, _maxBase(TL, TU, 1000e18, false));
        assertEq(gq, 0, "no quote: the position held only base and the only swap paid fees in base");
        (uint256 ret,,,) = _claimChecked(uw1, termId);
        assertEq(ret, ghost[termId].escrowTotal - q);
    }

    /// @dev Exercise in many pieces of odd sizes below the floor: the payments sum to at most the floor
    ///      payout of the total, every piece is exact, and the escrow left always covers the shares left.
    function test_exercise_inSeveralPieces_neverOverpays() public {
        uint256 termId = _liveTermChecked(1000e18 + 7, 333e18 + 1);
        _moveBase(-2000);
        // Seven pieces that add up to lpA's 1,000e18 + 7 shares.
        uint128[7] memory pieces = [uint128(1), 2, 3, 1e9 + 7, 1e18 - 1, 333e18, 666e18 - 1e9 - 5];
        uint128 total;
        uint256 paid;
        for (uint256 i; i < pieces.length; i++) {
            (, uint256 q) = _exerciseChecked(lpA, termId, pieces[i]);
            total += pieces[i];
            paid += q;
            assertLe(paid, _expectedFloorPayout(termId, total), "pieces never pay more than one exercise");
            _assertFunded(termId);
        }
        assertEq(total, 1000e18 + 7, "the pieces are all of lpA's shares");
        assertEq(hook.lpAccount(termId, lpA).shares, 0);
        // Then lpB exercises everything at once.
        _exerciseChecked(lpB, termId, 333e18 + 1);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertLe(t.escrowPaid, t.escrowTotal, "never more than the escrow");
        // What is left is the rounding of the target (up) and of each payment (down): at most two units
        // per payment plus two.
        assertLe(t.escrowTotal - t.escrowPaid, 2 * (pieces.length + 1) + 2);
    }

    /// @dev Every LP, including one with a single unit, exercises everything at the lowest price the pool
    ///      allows. The escrow pays every exercise in full and is never overdrawn; the term can then be
    ///      settled at once and the underwriter receives exactly what is left plus the base it bought.
    function test_escrow_everyLpExercisesEverythingAtTheLowestPrice() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 777_777e18 + 13);
        _depositChecked(lpB, termId, 1);
        _depositChecked(lpC, termId, 222_222e18);
        vm.warp(depositEnd + 1);
        _underwriteChecked(uw2, termId);
        _churn(1);
        _moveTo(key, _extremeBaseSqrt(true));

        address[3] memory lps = [lpA, lpB, lpC];
        uint256 paid;
        for (uint256 i; i < 3; i++) {
            (, uint256 q) = _exerciseChecked(lps[i], termId, ghostShares[termId][lps[i]]);
            paid += q;
            _assertFunded(termId);
            _assertSolvent(_actors());
        }
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.totalShares, 0);
        assertEq(t.escrowPaid, paid);
        assertLe(paid, t.escrowTotal, "escrow never overdrawn");
        assertLe(t.escrowTotal - paid, 2 * 3 + 2, "only rounding is left");
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        _settleChecked(termId);
        _claimChecked(uw2, termId);
        _assertSolvent(_actors());
        // Everything is paid out except rounding dust.
        Ghost storage g = ghost[termId];
        uint256 opCount = g.collections + g.ops;
        assertLe(_bal(currency0, address(hook)), 2 * opCount, "dust0");
        assertLe(_bal(currency1, address(hook)), 2 * opCount, "dust1");
    }

    // ------------------------------------------------------------------------------------------------
    // Price pushed down before an exercise; the manufactured early exit
    // ------------------------------------------------------------------------------------------------

    /// @notice A push below the range before an exercise is stopped by `minQuoteOut`; the floor is still paid (I5).
    function test_exercise_pushDownIsStoppedByMinQuoteOut() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        _moveBase(-300);
        uint128 l = 500e18;
        (, uint256 pq, uint256 pe) = hook.previewExercise(termId, l);
        uint256 minOut = pq + pe;
        assertGt(minOut, _expectedFloorPayout(termId, l));
        // Someone (here the test contract) pushes the price below the range in front of the exercise.
        swapRouter.swap(
            key,
            SwapParams({
                zeroForOne: _baseIsCurrency0(),
                amountSpecified: -int256(FUNDS),
                sqrtPriceLimitX96: _sqrt(_poolTick(-1200))
            }),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ZERO_BYTES
        );
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.exercise(termId, l, minOut);
        // With the floor as its bound the LP is still paid exactly the floor.
        uint256 floorPay = _expectedFloorPayout(termId, l);
        vm.prank(lpA);
        (, uint256 q) = hook.exercise(termId, l, floorPay);
        assertEq(q, floorPay);
    }

    /// @dev Q1: LP A (99.9% of the shares, a contract) pushes the base price above the range, exercises all
    ///      its shares (no base delivered) and swaps back, in one call. The escrow it no longer needs is
    ///      released to the underwriter by a stranger; LP B is still covered in full afterwards.
    function test_earlyExit_manufactured_andEscrowRelease() public {
        ExitingLp exiter = new ExitingLp(hook, swapRouter);
        _fund(currency0, address(exiter), FUNDS, address(this));
        _fund(currency1, address(exiter), FUNDS, address(this));
        exiter.approveAll(currency0, currency1, address(hook), address(swapRouter));

        uint256 termId = _open();
        uint128 la = 999e18;
        uint128 lb = 1e18;
        exiter.deposit(termId, la);
        _deposit(lpB, termId, lb);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        uint256 escrowTotal = _expectedEscrow(TL, TU, la + lb);

        _manufacturedExit(exiter, termId, la);

        // The escrow no remaining share can use is released, by a stranger, to the underwriter.
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.totalShares, lb);
        uint256 required = _expectedEscrow(TL, TU, lb);
        assertEq(hook.releasableEscrow(termId), escrowTotal - required);
        uint256 uwBefore = _bal(quote, uw1);
        vm.prank(stranger);
        uint256 released = hook.releaseEscrow(termId);
        assertEq(released, escrowTotal - required);
        assertEq(_bal(quote, uw1) - uwBefore, released);
        vm.prank(stranger);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.releaseEscrow(termId);

        // The price then falls below the range: B exercises everything and is paid the floor in full.
        _moveBase(-1500);
        vm.prank(lpB);
        (, uint256 qb) = hook.exercise(termId, lb, 0);
        assertEq(qb, _expectedFloorPayout(termId, lb));
        t = hook.getTerm(termId);
        assertLe(t.escrowPaid + t.escrowReleased, t.escrowTotal);
        // Live with no shares left: settles at once without calling the PoolManager.
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        vm.recordLogs();
        hook.settleTerm(termId);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        for (uint256 i; i < logs.length; i++) {
            assertTrue(logs[i].emitter != address(manager), "PoolManager not called");
        }
        _assertPhase(termId, IFloorRangeHook.Phase.Settled);
        vm.prank(uw1);
        (uint256 ret, uint256 baseGot,,) = hook.claim(termId);
        assertEq(ret, escrowTotal - released - qb);
        assertEq(baseGot, _maxBase(TL, TU, lb, false));
    }

    /// @dev A's exit in one call, checked: the exercise pays exactly the full-range quote amount and A ends
    ///      with about its market-price share of both tokens, minus round-trip fees.
    function _manufacturedExit(ExitingLp exiter, uint256 termId, uint128 la) internal {
        uint256 before = _bal(currency0, address(exiter)) + _bal(currency1, address(exiter));
        (uint256 r0, uint256 r1) = _expectedRemove(TL, TU, la); // what a withdrawal at price 1 would pay
        uint256 quoteHeld = _fullQuote(la);
        (uint256 b, uint256 q) =
            exiter.exitAboveRange(key, termId, la, _sqrt(_poolTick(1200)), SQRT_PRICE_1_1, _baseIsCurrency0());
        assertEq(b, 0, "no base delivered");
        assertEq(q, quoteHeld, "the exercise paid exactly the 6.3 removal amount");
        (uint160 s,) = _slot0(key);
        assertEq(s, SQRT_PRICE_1_1, "price back at 1");
        // At price 1 both tokens are worth one quote each: the loss against a withdrawal at price 1 is
        // positive and below 1% of the position's value (the fee is 0.3% per swap).
        uint256 recovered = _bal(currency0, address(exiter)) + _bal(currency1, address(exiter)) - before;
        assertLt(recovered, r0 + r1, "the exit costs A something");
        assertGt(recovered, (r0 + r1) * 99 / 100, "about A's market-price share");
        assertEq(hook.lpAccount(termId, address(exiter)).shares, 0);
    }

    // ------------------------------------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------------------------------------

    /// @notice Every view against the test's own computation, before and after exercises and a release (I2, I5).
    function test_views_agreeWithIndependentMath() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 250e18);
        assertEq(hook.escrowTarget(termId), _expectedEscrow(TL, TU, 1250e18));
        assertEq(hook.escrowRequired(termId), _expectedEscrow(TL, TU, 1250e18));
        assertEq(hook.releasableEscrow(termId), 0);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
        _churn(2);
        _moveBase(-500);
        _checkViews(termId);

        _exerciseChecked(lpA, termId, 400e18);
        _checkViews(termId);
        assertEq(hook.escrowTarget(termId), ghost[termId].escrowTotal, "target fixed after activation");
        assertEq(hook.escrowRequired(termId), _expectedEscrow(TL, TU, 850e18));
        // Above the range an exercise frees escrow; the views follow.
        _moveBase(1000);
        _exerciseChecked(lpB, termId, 250e18);
        _checkViews(termId);
        Ghost storage g = ghost[termId];
        uint256 expectRel = g.escrowTotal - g.escrowPaid - _expectedEscrow(TL, TU, 600e18);
        assertEq(hook.releasableEscrow(termId), expectRel);
        assertGt(expectRel, 0);
        _releaseChecked(termId);
        assertEq(hook.releasableEscrow(termId), 0);
        _checkViews(termId);
    }

    function _checkViews(uint256 termId) internal view {
        uint128[3] memory ls = [uint128(1), 77e18 + 1, ghost[termId].totalShares];
        for (uint256 i; i < 3; i++) {
            assertEq(hook.floorPayout(termId, ls[i]), _expectedFloorPayout(termId, ls[i]), "floorPayout");
            (uint256 a0, uint256 a1) = _expectedRemove(TL, TU, ls[i]);
            (uint256 eb, uint256 eq) = _baseQuote(a0, a1);
            (uint256 pb, uint256 pq, uint256 pe) = hook.previewExercise(termId, ls[i]);
            assertEq(pb, eb, "preview base");
            assertEq(pq, eq, "preview quote");
            assertEq(pe, FullMath.mulDiv(eb, _floorPriceX96(TL, TU), Q96), "preview escrow");
        }
        address[2] memory lps = [lpA, lpB];
        for (uint256 i; i < 2; i++) {
            (uint256 e0, uint256 e1) = _ghostPending(termId, lps[i]);
            (uint256 o0, uint256 o1) = hook.pendingLpFees(termId, lps[i]);
            assertEq(o0, e0, "pending0");
            assertEq(o1, e1, "pending1");
        }
        assertEq(hook.escrowRequired(termId), _expectedEscrow(TL, TU, ghost[termId].totalShares));
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev The full-range quote amount of removing `l` when the position holds only quote (section 6.3).
    function _fullQuote(uint128 l) internal pure returns (uint256) {
        return _baseIsCurrency0()
            ? SqrtPriceMath.getAmount1Delta(_sqrt(TL), _sqrt(TU), l, false)
            : SqrtPriceMath.getAmount0Delta(_sqrt(TL), _sqrt(TU), l, false);
    }
}

/// @notice An LP implemented as a contract that leaves a live term early in one transaction (Q1): it
///         pushes the base price above the range, exercises (no base is delivered) and swaps back.
contract ExitingLp {
    FloorRangeHook internal immutable hook;
    PoolSwapTest internal immutable router;

    /// @notice Binds the helper to a hook and a swap router.
    constructor(FloorRangeHook hook_, PoolSwapTest router_) {
        hook = hook_;
        router = router_;
    }

    /// @notice Approves the hook and the router for both currencies.
    function approveAll(Currency c0, Currency c1, address hook_, address router_) external {
        _approve(c0, hook_);
        _approve(c1, hook_);
        _approve(c0, router_);
        _approve(c1, router_);
    }

    /// @notice Deposits `liquidity` into the term.
    function deposit(uint256 termId, uint128 liquidity) external {
        hook.deposit(termId, liquidity, type(uint256).max, type(uint256).max);
    }

    /// @notice Pushes the base price to `above`, exercises `liquidity` and swaps back to `back`.
    function exitAboveRange(
        PoolKey memory k,
        uint256 termId,
        uint128 liquidity,
        uint160 above,
        uint160 back,
        bool baseIsCurrency0
    ) external returns (uint256 baseDelivered, uint256 quoteOut) {
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        // Base price up: buy base. base0 -> oneForZero; base1 -> zeroForOne.
        router.swap(k, SwapParams({zeroForOne: !baseIsCurrency0, amountSpecified: -1e30, sqrtPriceLimitX96: above}), ts, "");
        (baseDelivered, quoteOut) = hook.exercise(termId, liquidity, 0);
        router.swap(k, SwapParams({zeroForOne: baseIsCurrency0, amountSpecified: -1e30, sqrtPriceLimitX96: back}), ts, "");
    }

    function _approve(Currency c, address spender) internal {
        (bool ok,) =
            Currency.unwrap(c).call(abi.encodeWithSignature("approve(address,uint256)", spender, type(uint256).max));
        require(ok, "approve");
    }
}

contract ExerciseTest_Base0 is ExerciseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract ExerciseTest_Base1 is ExerciseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
