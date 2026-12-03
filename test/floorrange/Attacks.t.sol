// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Attempts to take another party's funds by moving the pool price around a state change, and
///         reentrancy attempts. Each attack either fails or leaves the attacker worse off.
abstract contract AttacksTest is FloorRangeFixture {
    // ------------------------------------------------------------------------------------------------
    // Price moved around a state change
    // ------------------------------------------------------------------------------------------------

    /// @dev A stranger sandwiches an LP's deposit: it pushes the base price up inside the range so the LP
    ///      would pay more quote per unit of liquidity. The LP's amount caps (the amounts at the fair price)
    ///      make the deposit revert; the attacker's round trip through lpA's liquidity costs it the fees,
    ///      which go to lpA.
    function test_attack_sandwichDeposit_stoppedByAmountCaps() public {
        uint256 termId = _open();
        _depositChecked(lpA, termId, 1000e18);
        _approveRouter(stranger);
        uint160 fair = _currentSqrt();
        (uint256 c0, uint256 c1) = _expectedAdd(TL, TU, 500e18); // the LP's caps, at the fair price
        uint256 v0 = _valueAt(stranger, fair);

        _swapAs(stranger, false, _sqrt(_poolTick(400))); // base price up, still inside the range
        vm.prank(lpB);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.deposit(termId, 500e18, c0, c1);
        _swapAs(stranger, true, fair);

        assertEq(_currentSqrt(), fair);
        assertLt(_valueAt(stranger, fair), v0, "the attacker paid round-trip fees");
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0 + f1, 0, "which accrue to lpA's position");
        vm.prank(lpB);
        (uint256 a0, uint256 a1) = hook.deposit(termId, 500e18, c0, c1);
        assertEq(a0, c0);
        assertEq(a1, c1);
    }

    /// @dev The underwriter sandwiches an LP's exercise: it sells base to push the price below the range
    ///      so that the LP sells more base at the floor. The LP's `minQuoteOut` (from `previewExercise`)
    ///      makes the exercise revert; the attacker swaps back and has lost the round-trip fees.
    function test_attack_sandwichExercise_failsAndCostsTheAttacker() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        _approveRouter(uw1);
        _moveBase(-300);
        uint160 fair = _currentSqrt();
        uint128 l = 600e18;
        (, uint256 pq, uint256 pe) = hook.previewExercise(termId, l);
        uint256 lpQuoteBefore = _bal(quote, lpA);
        uint256 v0 = _valueAt(uw1, fair);

        _swapAs(uw1, true, _sqrt(_poolTick(-1500))); // front-run: base price down, below the range
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        hook.exercise(termId, l, pq + pe);
        _swapAs(uw1, false, fair); // back-run

        assertEq(_currentSqrt(), fair, "price restored");
        assertEq(_bal(quote, lpA), lpQuoteBefore, "the LP lost nothing");
        assertEq(hook.lpAccount(termId, lpA).shares, 1000e18, "and kept its shares");
        assertEq(hook.getTerm(termId).escrowPaid, 0);
        assertLt(_valueAt(uw1, fair), v0, "the attacker paid for the attempt");
        // The LP exercises at the fair price and gets exactly the preview.
        vm.prank(lpA);
        (, uint256 q) = hook.exercise(termId, l, pq + pe);
        assertEq(q, pq + pe);
    }

    /// @dev A stranger pushes the price below the range just before `settleTerm`, so the LPs are settled
    ///      in base only, then moves it back. The push trades against the position along its curve: the
    ///      LPs' settlement is worth more at the fair price than without the push, the attacker less.
    function test_attack_pushAroundSettlement_costsTheAttacker() public {
        uint256 termId = _liveTermChecked(1000e18, 500e18);
        _churn(1);
        vm.warp(expiry);
        _approveRouter(stranger);
        uint160 fair = _currentSqrt();
        uint256 snap = vm.snapshotState();
        hook.settleTerm(termId);
        uint256 honest = _settledValueAt(termId, fair);
        vm.revertToState(snap);

        uint256 v0 = _valueAt(stranger, fair);
        _swapAs(stranger, true, _sqrt(_poolTick(-1500)));
        hook.settleTerm(termId);
        _swapAs(stranger, false, fair); // free: the position is gone, nothing trades
        assertEq(_currentSqrt(), fair);
        uint256 attacked = _settledValueAt(termId, fair);
        assertGt(attacked, honest, "the LPs' settlement is worth more at the fair price");
        uint256 loss = v0 - _valueAt(stranger, fair);
        assertGt(loss, 0, "the attacker lost");
        // What the LPs gained came out of the attacker's pocket (the rest of its loss is the swap fee).
        assertGe(loss, attacked - honest, "the attacker paid at least the LPs' gain");
    }

    /// @dev `underwrite` reads no price: the amount pulled and the share recorded are the same wherever a
    ///      manipulator puts the price first. Only the record shows where the price was.
    function test_attack_pushAroundUnderwrite_changesNothing() public {
        uint256 termId = _open();
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd + 1200);
        uint256 snap = vm.snapshotState();
        (uint256 amount, uint24 share) = _underwrite(uw1, termId);
        int24[2] memory pushes = [int24(-1500), 1500];
        for (uint256 i; i < 2; i++) {
            vm.revertToState(snap);
            _moveBase(pushes[i]);
            (uint256 a2, uint24 s2) = _underwrite(uw1, termId);
            assertEq(a2, amount);
            assertEq(s2, share);
            assertEq(hook.floorReached(termId), pushes[i] < 0);
        }
        assertEq(amount, _expectedEscrow(TL, TU, 1000e18));
        assertEq(share, 200_000);
    }

    /// @dev After settlement nothing reads the price: withdrawals and the claim pay the same amounts
    ///      whatever the price is when they are called.
    function test_attack_pushAroundSettledClaims_changesNothing() public {
        uint256 termId = _liveTermChecked(1000e18, 250e18);
        _churn(2);
        _moveBase(-1000);
        _exerciseChecked(lpB, termId, 100e18);
        _moveTo(key, SQRT_PRICE_1_1);
        vm.warp(expiry);
        _settleChecked(termId);
        uint256 snap = vm.snapshotState();
        bytes32 honest = _payoutsHash(termId);
        vm.revertToState(snap);
        _moveBase(-2400);
        assertEq(_payoutsHash(termId), honest, "price below the range: same payouts");
        vm.revertToState(snap);
        _moveBase(2400);
        assertEq(_payoutsHash(termId), honest, "price above the range: same payouts");
    }

    /// @dev LP B (a small LP) tries to extract escrow: it dumps base into the range to push the price below
    ///      the floor, exercises all its shares at the floor price and buys the base back. LP A's position
    ///      is unchanged at the fair price and earned the fees, the underwriter bought base for less than
    ///      it is worth at the fair price, and B ends worse off than if it had done nothing.
    function test_attack_lpDumpsThenExercises_costsTheAttacker() public {
        uint256 termId = _liveTermChecked(1000e18, 100e18);
        _approveRouter(lpB);
        uint160 fair = _currentSqrt();
        uint256 snap = vm.snapshotState();
        // Baseline: nobody does anything; both LPs are settled at the fair price after expiry.
        vm.warp(expiry);
        hook.settleTerm(termId);
        vm.prank(lpB);
        hook.withdraw(termId);
        uint256 bHonest = _valueAt(lpB, fair);
        uint256[4] memory honestA = _withdrawAll(lpA, termId);
        vm.revertToState(snap);

        _swapAs(lpB, true, _sqrt(_poolTick(-1500)));
        vm.prank(lpB);
        (uint256 baseSold, uint256 paid) = hook.exercise(termId, 100e18, 0);
        _swapAs(lpB, false, fair);
        assertEq(_currentSqrt(), fair);
        // A's stake is untouched: its shares and the liquidity left in the position are exactly its 1000e18,
        // and the position earned fees from B's trades.
        assertEq(hook.lpAccount(termId, lpA).shares, 1000e18, "A's shares unchanged");
        assertEq(hook.getTerm(termId).totalShares, 1000e18, "only A's shares are left");
        assertEq(_positionLiquidity(termId, TL, TU), 1000e18, "A's liquidity is still in the position");
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0 + f1, 0, "fees accrued since the exercise collected the earlier ones");
        // The underwriter paid the floor price for base worth more at the fair price.
        assertEq(paid, FullMath.mulDiv(baseSold, _floorPriceX96(TL, TU), Q96));
        assertGt(FullMath.mulDiv(baseSold, _baseMarkX96(key), Q96), paid);
        // B is worse off than doing nothing.
        vm.warp(expiry);
        hook.settleTerm(termId);
        assertLt(_valueAt(lpB, fair), bHonest, "the attacker lost");
        // A ends with at least its baseline principal plus fees in each token, and strictly more fees.
        uint256[4] memory a = _withdrawAll(lpA, termId);
        assertGe(a[0] + a[2], honestA[0] + honestA[2], "A: currency0 at least the baseline");
        assertGe(a[1] + a[3], honestA[1] + honestA[3], "A: currency1 at least the baseline");
        assertGt(a[2], honestA[2], "A earned B's fees (0)");
        assertGt(a[3], honestA[3], "A earned B's fees (1)");
    }

    /// @dev `withdraw` by `lp`; returns principal0, principal1, fees0, fees1.
    function _withdrawAll(address lp, uint256 termId) internal returns (uint256[4] memory r) {
        vm.prank(lp);
        (r[0], r[1], r[2], r[3]) = hook.withdraw(termId);
    }

    /// @dev Cap squat (review finding money-1). A squatter fills the liquidity cap at the start of the
    ///      deposit window so that no other LP can join, planning to leave in the last second. Withdrawals in
    ///      the Deposit phase close halfway through the window, so the squatter either stays in the term with
    ///      all its liquidity (and price exposure) through the auction, or leaves while the second half of
    ///      the window is still open to the LPs it kept out.
    function test_attack_capSquat_leavesInTimeOrStays() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.maxLiquidity = 1000e18;
        p.minLiquidity = 100e18;
        uint256 termId = _openWith(p);
        uint40 withdrawEnd = hook.getTerm(termId).withdrawEnd;
        assertEq(withdrawEnd, depositEnd - 30 minutes, "withdrawals close halfway through the window");
        // The squat: lpA and lpB fill the cap; an honest LP is refused.
        _deposit(lpA, termId, 1000e18 - 1);
        _deposit(lpB, termId, 1);
        vm.prank(lpC);
        vm.expectRevert(IFloorRangeHook.LiquidityCapExceeded.selector);
        hook.deposit(termId, 1, type(uint256).max, type(uint256).max);

        // Leaving in the last second is refused, so the squatter is still in the term at depositEnd: the
        // term reaches its auction with the squatter's whole liquidity as the escrow target.
        uint256 snap = vm.snapshotState();
        vm.warp(depositEnd - 1);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.WithdrawalsClosed.selector);
        hook.withdraw(termId);
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
        assertEq(hook.escrowTarget(termId), _expectedEscrow(TL, TU, 1000e18), "the squatter is a real LP");
        vm.revertToState(snap);

        // Leaving at the last allowed second frees the room while half of the window is left: the honest
        // LP fills it, and from then on nobody can leave before the auction.
        vm.warp(withdrawEnd - 1);
        vm.prank(lpA);
        hook.withdraw(termId);
        vm.warp(withdrawEnd);
        _deposit(lpC, termId, 1000e18 - 1);
        assertEq(hook.getTerm(termId).totalShares, 1000e18);
        vm.prank(lpC);
        vm.expectRevert(IFloorRangeHook.WithdrawalsClosed.selector);
        hook.withdraw(termId);
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
    }

    /// @dev Cap squat, the leftover unit (money-1). Before the fix a squatter that left kept one unit in
    ///      the term and underwrote it itself for about one wei of quote, which held the single term slot
    ///      Live until expiry. With a minimum term size the leftover term is Void at depositEnd: it cannot
    ///      be activated, the curator can open the next term at once, and the unit is returned.
    function test_attack_capSquat_leftoverUnitIsVoid() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.maxLiquidity = 1000e18;
        p.minLiquidity = 100e18;
        uint256 termId = _openWith(p);
        _deposit(lpA, termId, 1000e18 - 1);
        _deposit(lpB, termId, 1);
        vm.warp(hook.getTerm(termId).withdrawEnd - 1);
        vm.prank(lpA);
        hook.withdraw(termId);
        vm.warp(depositEnd);
        assertEq(hook.getTerm(termId).totalShares, 1);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        vm.prank(lpB);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Void));
        hook.underwrite(termId, block.timestamp);
        assertEq(_open(), termId + 1, "the term slot is free at once");
        uint256 b0 = _bal(currency0, lpB);
        uint256 b1 = _bal(currency1, lpB);
        (uint256 e0, uint256 e1) = _expectedRemove(TL, TU, 1);
        vm.prank(lpB);
        (uint256 a0, uint256 a1,,) = hook.withdraw(termId);
        assertEq(a0, e0);
        assertEq(a1, e1);
        assertEq(_bal(currency0, lpB) - b0, e0);
        assertEq(_bal(currency1, lpB) - b1, e1);
    }

    /// @dev A party without shares or claims gets nothing from any function, whatever the price.
    function test_attack_strangerTakesNothing() public {
        uint256 termId = _liveTermChecked(1000e18, 0);
        _churn(1);
        _moveBase(-1200);
        uint256 s0 = _bal(currency0, stranger);
        uint256 s1 = _bal(currency1, stranger);
        vm.startPrank(stranger);
        vm.expectRevert(IFloorRangeHook.InsufficientShares.selector);
        hook.exercise(termId, 1, 0);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.withdraw(termId);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.releaseEscrow(termId);
        vm.stopPrank();
        _exerciseChecked(lpA, termId, 1000e18);
        // Below the floor the exercise used the escrow it covered; only the rounding of the target is left,
        // and releasing it (anyone may call) pays the underwriter, never the caller.
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        uint256 rest = t.escrowTotal - t.escrowPaid;
        assertLe(rest, 2);
        assertEq(hook.releasableEscrow(termId), rest);
        if (rest != 0) {
            uint256 uwBefore = _bal(quote, uw1);
            vm.prank(stranger);
            hook.releaseEscrow(termId);
            assertEq(_bal(quote, uw1) - uwBefore, rest);
        }
        vm.prank(stranger);
        hook.settleTerm(termId);
        vm.startPrank(stranger);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(termId);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.withdraw(termId);
        vm.stopPrank();
        assertEq(_bal(currency0, stranger), s0);
        assertEq(_bal(currency1, stranger), s1);
    }

    // ------------------------------------------------------------------------------------------------
    // Reentrancy
    // ------------------------------------------------------------------------------------------------

    /// @dev A second fixture whose quote token calls back into the hook whenever the hook moves it. Every
    ///      nested call to any state-changing function reverts with `Reentrancy`, and the
    ///      outer call completes. Such tokens are a non-goal; this only shows the lock.
    function test_reentrancy_isBlocked() public {
        ReentrantToken rq = new ReentrantToken();
        MockERC20 rb = new MockERC20("Base", "BASE", 18);
        (Currency c0, Currency c1) = address(rq) < address(rb)
            ? (Currency.wrap(address(rq)), Currency.wrap(address(rb)))
            : (Currency.wrap(address(rb)), Currency.wrap(address(rq)));
        FloorRangeHook h = FloorRangeHook(
            _deployHook(
                "FloorRangeHook.sol:FloorRangeHook",
                abi.encode(manager, Currency.wrap(address(rb)), Currency.wrap(address(rq)), FEE, SPACING, curator),
                FLAGS,
                9
            )
        );
        manager.initialize(PoolKey(c0, c1, FEE, SPACING, IHooks(address(h))), SQRT_PRICE_1_1);
        _fund(c0, lpA, FUNDS, address(h));
        _fund(c1, lpA, FUNDS, address(h));
        _fund(c0, uw1, FUNDS, address(h));
        _fund(c1, uw1, FUNDS, address(h));
        rq.setTarget(address(h));

        IFloorRangeHook.TermParams memory p = _defaultParams();
        vm.prank(curator);
        uint256 termId = h.openTerm(p);
        bytes[] memory calls = _nestedCalls(termId, p);

        // deposit: the hook pulls the quote with transferFrom inside its unlock.
        rq.arm(calls);
        vm.prank(lpA);
        h.deposit(termId, 1000e18, type(uint256).max, type(uint256).max);
        _assertAllBlocked(rq, calls.length);

        // underwrite: the hook pulls the escrow.
        vm.warp(p.depositEnd);
        rq.arm(calls);
        vm.prank(uw1);
        h.underwrite(termId, block.timestamp);
        _assertAllBlocked(rq, calls.length);

        // exercise inside the range: the hook pays quote to the LP.
        rq.arm(calls);
        vm.prank(lpA);
        (, uint256 q) = h.exercise(termId, 400e18, 0);
        assertGt(q, 0);
        _assertAllBlocked(rq, calls.length);

        // withdraw after settlement and claim: the hook pays quote.
        vm.warp(p.expiry);
        h.settleTerm(termId);
        rq.arm(calls);
        vm.prank(lpA);
        h.withdraw(termId);
        _assertAllBlocked(rq, calls.length);
        rq.arm(calls);
        vm.prank(uw1);
        h.claim(termId);
        _assertAllBlocked(rq, calls.length);
    }

    /// @dev The hook's liquidity calls cannot run inside someone else's unlock: the PoolManager refuses a
    ///      nested `unlock` with `AlreadyUnlocked`.
    function test_reentrancy_insideAnotherUnlockFails() public {
        NestedUnlocker attacker = new NestedUnlocker(manager, hook);
        _fund(currency0, address(attacker), FUNDS, address(hook));
        _fund(currency1, address(attacker), FUNDS, address(hook));
        attacker.approve(currency0, address(hook));
        attacker.approve(currency1, address(hook));
        uint256 termId = _open();
        attacker.depositNow(termId, 1000e18);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        bytes4 err = IPoolManager.AlreadyUnlocked.selector;
        assertEq(attacker.tryInsideUnlock(abi.encodeCall(IFloorRangeHook.exercise, (termId, 1e18, 0))), err);
        vm.warp(expiry);
        assertEq(attacker.tryInsideUnlock(abi.encodeCall(IFloorRangeHook.settleTerm, (termId))), err);
        assertEq(hook.lpAccount(termId, address(attacker)).shares, 1000e18);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _nestedCalls(uint256 termId, IFloorRangeHook.TermParams memory p) internal pure returns (bytes[] memory c) {
        c = new bytes[](9);
        c[0] = abi.encodeCall(IFloorRangeHook.openTerm, (p));
        c[1] = abi.encodeCall(IFloorRangeHook.deposit, (termId, 1, type(uint256).max, type(uint256).max));
        c[2] = abi.encodeCall(IFloorRangeHook.withdraw, (termId));
        c[3] = abi.encodeCall(IFloorRangeHook.underwrite, (termId, type(uint256).max));
        c[4] = abi.encodeCall(IFloorRangeHook.exercise, (termId, 1, 0));
        c[5] = abi.encodeCall(IFloorRangeHook.releaseEscrow, (termId));
        c[6] = abi.encodeCall(IFloorRangeHook.settleTerm, (termId));
        c[7] = abi.encodeCall(IFloorRangeHook.claim, (termId));
        c[8] = abi.encodeCall(IFloorRangeHook.claimPurchasedBase, (termId));
    }

    function _assertAllBlocked(ReentrantToken rq, uint256 n) internal view {
        assertEq(rq.attempts(), n, "every nested call was attempted");
        for (uint256 i; i < n; i++) {
            assertFalse(rq.succeeded(i), "nested call failed");
            assertEq(rq.result(i), abi.encodeWithSelector(IFloorRangeHook.Reentrancy.selector), "with Reentrancy");
        }
    }

    function _approveRouter(address who) internal {
        vm.startPrank(who);
        MockERC20(Currency.unwrap(currency0)).approve(address(swapRouter), type(uint256).max);
        MockERC20(Currency.unwrap(currency1)).approve(address(swapRouter), type(uint256).max);
        vm.stopPrank();
    }

    /// @dev `baseDown` true: sell base until the price reaches `target` (or the reverse).
    function _swapAs(address who, bool baseDown, uint160 target) internal {
        bool zeroForOne = baseDown == _baseIsCurrency0();
        vm.prank(who);
        swapRouter.swap(
            key,
            SwapParams({zeroForOne: zeroForOne, amountSpecified: -int256(FUNDS / 10), sqrtPriceLimitX96: target}),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ZERO_BYTES
        );
    }

    function _currentSqrt() internal view returns (uint160 s) {
        (s,) = _slot0(key);
    }

    /// @dev Value in quote of `who`'s two balances, with base valued at the pool price `sqrtP`.
    function _valueAt(address who, uint160 sqrtP) internal view returns (uint256) {
        uint256 p = FullMath.mulDiv(sqrtP, sqrtP, Q96);
        uint256 markX96 = _baseIsCurrency0() ? p : FullMath.mulDiv(Q96, Q96, p);
        return _bal(quote, who) + FullMath.mulDiv(_bal(base, who), markX96, Q96);
    }

    /// @dev Value in quote of a term's settled principal, with base valued at `sqrtP`.
    function _settledValueAt(uint256 termId, uint160 sqrtP) internal view returns (uint256) {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        (uint256 b, uint256 q) = _baseQuote(t.settledAmount0, t.settledAmount1);
        uint256 p = FullMath.mulDiv(sqrtP, sqrtP, Q96);
        uint256 markX96 = _baseIsCurrency0() ? p : FullMath.mulDiv(Q96, Q96, p);
        return q + FullMath.mulDiv(b, markX96, Q96);
    }

    /// @dev Hash of everything every party would receive from the settled term, pulled now.
    function _payoutsHash(uint256 termId) internal returns (bytes32) {
        vm.prank(lpA);
        (uint256 a0, uint256 a1, uint256 a2, uint256 a3) = hook.withdraw(termId);
        vm.prank(lpB);
        (uint256 b0, uint256 b1, uint256 b2, uint256 b3) = hook.withdraw(termId);
        vm.prank(uw1);
        (uint256 c0, uint256 c1, uint256 c2, uint256 c3) = hook.claim(termId);
        return keccak256(abi.encode(a0, a1, a2, a3, b0, b1, b2, b3, c0, c1, c2, c3));
    }
}

/// @notice A plain ERC-20 that calls back into a target whenever the target moves it, to test the lock.
contract ReentrantToken is MockERC20 {
    address internal target;
    bytes[] internal pending;
    bool internal armed;
    bool[] internal ok;
    bytes[] internal results;

    /// @notice Deploys an 18-decimal mock token.
    constructor() MockERC20("Quote", "QUOTE", 18) {}

    /// @notice Sets the contract whose transfers trigger the callback.
    function setTarget(address t) external {
        target = t;
    }

    /// @notice Arms the callback with the calls to attempt on the next transfer made by the target.
    function arm(bytes[] memory calls) external {
        delete pending;
        delete ok;
        delete results;
        for (uint256 i; i < calls.length; i++) {
            pending.push(calls[i]);
        }
        armed = true;
    }

    /// @notice Number of nested calls attempted since the last `arm`.
    function attempts() external view returns (uint256) {
        return results.length;
    }

    /// @notice Whether nested call `i` succeeded.
    function succeeded(uint256 i) external view returns (bool) {
        return ok[i];
    }

    /// @notice Return or revert data of nested call `i`.
    function result(uint256 i) external view returns (bytes memory) {
        return results[i];
    }

    /// @notice ERC-20 transfer that first runs the armed nested calls when the target is the sender.
    function transfer(address to, uint256 amount) public override returns (bool) {
        _callback();
        return super.transfer(to, amount);
    }

    /// @notice ERC-20 transferFrom that first runs the armed nested calls when the target is the caller.
    function transferFrom(address from, address to, uint256 amount) public override returns (bool) {
        _callback();
        return super.transferFrom(from, to, amount);
    }

    function _callback() internal {
        if (!armed || msg.sender != target) return;
        armed = false;
        for (uint256 i; i < pending.length; i++) {
            (bool success, bytes memory ret) = target.call(pending[i]);
            ok.push(success);
            results.push(ret);
        }
    }
}

/// @notice An LP contract that tries to call the hook from inside its own PoolManager unlock.
contract NestedUnlocker is IUnlockCallback {
    IPoolManager internal immutable manager;
    FloorRangeHook internal immutable hook;

    /// @notice Binds the helper.
    constructor(IPoolManager manager_, FloorRangeHook hook_) {
        manager = manager_;
        hook = hook_;
    }

    /// @notice Approves `spender` for `token`.
    function approve(Currency token, address spender) external {
        MockERC20(Currency.unwrap(token)).approve(spender, type(uint256).max);
    }

    /// @notice Deposits outside any unlock.
    function depositNow(uint256 termId, uint128 liquidity) external {
        hook.deposit(termId, liquidity, type(uint256).max, type(uint256).max);
    }

    /// @notice Unlocks the PoolManager and calls the hook with `data` from inside; returns the revert selector.
    function tryInsideUnlock(bytes memory data) external returns (bytes4) {
        bytes memory r = manager.unlock(data);
        return abi.decode(r, (bytes4));
    }

    /// @inheritdoc IUnlockCallback
    function unlockCallback(bytes calldata data) external returns (bytes memory) {
        require(msg.sender == address(manager), "manager only");
        (bool success, bytes memory ret) = address(hook).call(data);
        require(!success, "nested call succeeded");
        return abi.encode(bytes4(ret));
    }
}

contract AttacksTest_Base0 is AttacksTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract AttacksTest_Base1 is AttacksTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
