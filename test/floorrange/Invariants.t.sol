// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Vm} from "forge-std/Vm.sol";
import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {CustomRevert} from "v4-core/src/libraries/CustomRevert.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams, ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @notice One test per numbered invariant of section 9 (I1 to I17), and the fuzz tests of section 10.3.
///         Each test is named after the invariant it checks. Every test contract runs for both token orders.
abstract contract InvariantsTest is FloorRangeFixture {
    // ------------------------------------------------------------------------------------------------
    // I1 to I17
    // ------------------------------------------------------------------------------------------------

    /// @dev I1: until settlement totalShares == the position's liquidity == the sum of LP shares, through
    ///      deposits, a withdrawal, activation and exercises; after settlement the position is empty.
    function test_I1_sharesAreLiquidity() public {
        address[] memory a = _actors();
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _assertSharesAreLiquidity(termId, a);
        _depositChecked(lpB, termId, 300e18 + 1);
        _churn(1);
        _withdrawChecked(lpB, termId);
        _assertSharesAreLiquidity(termId, a);
        _depositChecked(lpC, termId, 50e18);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
        _assertSharesAreLiquidity(termId, a);
        _churn(1);
        _moveBase(-500);
        _exerciseChecked(lpA, termId, 400e18);
        _assertSharesAreLiquidity(termId, a);
        _moveBase(-1500);
        _exerciseChecked(lpC, termId, 50e18);
        _assertSharesAreLiquidity(termId, a);
        vm.warp(expiry);
        _settleChecked(termId);
        _assertSharesAreLiquidity(termId, a);
        assertEq(_positionLiquidity(termId, TL, TU), 0);
        _withdrawSettledChecked(lpA, termId);
        _assertSharesAreLiquidity(termId, a);
    }

    /// @dev I2: at activation escrowTotal == escrowRequired(totalShares) and totalShares <= maxLiquidity
    ///      (filled to the cap exactly); while Live and Expired the remaining escrow covers floorPayout of
    ///      every share left, at every price an exercise happens; right after a release it equals
    ///      escrowRequired(totalShares).
    function test_I2_fullFunding() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.maxLiquidity = 1500e18;
        uint256 termId = _openWith(p);
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 500e18);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.escrowTotal, _expectedEscrow(TL, TU, 1500e18), "escrowTotal == escrowRequired(totalShares)");
        assertEq(t.totalShares, t.maxLiquidity, "filled to the cap");
        _assertFunded(termId);

        int24[4] memory prices = [int24(-200), 1200, -1500, -600];
        for (uint256 i; i < 4; i++) {
            _moveBase(prices[i]);
            _exerciseChecked(lpA, termId, 100e18);
            _assertFunded(termId);
            if (hook.releasableEscrow(termId) != 0) _releaseChecked(termId); // asserts remaining == required
            _assertFunded(termId);
        }
        assertGt(ghost[termId].released, 0, "the exit above the range freed escrow");
        vm.warp(expiry);
        _assertPhase(termId, IFloorRangeHook.Phase.Expired);
        _assertFunded(termId);
    }

    /// @dev I3: over two terms (one settled with unclaimed balances while the next runs, one void) the
    ///      hook's balance of each currency covers every liability computed from storage after every step;
    ///      LP fees paid never exceed the fees credited to LPs; after everyone withdrew and claimed only
    ///      dust remains.
    function test_I3_cashNotMarks() public {
        address[] memory a = _actors();
        uint256 t1 = _liveTermChecked(1000e18, 400e18);
        _assertSolvent(a);
        _churn(2);
        _assertSolvent(a);
        _moveBase(-1200);
        _exerciseChecked(lpA, t1, 500e18);
        _assertSolvent(a);
        _moveTo(key, SQRT_PRICE_1_1);
        _churn(1);
        vm.warp(expiry);
        _settleChecked(t1);
        _assertSolvent(a);

        uint256 t2 = _open(); // term 1 still owes lpA, lpB and uw1
        _depositChecked(lpC, t2, 700e18);
        _churn(1);
        _assertSolvent(a);
        vm.warp(auctionEnd); // nobody fills: void
        _withdrawSettledChecked(lpB, t1);
        _assertSolvent(a);
        _withdrawChecked(lpC, t2);
        _assertSolvent(a);
        _claimChecked(uw1, t1);
        _assertSolvent(a);
        _withdrawSettledChecked(lpA, t1);
        _assertSolvent(a);

        for (uint256 id = t1; id <= t2; id++) {
            Ghost storage g = ghost[id];
            assertLe(g.paid0, g.collected0 - g.uw0, "LP fees paid <= credited (0)");
            assertLe(g.paid1, g.collected1 - g.uw1, "LP fees paid <= credited (1)");
        }
        uint256 bound = 2 * (ghost[t1].collections + ghost[t1].ops + ghost[t2].collections + ghost[t2].ops);
        assertLe(_bal(currency0, address(hook)), bound, "dust0");
        assertLe(_bal(currency1, address(hook)), bound, "dust1");
    }

    /// @dev I4: delivery against payment at three prices (inside, below, above the range): exactly the
    ///      PoolManager's removal amounts plus mulDiv(base, K, 2^96); baseBought, escrowPaid and the LP's
    ///      shares move by exactly those amounts in the same call (asserted by `_exerciseChecked`).
    function test_I4_deliveryAgainstPayment() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        _churn(1);
        int24[3] memory prices = [int24(-420), -1800, 1800];
        uint256 paidBefore;
        uint256 boughtBefore;
        for (uint256 i; i < 3; i++) {
            _moveBase(prices[i]);
            (uint256 b, uint256 q) = _exerciseChecked(lpA, termId, 200e18 + uint128(i));
            IFloorRangeHook.Term memory t = hook.getTerm(termId);
            assertEq(t.baseBought - boughtBefore, b);
            assertEq(t.escrowPaid - paidBefore, FullMath.mulDiv(b, _floorPriceX96(TL, TU), Q96));
            assertGe(q, t.escrowPaid - paidBefore);
            (paidBefore, boughtBefore) = (t.escrowPaid, t.baseBought);
        }
        assertEq(hook.lpAccount(termId, lpA).shares, 1000e18 - 600e18 - 3);
    }

    /// @dev I5: when the position holds only base quoteOut == floorPayout(l); at every price from the
    ///      lowest to above the range quoteOut >= floorPayout(l) - (K >> 96) - 2, and the exercise succeeds
    ///      with that bound as `minQuoteOut`.
    function test_I5_floorBound() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        uint128 l = 77e18 + 1;
        uint256 bound = _floorBound(termId, l);
        for (int24 bt = -2400; bt <= 2400; bt += 240) {
            _checkFloorBoundAt(termId, l, bound, bt, false);
        }
        _checkFloorBoundAt(termId, l, bound, 0, true);
    }

    /// @dev I6: before activation and in a void term toUnderwriter == 0; after activation, with the share at
    ///      the hard cap of 50%, toUnderwriter == mulDiv(f, sharePips, PIPS) <= f * maxSharePips / PIPS <= f / 2
    ///      in every collection.
    function test_I6_feeCap() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.minSharePips, p.maxSharePips) = (500_000, 500_000);
        vm.recordLogs();
        uint256 termId = _openWith(p);
        _deposit(lpA, termId, 1000e18);
        _churn(1);
        _deposit(lpB, termId, 333e18);
        _churn(1);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        for (uint256 i; i < 3; i++) {
            _churn(1);
            _moveBase(-300 - int24(int256(i)) * 100);
            vm.prank(lpA);
            hook.exercise(termId, 100e18, 0);
        }
        _churn(1);
        vm.warp(expiry);
        hook.settleTerm(termId);
        (uint256 pre, uint256 post) = _checkFeeCapLogs(vm.getRecordedLogs(), termId, 500_000, true);
        assertGe(pre, 2, "LP-only collections before activation");
        assertEq(post, 4, "three exercises and the settlement");

        // A void term: every collection is LP-only.
        _moveTo(key, SQRT_PRICE_1_1);
        vm.recordLogs();
        uint256 t2 = _open();
        _deposit(lpA, t2, 1000e18);
        _churn(1);
        _deposit(lpB, t2, 10e18);
        vm.warp(auctionEnd);
        _churn(1);
        vm.prank(lpA);
        hook.withdraw(t2);
        (pre, post) = _checkFeeCapLogs(vm.getRecordedLogs(), t2, 0, false);
        assertGe(pre, 2);
        assertEq(post, 0);
    }

    /// @dev I7: the fill records offeredSharePips(t) of section 6.5 for its block timestamp, and the
    ///      underwriter's fee claim is exactly feesPaid in each currency.
    function test_I7_auctionPricing() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        uint256[4] memory offsets = [uint256(0), 1, 1777, 3599];
        uint256 snap = vm.snapshotState();
        for (uint256 i; i < 4; i++) {
            vm.revertToState(snap);
            vm.warp(depositEnd + offsets[i]);
            (, uint24 share) = _underwrite(uw1, termId);
            assertEq(share, uint24(MIN_SHARE + FullMath.mulDiv(MAX_SHARE - MIN_SHARE, offsets[i], 3600)));
            assertEq(hook.getTerm(termId).sharePips, share);
        }
        // The last fill (at 3,599 s): fees, settlement, claim == feesPaid.
        _churn(2);
        vm.warp(expiry);
        hook.settleTerm(termId);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertGt(r.feesPaid0, 0);
        assertGt(r.feesPaid1, 0);
        assertEq(r.feesPaid0, FullMath.mulDiv(r.feesEarned0, r.sharePips, PIPS));
        assertEq(r.feesPaid1, FullMath.mulDiv(r.feesEarned1, r.sharePips, PIPS));
        vm.prank(uw1);
        (,, uint256 f0, uint256 f1) = hook.claim(termId);
        assertEq(f0, r.feesPaid0);
        assertEq(f1, r.feesPaid1);
    }

    /// @dev I8: escrowTotal is 0 before activation; the one fill pulls exactly escrowRequired(totalShares)
    ///      and activates in the same call; never before depositEnd, at or after auctionEnd, or after the
    ///      deadline; afterwards escrowTotal never changes while escrowRequired falls.
    function test_I8_activation() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 200e18);
        assertEq(hook.getTerm(termId).escrowTotal, 0);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.underwrite(termId, type(uint256).max);
        uint256 snap = vm.snapshotState();
        vm.warp(auctionEnd);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.underwrite(termId, type(uint256).max);
        vm.revertToState(snap);
        vm.warp(auctionEnd - 1);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.DeadlinePassed.selector);
        hook.underwrite(termId, block.timestamp - 1);
        assertEq(hook.getTerm(termId).escrowTotal, 0);

        uint256 escrow = _underwriteChecked(uw1, termId); // the last second of the auction
        assertEq(hook.getTerm(termId).activatedAt, auctionEnd - 1);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        _moveBase(1500);
        _exerciseChecked(lpB, termId, 200e18);
        _releaseChecked(termId);
        _moveBase(-1500);
        _exerciseChecked(lpA, termId, 300e18);
        assertEq(hook.getTerm(termId).escrowTotal, escrow, "escrowTotal never changes");
        assertEq(hook.escrowTarget(termId), escrow);
        assertLt(hook.escrowRequired(termId), escrow, "escrowRequired falls");
        assertEq(hook.escrowRequired(termId), _expectedEscrow(TL, TU, 700e18));
    }

    /// @dev I9: a void term has no underwriter and no escrow; every LP gets back the principal of its
    ///      liquidity at the price of its withdrawal plus every fee its shares earned (exact, by the model).
    function test_I9_void() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _churn(2);
        _depositChecked(lpB, termId, 250e18);
        vm.warp(depositEnd);
        _churn(1);
        vm.warp(auctionEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.underwriter, address(0));
        assertEq(t.escrowTotal, 0);
        assertEq(_bal(quote, uw1), FUNDS);
        _moveBase(500);
        _withdrawChecked(lpA, termId);
        _moveBase(-1500);
        _withdrawChecked(lpB, termId);
        Ghost storage g = ghost[termId];
        assertEq(g.uw0 + g.uw1, 0);
        assertEq(_bal(currency0, address(hook)), g.collected0 - g.paid0);
        assertEq(_bal(currency1, address(hook)), g.collected1 - g.paid1);
    }

    /// @dev I10: in Auction, Live and Expired deposit and withdraw revert; exercise and releaseEscrow work
    ///      only in Live; underwrite only in Auction; claim only in Settled.
    function test_I10_lock() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        _expectLocked(termId, IFloorRangeHook.Phase.Deposit, false, false, true, true, true, true);
        vm.warp(depositEnd);
        _expectLocked(termId, IFloorRangeHook.Phase.Auction, true, true, true, true, false, true);
        _underwrite(uw1, termId);
        _expectLocked(termId, IFloorRangeHook.Phase.Live, true, true, false, false, true, true);
        vm.warp(expiry);
        _expectLocked(termId, IFloorRangeHook.Phase.Expired, true, true, true, true, true, true);
        hook.settleTerm(termId);
        _expectLocked(termId, IFloorRangeHook.Phase.Settled, true, false, true, true, true, false);
    }

    /// @dev I11: the LPs' settled principal claims sum to at most settledAmount_c and fall short by less
    ///      than the number of LPs; the underwriter receives exactly the unused escrow and baseBought, and
    ///      escrowPaid + escrowReleased + escrowReturned == escrowTotal.
    function test_I11_conservationAtSettlement() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18 + 1);
        _depositChecked(lpB, termId, 333e18 + 3);
        _depositChecked(lpC, termId, 7);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
        _moveBase(1500);
        _exerciseChecked(lpA, termId, 100e18);
        _releaseChecked(termId);
        _moveBase(-1300);
        _exerciseChecked(lpB, termId, 111e18);
        _moveBase(-250); // settle inside the range: both currencies
        vm.warp(expiry);
        _settleChecked(termId);
        Ghost storage g = ghost[termId];
        uint256 sum0;
        uint256 sum1;
        address[3] memory lps = [lpA, lpB, lpC];
        for (uint256 i; i < 3; i++) {
            uint128 shares = ghostShares[termId][lps[i]];
            sum0 += FullMath.mulDiv(g.settled0, shares, g.settledShares);
            sum1 += FullMath.mulDiv(g.settled1, shares, g.settledShares);
            _withdrawSettledChecked(lps[i], termId);
        }
        assertGt(g.settled0, 0);
        assertGt(g.settled1, 0);
        assertLe(sum0, g.settled0);
        assertLe(sum1, g.settled1);
        assertLt(g.settled0 - sum0, 3);
        assertLt(g.settled1 - sum1, 3);
        (uint256 ret, uint256 baseGot,,) = _claimChecked(uw1, termId); // asserts the escrow identity
        assertEq(baseGot, g.baseBought);
        assertEq(g.escrowPaid + g.released + ret, g.escrowTotal);
    }

    /// @dev I12: only the curator opens terms, never outside the limits; a term's configuration never
    ///      changes after `openTerm`; the curator can take nothing and is paid nothing.
    function test_I12_curator() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.NotCurator.selector);
        hook.openTerm(p);
        p.maxSharePips = 500_001;
        vm.prank(curator);
        vm.expectRevert(IFloorRangeHook.ShareOutsideLimits.selector);
        hook.openTerm(p);

        uint256 c0 = _bal(currency0, curator);
        uint256 c1 = _bal(currency1, curator);
        uint256 termId = _open();
        bytes32 config = _configHash(termId);
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd + 5);
        _underwrite(uw1, termId);
        assertEq(_configHash(termId), config);
        _churn(1);
        _moveBase(-1300);
        vm.prank(lpA);
        hook.exercise(termId, 500e18, 0);
        vm.startPrank(curator);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        hook.exercise(termId, 1, 0);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.TermInProgress.selector, termId));
        hook.openTerm(_defaultParams());
        vm.stopPrank();
        assertEq(_configHash(termId), config);
        vm.warp(expiry);
        hook.settleTerm(termId);
        vm.startPrank(curator);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(termId);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);
        vm.stopPrank();
        vm.prank(lpA);
        hook.withdraw(termId);
        vm.prank(uw1);
        hook.claim(termId);
        assertEq(_configHash(termId), config);
        assertEq(_bal(currency0, curator), c0, "curator paid nothing");
        assertEq(_bal(currency1, curator), c1, "curator paid nothing");
    }

    /// @dev I13: through a whole term (including an exercise and the settlement, mirrored in the twin pool)
    ///      every swap returns the same BalanceDelta as in a pool without a hook; `afterSwap` never reverts
    ///      and returns no delta.
    function test_I13_swapsUntouched() public {
        uint256 termId = _open();
        _depositBoth(lpA, termId, 1000e18);
        _swapPairs();
        vm.warp(depositEnd);
        _swapPairs();
        _underwrite(uw1, termId);
        _swapPairs();
        _swapBoth(_baseIsCurrency0(), -int256(FUNDS), _sqrt(_poolTick(-1500)));
        // An exercise of 400 below the floor; the twin removes the same liquidity.
        vm.prank(lpA);
        hook.exercise(termId, 400e18, 0);
        _twinModify(-400e18);
        _swapBoth(!_baseIsCurrency0(), -int256(FUNDS), SQRT_PRICE_1_1);
        _swapPairs();
        vm.warp(expiry);
        _swapPairs();
        hook.settleTerm(termId);
        _twinModify(-600e18);
        // Both pools now have no liquidity in range: swaps move the price for free in both.
        (uint160 now_,) = _slot0(key);
        uint160 target = _sqrt(_poolTick(-300)) == now_ ? _sqrt(_poolTick(300)) : _sqrt(_poolTick(-300));
        _swapBoth(target < now_, -1e18, target);
        vm.prank(address(manager));
        (bytes4 sel, int128 d) =
            hook.afterSwap(address(this), key, SwapParams(true, -1, MIN_PRICE_LIMIT), BalanceDelta.wrap(0), ZERO_BYTES);
        assertEq(sel, IHooks.afterSwap.selector);
        assertEq(d, 0);
    }

    /// @dev I14: `floorReached` is true exactly when the tick at activation or at the end of a live swap
    ///      had the position holding only base; `extremeTick` is not written outside the live window; the
    ///      record's amounts equal the model's sums (the event sums are in test_termRecord_matchesEvents).
    function test_I14_record() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _moveBase(-1500); // before activation: not recorded
        assertEq(hook.getTerm(termId).extremeTick, 0, "not written before activation");
        assertFalse(hook.floorReached(termId), "not reached before activation");
        _moveTo(key, SQRT_PRICE_1_1);
        assertEq(hook.getTerm(termId).extremeTick, 0, "not written before activation (back up)");
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
        (, int24 t0) = _slot0(key);
        assertEq(hook.getTerm(termId).extremeTick, t0);
        assertFalse(hook.floorReached(termId), "activation inside the range");
        _moveBase(-839); // still inside for both orders
        (, int24 t1) = _slot0(key);
        bool onlyBase = _baseIsCurrency0() ? t1 < TL : t1 >= TU;
        assertEq(hook.floorReached(termId), onlyBase);
        _moveBase(-841);
        assertTrue(hook.floorReached(termId), "a live swap ended with the position holding only base");
        _moveBase(-400);
        _exerciseChecked(lpA, termId, 250e18);
        vm.warp(expiry);
        int24 ext = hook.getTerm(termId).extremeTick;
        _moveBase(-2400);
        assertEq(hook.getTerm(termId).extremeTick, ext, "not written after expiry");
        _moveTo(key, SQRT_PRICE_1_1);
        _churn(1);
        _settleChecked(termId);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        Ghost storage g = ghost[termId];
        assertEq(r.feesEarned0, g.earned0);
        assertEq(r.feesEarned1, g.earned1);
        assertEq(r.feesPaid0, g.uw0);
        assertEq(r.feesPaid1, g.uw1);
        assertEq(r.escrowPaid, g.escrowPaid);
        assertEq(r.baseBought, g.baseBought);
        assertEq(r.sharesExercised, g.sharesExercised);
        assertEq(r.escrowReleased, g.released);
        assertTrue(r.floorReached);

        // Activation with the position holding only base: reached at once (no price check in underwrite).
        _moveTo(key, SQRT_PRICE_1_1);
        uint256 t2 = _open();
        _deposit(lpB, t2, 10e18);
        vm.warp(depositEnd);
        _moveBase(-900);
        _underwrite(uw2, t2);
        assertTrue(hook.floorReached(t2));
    }

    /// @dev I15: `initialize` with this hook and any other key reverts (wrapped `WrongPool`).
    function test_I15_onePool() public {
        bytes memory wrapped = abi.encodeWithSelector(
            CustomRevert.WrappedError.selector,
            address(hook),
            IHooks.beforeInitialize.selector,
            abi.encodeWithSelector(IFloorRangeHook.WrongPool.selector),
            abi.encodeWithSelector(Hooks.HookCallFailed.selector)
        );
        PoolKey memory k = key;
        k.fee = 3001;
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);
        k = key;
        k.tickSpacing = 120;
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);
        k = key;
        k.fee = 0x800000;
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);
    }

    /// @dev I16: exactly `beforeInitialize` and `afterSwap`, no return-delta permission, address bits 0x2040.
    function test_I16_permissions() public view {
        Hooks.Permissions memory p = hook.getHookPermissions();
        assertTrue(p.beforeInitialize && p.afterSwap);
        assertFalse(p.beforeSwapReturnDelta || p.afterSwapReturnDelta);
        assertFalse(p.afterAddLiquidityReturnDelta || p.afterRemoveLiquidityReturnDelta);
        assertFalse(p.afterInitialize || p.beforeAddLiquidity || p.afterAddLiquidity);
        assertFalse(p.beforeRemoveLiquidity || p.afterRemoveLiquidity || p.beforeSwap);
        assertFalse(p.beforeDonate || p.afterDonate);
        assertEq(uint160(address(hook)) & Hooks.ALL_HOOK_MASK, Hooks.BEFORE_INITIALIZE_FLAG | Hooks.AFTER_SWAP_FLAG);
    }

    /// @dev I17: this contract runs for one token order and its twin for the other. The hook's notion of
    ///      base, the floor boundary and a full exercise below the floor follow the order.
    function test_I17_bothTokenOrders() public {
        assertEq(hook.baseIsCurrency0(), _baseIsCurrency0());
        uint256 termId = _liveTermChecked(1000e18, 0);
        assertEq(hook.getTerm(termId).floorPriceX96, _floorPriceX96(TL, TU));
        _moveBase(-1000);
        (, int24 tick) = _slot0(key);
        assertTrue(_baseIsCurrency0() ? tick < TL : tick >= TU);
        (uint256 b, uint256 q) = _exerciseChecked(lpA, termId, 1000e18);
        assertEq(b, _maxBase(TL, TU, 1000e18, false));
        assertEq(q, _expectedFloorPayout(termId, 1000e18));
        assertEq(_bal(base, address(hook)) >= b, true);
    }

    // ------------------------------------------------------------------------------------------------
    // Fuzz (section 10.3)
    // ------------------------------------------------------------------------------------------------

    /// @dev I2: random liquidity for three LPs, a random sequence of partial exercises at random prices
    ///      (the lowest price, the floor boundary, below it, inside and above the range), with releases after
    ///      a random subset. Exercises inside and above the range deliver less base than their share of the
    ///      escrow covers, so releases free real amounts, not only rounding. The sum paid never exceeds the
    ///      escrow, every release leaves exactly escrowRequired(totalShares), and the last exercises, at the
    ///      lowest price, each pay exactly floorPayout.
    function testFuzz_escrowCoversEveryExercise(uint128 la, uint128 lb, uint128 lc, uint256 seed) public {
        la = uint128(bound(la, 1, 300_000e18));
        lb = uint128(bound(lb, 1, 300_000e18));
        lc = uint128(bound(lc, 1, 300_000e18));
        _escrowCoversEveryExercise(la, lb, lc, seed);
    }

    /// @dev The fuzz test above is not limited to rounding-sized releases: over a few fixed seeds at least
    ///      one run releases more than a tenth of the escrow and still pays every later exercise in full.
    function test_escrowCoversEveryExercise_largeRelease() public {
        uint256 largest;
        uint256 total;
        for (uint256 s; s < 24 && largest * 10 <= total; s++) {
            uint256 snap = vm.snapshotState();
            (uint256 released, uint256 escrowTotal) = _escrowCoversEveryExercise(1000e18, 700e18, 300e18, s);
            if (released > largest) (largest, total) = (released, escrowTotal);
            vm.revertToState(snap);
        }
        assertGt(largest * 10, total, "a run released more than a tenth of the escrow");
    }

    function _escrowCoversEveryExercise(uint128 la, uint128 lb, uint128 lc, uint256 seed)
        internal
        returns (uint256 released, uint256 escrowTotal)
    {
        uint256 termId = _open();
        _depositChecked(lpA, termId, la);
        _depositChecked(lpB, termId, lb);
        _depositChecked(lpC, termId, lc);
        vm.warp(depositEnd + seed % 3600);
        _underwriteChecked(uw1, termId);
        address[3] memory lps = [lpA, lpB, lpC];
        for (uint256 i; i < 6; i++) {
            seed = uint256(keccak256(abi.encode(seed, i)));
            _moveAnywhere(seed);
            address lp = lps[seed % 3];
            uint128 shares = ghostShares[termId][lp];
            if (shares == 0) continue;
            _exerciseChecked(lp, termId, uint128(1 + (seed >> 8) % shares));
            _assertFunded(termId);
            if ((seed >> 16) % 2 == 0 && hook.releasableEscrow(termId) != 0) _releaseChecked(termId);
        }
        // Whatever was released, every share left is still paid the full floor at the lowest price.
        _moveTo(key, _extremeBaseSqrt(true));
        for (uint256 i; i < 3; i++) {
            uint128 shares = ghostShares[termId][lps[i]];
            if (shares == 0) continue;
            (uint256 b, uint256 q) = _exerciseChecked(lps[i], termId, shares);
            assertEq(b, _maxBase(TL, TU, shares, false), "only base at the lowest price");
            assertEq(q, _expectedFloorPayout(termId, shares), "floorPayout exactly");
        }
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.totalShares, 0);
        assertLe(t.escrowPaid + t.escrowReleased, t.escrowTotal, "never more than the escrow");
        _assertSolvent(_actors());
        (released, escrowTotal) = (t.escrowReleased, t.escrowTotal);
    }

    /// @dev I5: random liquidity and a random pool price from far below the range to above its top; the
    ///      exercise never reverts with minQuoteOut = the floor bound and pays at least it.
    function testFuzz_exerciseNeverBelowFloor(uint128 l, int256 baseTick, bool extreme) public {
        l = uint128(bound(l, 1, MAX_LIQ / 2));
        int24 bt = int24(bound(baseTick, -60_000, 3_000));
        uint256 termId = _open();
        _deposit(lpA, termId, l);
        _deposit(lpB, termId, MAX_LIQ / 2);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        if (extreme) _moveTo(key, _extremeBaseSqrt(true));
        else _moveBase(bt);
        uint256 minOut = _floorBound(termId, l);
        vm.prank(lpA);
        (uint256 b, uint256 q) = hook.exercise(termId, l, minOut);
        assertGe(q, minOut);
        (, int24 tick) = _slot0(key);
        if (_baseIsCurrency0() ? tick < TL : tick >= TU) {
            assertEq(b, _maxBase(TL, TU, l, false));
            assertEq(q, _expectedFloorPayout(termId, l));
        }
        _assertFunded(termId);
    }

    /// @dev I6, I7: random share bounds, random fill time and random trading; every collection credits the
    ///      underwriter exactly mulDiv(f, sharePips, PIPS) <= f * maxSharePips / PIPS <= f / 2.
    function testFuzz_feeSplitNeverExceedsCap(uint24 minS, uint24 maxS, uint256 offset, uint256 amount) public {
        maxS = uint24(bound(maxS, 0, 500_000));
        minS = uint24(bound(minS, 0, maxS));
        offset = bound(offset, 0, 3599);
        amount = bound(amount, 1e15, 50e18);
        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.minSharePips, p.maxSharePips) = (minS, maxS);
        uint256 termId = _openWith(p);
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd + offset);
        vm.recordLogs();
        (, uint24 share) = _underwrite(uw1, termId);
        assertEq(share, uint24(minS + FullMath.mulDiv(maxS - minS, offset, 3600)));
        _fixedTrades(amount);
        vm.prank(lpA);
        hook.exercise(termId, 400e18, 0);
        _fixedTrades(amount);
        vm.warp(expiry);
        hook.settleTerm(termId);
        (, uint256 post) = _checkFeeCapLogs(vm.getRecordedLogs(), termId, share, true);
        assertEq(post, 2);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertLe(r.feesPaid0 * PIPS, r.feesEarned0 * maxS);
        assertLe(r.feesPaid1 * PIPS, r.feesEarned1 * maxS);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _floorBound(uint256 termId, uint128 l) internal view returns (uint256) {
        uint256 payout = _expectedFloorPayout(termId, l);
        uint256 slack = (hook.getTerm(termId).floorPriceX96 >> 96) + 2;
        return payout > slack ? payout - slack : 0;
    }

    function _checkFloorBoundAt(uint256 termId, uint128 l, uint256 bound_, int24 bt, bool lowest) internal {
        uint256 snap = vm.snapshotState();
        if (lowest) _moveTo(key, _extremeBaseSqrt(true));
        else _moveBase(bt);
        vm.prank(lpA);
        (, uint256 q) = hook.exercise(termId, l, bound_);
        assertGe(q, bound_, "I5 bound");
        (, int24 tick) = _slot0(key);
        if (_baseIsCurrency0() ? tick < TL : tick >= TU) assertEq(q, _expectedFloorPayout(termId, l), "only base");
        vm.revertToState(snap);
    }

    /// @dev Checks every `FeesCollected` of the term: before `TermActivated` toUnderwriter is 0; after it
    ///      toUnderwriter == mulDiv(f, share, PIPS) <= f / 2. Requires fees > 0 in both currencies after
    ///      activation when `expectFees`. Returns the number of collections before and after activation.
    function _checkFeeCapLogs(Vm.Log[] memory logs, uint256 termId, uint24 share, bool expectFees)
        internal
        view
        returns (uint256 pre, uint256 post)
    {
        bool active;
        uint256 total0;
        uint256 total1;
        for (uint256 i; i < logs.length; i++) {
            if (logs[i].emitter != address(hook) || uint256(logs[i].topics[1]) != termId) continue;
            if (logs[i].topics[0] == IFloorRangeHook.TermActivated.selector) active = true;
            if (logs[i].topics[0] != IFloorRangeHook.FeesCollected.selector) continue;
            (uint256 f0, uint256 f1, uint256 u0, uint256 u1) =
                abi.decode(logs[i].data, (uint256, uint256, uint256, uint256));
            if (!active) {
                pre++;
                assertEq(u0 + u1, 0, "LP-only before activation");
                continue;
            }
            post++;
            total0 += f0;
            total1 += f1;
            assertEq(u0, FullMath.mulDiv(f0, share, PIPS), "toUnderwriter0");
            assertEq(u1, FullMath.mulDiv(f1, share, PIPS), "toUnderwriter1");
            assertLe(u0 * 2, f0, "at most half (0)");
            assertLe(u1 * 2, f1, "at most half (1)");
        }
        if (expectFees) {
            assertGt(total0, 0, "fees in currency0");
            assertGt(total1, 0, "fees in currency1");
        }
    }

    /// @dev Moves the base price to a pseudo-random point: the lowest price the pool allows, the floor
    ///      boundary, or a base tick between -3,000 and +3,000 (below, inside or above the range).
    function _moveAnywhere(uint256 seed) internal {
        uint256 k = (seed >> 4) % 4;
        if (k == 0) _moveTo(key, _extremeBaseSqrt(true));
        else if (k == 1) _moveBase(-840);
        else _moveBase(int24(int256((seed >> 24) % 6001)) - 3000);
    }

    function _fixedTrades(uint256 amount) internal {
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        for (uint256 i; i < 3; i++) {
            swapRouter.swap(
                key, SwapParams({zeroForOne: true, amountSpecified: -int256(amount), sqrtPriceLimitX96: _sqrt(-600)}), ts, ""
            );
            swapRouter.swap(
                key, SwapParams({zeroForOne: false, amountSpecified: -int256(amount), sqrtPriceLimitX96: _sqrt(600)}), ts, ""
            );
        }
    }

    function _configHash(uint256 termId) internal view returns (bytes32) {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        return keccak256(
            abi.encode(
                t.tickLower,
                t.tickUpper,
                t.depositEnd,
                t.auctionEnd,
                t.expiry,
                t.minSharePips,
                t.maxSharePips,
                t.maxLiquidity,
                t.floorPriceX96
            )
        );
    }

    /// @dev For each function, `true` means it must revert with WrongPhase(ph) in this phase.
    function _expectLocked(
        uint256 termId,
        IFloorRangeHook.Phase ph,
        bool depositLocked,
        bool withdrawLocked,
        bool exerciseLocked,
        bool releaseLocked,
        bool underwriteLocked,
        bool claimLocked
    ) internal {
        _assertPhase(termId, ph);
        bytes memory err = abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, ph);
        uint256 snap = vm.snapshotState();
        vm.startPrank(lpA);
        if (depositLocked) {
            vm.expectRevert(err);
            hook.deposit(termId, 1, type(uint256).max, type(uint256).max);
        }
        if (withdrawLocked) {
            vm.expectRevert(err);
            hook.withdraw(termId);
        }
        if (exerciseLocked) {
            vm.expectRevert(err);
            hook.exercise(termId, 1, 0);
        }
        if (releaseLocked) {
            vm.expectRevert(err);
            hook.releaseEscrow(termId);
        }
        vm.stopPrank();
        vm.startPrank(uw1);
        if (underwriteLocked) {
            vm.expectRevert(err);
            hook.underwrite(termId, type(uint256).max);
        }
        if (claimLocked) {
            vm.expectRevert(err);
            hook.claim(termId);
        }
        vm.stopPrank();
        // The functions this phase allows get past the phase check.
        if (!exerciseLocked) {
            vm.prank(lpA);
            hook.exercise(termId, 1, 0);
        }
        if (!underwriteLocked) _underwrite(uw1, termId);
        if (!claimLocked) {
            vm.prank(uw1);
            hook.claim(termId);
        }
        if (!withdrawLocked) {
            vm.prank(lpA);
            hook.withdraw(termId);
        }
        vm.revertToState(snap);
    }

    function _depositBoth(address lp, uint256 termId, uint128 liquidity) internal {
        _deposit(lp, termId, liquidity);
        _twinModify(int256(uint256(liquidity)));
    }

    function _twinModify(int256 delta) internal {
        modifyLiquidityRouter.modifyLiquidity(
            twinKey, ModifyLiquidityParams({tickLower: TL, tickUpper: TU, liquidityDelta: delta, salt: 0}), ZERO_BYTES
        );
    }

    function _swapPairs() internal {
        _swapBoth(true, -3e18, MIN_PRICE_LIMIT);
        _swapBoth(false, -5e18, MAX_PRICE_LIMIT);
        _swapBoth(true, 1e18, MIN_PRICE_LIMIT);
        _swapBoth(false, 2e18, MAX_PRICE_LIMIT);
    }

    function _swapBoth(bool zeroForOne, int256 amount, uint160 limit) internal {
        SwapParams memory sp = SwapParams({zeroForOne: zeroForOne, amountSpecified: amount, sqrtPriceLimitX96: limit});
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        BalanceDelta hooked = swapRouter.swap(key, sp, ts, ZERO_BYTES);
        BalanceDelta plain = swapRouter.swap(twinKey, sp, ts, ZERO_BYTES);
        assertEq(BalanceDelta.unwrap(hooked), BalanceDelta.unwrap(plain), "same BalanceDelta");
        (uint160 s1,) = _slot0(key);
        (uint160 s2,) = _slot0(twinKey);
        assertEq(s1, s2, "same price");
    }
}

contract InvariantsTest_Base0 is InvariantsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract InvariantsTest_Base1 is InvariantsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
