// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Vm} from "forge-std/Vm.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {SwapParams, ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @notice Settlement, LP withdrawals after settlement, the underwriter's claim, the fee split, the record
///         and the independence of consecutive terms.
abstract contract SettlementTest is FloorRangeFixture {
    /// @dev Sums of the events of one term, split at its `TermActivated`.
    struct EventSums {
        bool activatedSeen;
        uint256 preCollections; // FeesCollected before TermActivated
        uint256 preFees; // fees0 + fees1 of those
        uint256 preToUnderwriter;
        uint256 collections; // FeesCollected after TermActivated
        uint256 fees0;
        uint256 fees1;
        uint256 toUw0;
        uint256 toUw1;
        uint256 escrowPaid;
        uint256 baseBought;
        uint256 sharesExercised;
        uint256 released;
        uint256 lpFeesPaid0; // LpFeesPaid after activation
        uint256 lpFeesPaid1;
        uint256 splitMismatches; // collections whose toUnderwriter differs from mulDiv(f, share, PIPS)
        uint256 lastFees0; // the last collection of the term
        uint256 lastFees1;
    }

    // ------------------------------------------------------------------------------------------------
    // Fee split
    // ------------------------------------------------------------------------------------------------

    /// @dev One underwriter at 26.5%; swaps in both directions; an exercise and the settlement each collect
    ///      fees. Every collection credits the underwriter exactly mulDiv(f, sharePips, PIPS), its claim is
    ///      exactly feesPaid, and the LPs are paid the rest up to rounding dust.
    function test_feeSplit_exact() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _depositChecked(lpB, termId, 400e18);
        vm.warp(depositEnd + 1980);
        vm.recordLogs();
        _underwriteChecked(uw1, termId);
        assertEq(hook.getTerm(termId).sharePips, 265_000);
        _churn(3);
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0, "fees in currency0 before the exercise");
        assertGt(f1, 0, "fees in currency1 before the exercise");
        _moveBase(-200);
        _exerciseChecked(lpA, termId, 250e18);
        _churn(2);
        vm.warp(expiry);
        _settleChecked(termId);
        EventSums memory e = _sumEvents(vm.getRecordedLogs(), termId, 265_000);

        assertEq(e.collections, 2, "two collections after activation");
        assertEq(e.splitMismatches, 0, "toUnderwriter == mulDiv(f, sharePips, PIPS) in every collection");
        assertGt(e.fees0, 0);
        assertGt(e.fees1, 0);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertEq(r.feesPaid0, e.toUw0);
        assertEq(r.feesPaid1, e.toUw1);
        // The cap: at most 26.5% (and so at most 50%) of what the range earned.
        assertLe(r.feesPaid0 * PIPS, r.feesEarned0 * 265_000);
        assertLe(r.feesPaid1 * PIPS, r.feesEarned1 * 265_000);

        (,, uint256 c0, uint256 c1) = _claimChecked(uw1, termId);
        assertEq(c0, r.feesPaid0);
        assertEq(c1, r.feesPaid1);
        _withdrawSettledChecked(lpA, termId);
        _withdrawSettledChecked(lpB, termId);
        // LPs received the rest of every collection, minus at most a few units of rounding per collection.
        Ghost storage g = ghost[termId];
        assertLe(g.paid0, g.collected0 - g.uw0);
        assertLe(g.paid1, g.collected1 - g.uw1);
        assertLe(g.collected0 - g.uw0 - g.paid0, 3 * g.collections);
        assertLe(g.collected1 - g.uw1 - g.paid1, 3 * g.collections);
        _assertSolvent(_actors());
    }

    // ------------------------------------------------------------------------------------------------
    // Settlement and claims
    // ------------------------------------------------------------------------------------------------

    /// @dev Balances before the term (quote A, base A, quote B, base B, quote uw, base uw) and the LPs'
    ///      running (quote, base) deltas summed from what each call returned.
    uint256[6] internal startBal;
    int256[4] internal lpDelta;

    /// @dev Two LPs and one underwriter; lpA exits part of its shares above the range (escrow freed and
    ///      released), then exercises another part below the floor; the price recovers; after expiry the
    ///      term is settled and everybody is paid. Every party ends with exactly what section 6 says,
    ///      counted from its balance before the term.
    function test_settle_andClaims_exact() public {
        startBal =
            [_bal(quote, lpA), _bal(base, lpA), _bal(quote, lpB), _bal(base, lpB), _bal(quote, uw1), _bal(base, uw1)];
        uint256 termId = _open();
        _addDelta(0, _depositSigned(lpA, termId, 600e18));
        _addDelta(2, _depositSigned(lpB, termId, 400e18));
        vm.warp(depositEnd + 600);
        _underwriteChecked(uw1, termId);
        _churn(2);

        // Part of lpA's shares leaves above the range: no base, the escrow it covered is released.
        _moveBase(1100);
        _addExercise(0, lpA, termId, 100e18);
        assertGt(_releaseChecked(termId), 0);
        // Below the floor lpA exercises another part.
        _moveBase(-1100);
        _addExercise(0, lpA, termId, 200e18);
        // The price recovers inside the range; more trading.
        _moveTo(key, SQRT_PRICE_1_1);
        _churn(1);
        _assertFunded(termId);
        _assertSolvent(_actors());

        vm.warp(expiry);
        _settleChecked(termId);
        {
            (uint256 a0, uint256 a1) = _withdrawSettledChecked(lpA, termId);
            _addDelta(0, [int256(a0), int256(a1)]);
            (uint256 b0, uint256 b1) = _withdrawSettledChecked(lpB, termId);
            _addDelta(2, [int256(b0), int256(b1)]);
        }
        _assertUnderwriterEnd(termId);

        // LPs: exactly the sum of what each call of section 5 paid them, minus their deposits.
        assertEq(int256(_bal(quote, lpA)), int256(startBal[0]) + lpDelta[0], "lpA quote");
        assertEq(int256(_bal(base, lpA)), int256(startBal[1]) + lpDelta[1], "lpA base");
        assertEq(int256(_bal(quote, lpB)), int256(startBal[2]) + lpDelta[2], "lpB quote");
        assertEq(int256(_bal(base, lpB)), int256(startBal[3]) + lpDelta[3], "lpB base");

        // Nothing more to take.
        _expectNothingToClaim(uw1, termId);
        _expectNothingToClaim(stranger, termId);
        _expectNothingToClaim(lpA, termId);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);

        // I3 / I11: the hook keeps only rounding dust.
        Ghost storage g = ghost[termId];
        uint256 bound = 2 * (g.collections + g.ops);
        assertLe(_bal(currency0, address(hook)), bound, "dust0");
        assertLe(_bal(currency1, address(hook)), bound, "dust1");
        assertLe(g.paid0, g.collected0 - g.uw0);
        assertLe(g.paid1, g.collected1 - g.uw1);
    }

    /// @dev The underwriter claims and ends with exactly: balance before - escrow + release + unused escrow
    ///      + its quote fees in quote, and balance before + base bought + its base fees in base.
    function _assertUnderwriterEnd(uint256 termId) internal {
        (uint256 ret, uint256 baseGot, uint256 uf0, uint256 uf1) = _claimChecked(uw1, termId);
        Ghost storage g = ghost[termId];
        assertEq(ret, g.escrowTotal - g.escrowPaid - g.released, "unused escrow");
        assertEq(baseGot, g.baseBought);
        (uint256 feeBase, uint256 feeQuote) = _baseQuote(uf0, uf1);
        assertEq(_bal(quote, uw1), startBal[4] - g.escrowTotal + g.released + ret + feeQuote, "uw quote at the end");
        assertEq(_bal(base, uw1), startBal[5] + g.baseBought + feeBase, "uw base at the end");
        assertGt(g.released, 0);
        assertGt(g.baseBought, 0);
        assertGt(feeQuote, 0);
        assertGt(feeBase, 0);
    }

    function _expectNothingToClaim(address who, uint256 termId) internal {
        vm.prank(who);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(termId);
    }

    /// @dev Every LP exercises everything: the term settles before expiry and the PoolManager is not called.
    function test_settle_earlyWhenNoSharesLeft() public {
        uint256 termId = _liveTermChecked(1000e18, 300e18);
        _churn(1);
        _moveBase(-1000);
        _exerciseChecked(lpA, termId, 1000e18);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.settleTerm(termId); // lpB still holds shares
        _exerciseChecked(lpB, termId, 300e18);
        assertLt(block.timestamp, expiry);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);

        vm.recordLogs();
        _settleChecked(termId);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        assertEq(logs.length, 1, "only TermSettled");
        assertEq(logs[0].emitter, address(hook));
        assertEq(logs[0].topics[0], IFloorRangeHook.TermSettled.selector);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.settledShares, 0);
        assertEq(t.settledAmount0 + t.settledAmount1, 0);
        (uint256 ret,,,) = _claimChecked(uw1, termId);
        assertEq(ret, ghost[termId].escrowTotal - ghost[termId].escrowPaid);
        // A new term can open before the old expiry.
        _moveTo(key, SQRT_PRICE_1_1);
        assertEq(_open(), termId + 1);
    }

    /// @dev I14 at the other end of the live window: once a term is settled early (Live with no shares
    ///      left, before expiry) swaps no longer write its record. Every LP leaves above the range (Q1), so
    ///      the floor was never reached; a swap below the floor after settlement must not change that.
    function test_settle_earlyFreezesTheRecord() public {
        uint256 termId = _liveTermChecked(1000e18, 300e18);
        _churn(1);
        _moveBase(1500); // above the range: the position holds only quote
        _exerciseChecked(lpA, termId, 1000e18);
        _exerciseChecked(lpB, termId, 300e18);
        _settleChecked(termId);
        assertLt(block.timestamp, expiry, "settled before expiry");
        assertEq(hook.currentTermId(), termId, "still the current term");
        int24 ext = hook.getTerm(termId).extremeTick;
        assertFalse(hook.floorReached(termId), "floor not reached before settlement");

        _moveBase(-1500); // below the floor, while the settled term is still the current one
        (, int24 tick) = _slot0(key);
        assertTrue(_baseIsCurrency0() ? tick < TL : tick >= TU, "the swap went below the floor");
        assertEq(hook.getTerm(termId).extremeTick, ext, "extremeTick unchanged after settlement");
        assertFalse(hook.floorReached(termId), "floorReached unchanged after settlement");
        assertFalse(hook.termRecord(termId).floorReached, "record unchanged after settlement");
    }

    /// @notice Every revert of `settleTerm`, in each phase it is refused (I10).
    function test_settle_reverts() public {
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.None));
        hook.settleTerm(1);
        uint256 termId = _open();
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.settleTerm(termId);
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Auction));
        hook.settleTerm(termId);
        uint256 snap = vm.snapshotState();
        vm.warp(auctionEnd);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.settleTerm(termId);
        vm.revertToState(snap);
        _underwrite(uw1, termId);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.settleTerm(termId);
        vm.warp(expiry - 1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.settleTerm(termId);
        vm.warp(expiry);
        hook.settleTerm(termId);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Settled));
        hook.settleTerm(termId);
    }

    /// @notice `claim` is refused before settlement, for anyone but the underwriter, and a second time (I10).
    function test_claim_reverts() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Deposit));
        hook.claim(termId);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.claim(termId);
        vm.warp(expiry);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        hook.claim(termId);
        hook.settleTerm(termId);
        vm.prank(uw2);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(termId);
        vm.prank(uw1);
        hook.claim(termId);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(termId);
    }

    // ------------------------------------------------------------------------------------------------
    // The record
    // ------------------------------------------------------------------------------------------------

    /// @dev Logs a whole term with trading in the Deposit phase, while Live and between expiry and
    ///      settlement, an exit above the range, a release and an exercise below the floor. The record
    ///      equals the sums of the events after `TermActivated`; the collections before it are LP-only and
    ///      not in the record; fees accrued after expiry are in it; `extremeTick` ignores swaps after expiry.
    function test_termRecord_matchesEvents() public {
        vm.recordLogs();
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _churn(2);
        _depositChecked(lpB, termId, 500e18);
        _churn(1);
        vm.warp(depositEnd + 900);
        _underwriteChecked(uw1, termId);
        _churn(2);
        _moveBase(1000);
        _exerciseChecked(lpB, termId, 200e18);
        _releaseChecked(termId);
        _moveBase(-1000);
        _exerciseChecked(lpA, termId, 300e18);
        _moveTo(key, SQRT_PRICE_1_1);
        _churn(1);
        vm.warp(expiry);
        int24 extremeAtExpiry = hook.getTerm(termId).extremeTick;
        _moveBase(-2000); // after expiry: not recorded
        _moveTo(key, SQRT_PRICE_1_1);
        _churn(1); // fees after expiry, collected at settlement
        (uint256 late0, uint256 late1) = _positionFees(termId, TL, TU);
        assertGt(late0 + late1, 0);
        _settleChecked(termId);
        assertEq(hook.getTerm(termId).extremeTick, extremeAtExpiry, "no record after expiry");

        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        EventSums memory e = _sumEvents(vm.getRecordedLogs(), termId, t.sharePips);
        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        assertTrue(e.activatedSeen);
        assertGe(e.preCollections, 2, "LP-only collections before activation exist");
        assertGt(e.preFees, 0, "and carried fees");
        assertEq(e.preToUnderwriter, 0, "none of them paid the underwriter");
        assertEq(e.collections, 3, "two exercises and the settlement");
        assertEq(r.feesEarned0, e.fees0, "feesEarned0");
        assertEq(r.feesEarned1, e.fees1, "feesEarned1");
        assertEq(r.feesPaid0, e.toUw0, "feesPaid0");
        assertEq(r.feesPaid1, e.toUw1, "feesPaid1");
        assertEq(r.escrowPaid, e.escrowPaid, "escrowPaid");
        assertEq(r.baseBought, e.baseBought, "baseBought");
        assertEq(r.sharesExercised, e.sharesExercised, "sharesExercised");
        assertEq(r.escrowReleased, e.released, "escrowReleased");
        assertEq(e.splitMismatches, 0);
        // The settlement collection includes the fees accrued after expiry.
        assertEq(e.lastFees0, late0);
        assertEq(e.lastFees1, late1);
        assertTrue(r.floorReached);
        assertEq(r.extremeTick, t.extremeTick);
        assertTrue(r.settled);
        assertEq(r.underwriter, uw1);
        assertEq(r.escrowTotal, ghost[termId].escrowTotal);
        assertEq(r.activatedAt, depositEnd + 900);
    }

    // ------------------------------------------------------------------------------------------------
    // Consecutive terms
    // ------------------------------------------------------------------------------------------------

    /// @dev A second term with another range opens after the first is settled, while lpA and the
    ///      underwriter of the first term have not collected yet. Positions, accounts and records do not
    ///      mix, and the first term's claims still pay exactly.
    function test_secondTerm_isIndependent() public {
        uint256 t1 = _liveTermChecked(1000e18, 200e18);
        _churn(2);
        _moveBase(-1000);
        _exerciseChecked(lpB, t1, 200e18);
        _moveTo(key, SQRT_PRICE_1_1);
        vm.warp(expiry);
        _settleChecked(t1);
        IFloorRangeHook.TermRecord memory r1 = hook.termRecord(t1);
        bytes32 rec1 = keccak256(abi.encode(r1));

        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.tickLower, p.tickUpper) = (-1200, 600);
        uint256 t2 = _openWith(p);
        assertEq(t2, t1 + 1);
        _depositChecked(lpA, t2, 300e18);
        _depositChecked(lpC, t2, 700e18);
        vm.warp(depositEnd + 1);
        _underwriteChecked(uw2, t2);
        _churn(2);
        _moveBase(-1300);
        _exerciseChecked(lpC, t2, 350e18);
        _assertSolvent(_actors());

        // Separate positions (salt = term id) and separate accounts.
        assertEq(_positionLiquidity(t1, TL, TU), 0);
        assertEq(_positionLiquidity(t2, -1200, 600), 650e18);
        assertEq(hook.lpAccount(t1, lpA).shares, 1000e18);
        assertEq(hook.lpAccount(t2, lpA).shares, 300e18);
        assertEq(hook.lpAccount(t1, lpC).shares, 0);
        assertEq(keccak256(abi.encode(hook.termRecord(t1))), rec1, "term 1 record unchanged");
        assertEq(hook.termRecord(t2).underwriter, uw2);
        assertEq(hook.getTerm(t2).floorPriceX96, _floorPriceX96(-1200, 600));

        // Term 1 claims still pay exactly while term 2 is live.
        _withdrawSettledChecked(lpA, t1);
        _claimChecked(uw1, t1);
        vm.prank(uw2);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(t1);
        _assertSolvent(_actors());

        vm.warp(expiry);
        _settleChecked(t2);
        _withdrawSettledChecked(lpA, t2);
        _withdrawSettledChecked(lpC, t2);
        _claimChecked(uw2, t2);
        uint256 bound = 2 * (ghost[t1].collections + ghost[t1].ops + ghost[t2].collections + ghost[t2].ops);
        assertLe(_bal(currency0, address(hook)), bound);
        assertLe(_bal(currency1, address(hook)), bound);
    }

    // ------------------------------------------------------------------------------------------------
    // Outside liquidity (non-goal 16)
    // ------------------------------------------------------------------------------------------------

    /// @dev The same fixed-size swaps run twice from one snapshot; in the second run a stranger has added
    ///      liquidity directly to the pool in a narrow band around the price. The hook's position earns
    ///      less, the underwriter is credited less, by what the stranger's position took, and the floor is
    ///      unchanged.
    function test_outsideLiquidity_dilutesUnderwriterFees() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        uint256 escrowBefore = hook.getTerm(termId).escrowTotal;
        uint256 snap = vm.snapshotState();

        _fixedSwaps();
        vm.warp(expiry);
        hook.settleTerm(termId);
        IFloorRangeHook.TermRecord memory alone = hook.termRecord(termId);
        vm.revertToState(snap);

        modifyLiquidityRouter.modifyLiquidity(
            key, ModifyLiquidityParams({tickLower: -60, tickUpper: 60, liquidityDelta: 20_000e18, salt: 0}), ZERO_BYTES
        );
        _fixedSwaps();
        // The stranger collects its fees with a zero-liquidity change.
        uint256 s0 = _bal(currency0, address(this));
        uint256 s1 = _bal(currency1, address(this));
        modifyLiquidityRouter.modifyLiquidity(
            key, ModifyLiquidityParams({tickLower: -60, tickUpper: 60, liquidityDelta: 0, salt: 0}), ZERO_BYTES
        );
        uint256 st0 = _bal(currency0, address(this)) - s0;
        uint256 st1 = _bal(currency1, address(this)) - s1;
        vm.warp(expiry);
        hook.settleTerm(termId);
        IFloorRangeHook.TermRecord memory diluted = hook.termRecord(termId);

        assertGt(alone.feesEarned0, 0);
        assertGt(alone.feesEarned1, 0);
        assertGt(st0, 0);
        assertGt(st1, 0);
        assertLt(diluted.feesEarned0, alone.feesEarned0);
        assertLt(diluted.feesEarned1, alone.feesEarned1);
        assertLt(diluted.feesPaid0, alone.feesPaid0);
        assertLt(diluted.feesPaid1, alone.feesPaid1);
        // The traders paid the same fees; the stranger's position took the difference (up to rounding).
        assertApproxEqAbs(diluted.feesEarned0 + st0, alone.feesEarned0, 20);
        assertApproxEqAbs(diluted.feesEarned1 + st1, alone.feesEarned1, 20);
        // Most of the fees went to the stranger: the underwriter's income fell by more than half.
        assertLt(diluted.feesPaid0 * 2, alone.feesPaid0);
        assertLt(diluted.feesPaid1 * 2, alone.feesPaid1);
        // The floor is unchanged.
        assertEq(diluted.escrowTotal, escrowBefore);
        assertEq(alone.escrowTotal, escrowBefore);
        assertEq(hook.escrowRequired(termId), _expectedEscrow(TL, TU, 1000e18));
    }

    /// @dev Ten pairs of fixed exact-input swaps (the trading volume does not depend on the liquidity).
    function _fixedSwaps() internal {
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        for (uint256 i; i < 10; i++) {
            swapRouter.swap(
                key, SwapParams({zeroForOne: true, amountSpecified: -2e18, sqrtPriceLimitX96: MIN_PRICE_LIMIT}), ts, ZERO_BYTES
            );
            swapRouter.swap(
                key, SwapParams({zeroForOne: false, amountSpecified: -2e18, sqrtPriceLimitX96: MAX_PRICE_LIMIT}), ts, ZERO_BYTES
            );
        }
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _depositSigned(address lp, uint256 termId, uint128 liquidity) internal returns (int256[2] memory d) {
        (uint256 e0, uint256 e1) = _expectedAddFor(termId, liquidity);
        (uint256 o0, uint256 o1) = _ghostPending(termId, lp); // fees paid on earlier shares (none here)
        _depositChecked(lp, termId, liquidity);
        d = [int256(o0) - int256(e0), int256(o1) - int256(e1)];
    }

    /// @dev Adds currency0/currency1 amounts to the LP's (quote, base) running delta at `at`.
    function _addDelta(uint256 at, int256[2] memory d) internal {
        (int256 b, int256 q) = _baseIsCurrency0() ? (d[0], d[1]) : (d[1], d[0]);
        lpDelta[at] += q;
        lpDelta[at + 1] += b;
    }

    function _addExercise(uint256 at, address lp, uint256 termId, uint128 liquidity) internal {
        (uint256 o0, uint256 o1) = _ghostPendingAfterCollect(termId, lp);
        (, uint256 quoteOut) = _exerciseChecked(lp, termId, liquidity);
        (uint256 fb, uint256 fq) = _baseQuote(o0, o1);
        lpDelta[at] += int256(quoteOut + fq);
        lpDelta[at + 1] += int256(fb);
    }

    /// @dev The LP's pending fees after the collection an exercise is about to make (model only; no state change).
    function _ghostPendingAfterCollect(uint256 termId, address lp) internal returns (uint256 o0, uint256 o1) {
        uint256 snap = vm.snapshotState();
        _ghostCollectFor(termId);
        (o0, o1) = _ghostPending(termId, lp);
        vm.revertToState(snap);
    }

    function _sumEvents(Vm.Log[] memory logs, uint256 termId, uint24 sharePips)
        internal
        view
        returns (EventSums memory e)
    {
        for (uint256 i; i < logs.length; i++) {
            if (logs[i].emitter != address(hook)) continue;
            if (logs[i].topics.length < 2 || uint256(logs[i].topics[1]) != termId) continue;
            bytes32 sig = logs[i].topics[0];
            if (sig == IFloorRangeHook.TermActivated.selector) {
                e.activatedSeen = true;
            } else if (sig == IFloorRangeHook.FeesCollected.selector) {
                (uint256 f0, uint256 f1, uint256 u0, uint256 u1) =
                    abi.decode(logs[i].data, (uint256, uint256, uint256, uint256));
                if (!e.activatedSeen) {
                    e.preCollections++;
                    e.preFees += f0 + f1;
                    e.preToUnderwriter += u0 + u1;
                    continue;
                }
                e.collections++;
                e.fees0 += f0;
                e.fees1 += f1;
                e.toUw0 += u0;
                e.toUw1 += u1;
                e.lastFees0 = f0;
                e.lastFees1 = f1;
                if (u0 != FullMath.mulDiv(f0, sharePips, 1_000_000) || u1 != FullMath.mulDiv(f1, sharePips, 1_000_000)) {
                    e.splitMismatches++;
                }
            } else if (sig == IFloorRangeHook.Exercised.selector) {
                (uint128 l, uint256 b,, uint256 fromEscrow) = abi.decode(logs[i].data, (uint128, uint256, uint256, uint256));
                e.sharesExercised += l;
                e.baseBought += b;
                e.escrowPaid += fromEscrow;
            } else if (sig == IFloorRangeHook.EscrowReleased.selector) {
                e.released += abi.decode(logs[i].data, (uint256));
            } else if (sig == IFloorRangeHook.LpFeesPaid.selector && e.activatedSeen) {
                (uint256 p0, uint256 p1) = abi.decode(logs[i].data, (uint256, uint256));
                e.lpFeesPaid0 += p0;
                e.lpFeesPaid1 += p1;
            }
        }
    }
}

contract SettlementTest_Base0 is SettlementTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract SettlementTest_Base1 is SettlementTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
