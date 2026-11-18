// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {RangeCallMockBuyer, RangeCallMockVenue} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";
import {ERC20} from "solmate/src/tokens/ERC20.sol";

/// @notice Exercise (E1-E9, E11, E12): cash-only, partial and full purchase at several prices against the
///         closed-form amounts, the guards, the zero-capital callback, re-entry from the callback, and the LP
///         result. Real PoolManager, background option A, both token orders.
abstract contract RangeCallExerciseTest is RangeCallSoldFixture {
    /// @dev Real-number claim `L * (s - sqrt(K1))^2 / s` in quote wei, from the pool's sqrt price; `s` and
    ///      `sqrt(K1)` in the document's orientation (Q96).
    function _claimReal() internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        uint256 sP = _sqrtPrice();
        uint256 sd;
        uint256 sk;
        if (b0) {
            sd = sP;
            sk = sL;
        } else {
            sd = FullMath.mulDiv(Q96, Q96, sP);
            sk = FullMath.mulDiv(Q96, Q96, sU);
        }
        if (sd <= sk) return 0;
        uint256 diff = sd - sk;
        return FullMath.mulDiv(FullMath.mulDiv(liq, diff, Q96), diff, sd);
    }

    // ------------------------------------------------------------------------------------------------
    // E1, E2, E3: amounts at several prices
    // ------------------------------------------------------------------------------------------------

    /// E1 (I8, I9, I10): a cash-only exercise at five prices inside the range pays exactly the closed-form
    /// claim `min(cap, y - strikeQuote(base0 - x))` (recomputed from v4-core), which also matches the
    /// real-number claim `L (s - sqrt K1)^2 / s` within `2u + 4`; the holder gets no base; the LPs keep the
    /// rest; conservation is exact; claims equal the ledger.
    function test_I10_cashOnly_atSeveralPricesInsideTheRange() public {
        int24[5] memory ticks = [int24(210), 300, 400, 550, 680];
        uint256 u = _u(lo, hi);
        uint256 lastClaim;
        for (uint256 i; i < ticks.length; ++i) {
            uint256 snap = vm.snapshotState();
            _toInside(ticks[i]);
            Ex memory e = _expectExercise(id, 0);
            assertGt(e.claim, 0, "a real claim");
            assertLt(e.x, e.base0, "part of the range sold");
            assertGt(e.x, 0, "part of the range left");
            assertApproxEqAbs(e.claim, _claimReal(), 2 * u + 4, "closed form, real numbers");
            assertGt(e.claim, lastClaim, "claim grows with the price");
            lastClaim = e.claim;
            uint256 qBefore = _erc20(quoteC, holder);
            uint256 bBefore = _erc20(base, holder);

            vm.expectEmit(true, true, false, true, address(hook));
            emit IRangeCall.Exercised(id, holder, 0, 0, e.claim, e.sP);
            (uint256 bought, uint256 paid, uint256 c) = _exerciseAs(holder, 0);
            assertEq(bought, 0, "cash only");
            assertEq(paid, 0, "no strike");
            assertEq(c, e.claim, "claim returned");
            assertEq(_erc20(quoteC, holder) - qBefore, e.claim, "holder receives exactly the claim");
            assertEq(_erc20(base, holder), bBefore, "no base");
            _assertExercised(id, e);
            assertEq(hook.harnessSeries(id).unpaidBase, e.lpBase, "ledger base");
            assertEq(hook.harnessSeries(id).unpaidQuote, e.lpQuote + premium, "ledger quote: pot + premium");
            _assertCustody(id);
            vm.revertToState(snap);
        }
    }

    /// E2 (I9, I10): partial (a third of `x`) and full (`type(uint128).max`) purchases at three prices: the
    /// holder's balances change by exactly `+baseBought` base and `claim - strikePaid` quote.
    function test_I10_partialAndFullPurchase_atSeveralPrices() public {
        int24[3] memory ticks = [int24(300), 445, 600];
        for (uint256 i; i < ticks.length; ++i) {
            for (uint256 full; full < 2; ++full) {
                uint256 snap = vm.snapshotState();
                _toInside(ticks[i]);
                (uint256 x,) = _principal(lo, hi, liq);
                uint128 ask = full == 1 ? type(uint128).max : uint128(x / 3);
                Ex memory e = _expectExercise(id, ask);
                assertEq(e.baseBought, full == 1 ? e.x : e.x / 3, "amount bought");
                assertGt(e.strikePaid, e.claim, "a payment is owed");
                int256 qBefore = int256(_erc20(quoteC, holder));
                uint256 bBefore = _erc20(base, holder);
                (uint256 bought, uint256 paid, uint256 c) = _exerciseAs(holder, ask);
                assertEq(bought, e.baseBought, "baseBought");
                assertEq(paid, e.strikePaid, "strikePaid");
                assertEq(c, e.claim, "claim");
                assertEq(_erc20(base, holder) - bBefore, e.baseBought, "I10 base delivered");
                assertEq(
                    int256(_erc20(quoteC, holder)) - qBefore,
                    int256(e.claim) - int256(e.strikePaid),
                    "I10 quote: claim - strike"
                );
                _assertExercised(id, e);
                _assertCustody(id);
                vm.revertToState(snap);
            }
        }
    }

    /// E3 (I10): a purchase below the strike delivers the base for exactly `strikeQuote(n)`; the claim is 0.
    function test_I10_purchaseBelowTheStrike() public {
        _swapToDocTick(100);
        assertFalse(_entered(_tick(), lo, hi), "below the strike");
        Ex memory e = _expectExercise(id, 100e18);
        assertEq(e.x, e.base0, "nothing sold");
        assertEq(e.claim, 0, "no claim below the strike");
        uint256 qBefore = _erc20(quoteC, holder);
        (uint256 bought, uint256 paid, uint256 c) = _exerciseAs(holder, 100e18);
        assertEq(bought, 100e18, "bought");
        assertEq(paid, _strikeQuote(lo, hi, 100e18), "strikeQuote(n)");
        assertEq(c, 0, "claim");
        assertEq(qBefore - _erc20(quoteC, holder), paid, "paid exactly the strike");
        assertEq(_erc20(base, holder), 100e18, "base delivered");
        _assertExercised(id, e);
        assertEq(hook.receipt(id).lpBase, e.base0 - 100e18, "the LPs keep the unsold base");
        _assertCustody(id);
    }

    // ------------------------------------------------------------------------------------------------
    // E4, E5: guards and quote
    // ------------------------------------------------------------------------------------------------

    /// E4 (I10, I11): `ClaimBelowMin`, `StrikeAboveMax`, `NotHolder`, `NothingToExercise`, all bare and all
    /// leaving the right live; `baseToBuy = x + 1` buys exactly `x`.
    function test_I10_guards() public {
        _toInside(400);
        Ex memory e = _expectExercise(id, type(uint128).max);
        assertGt(e.claim, 0);
        vm.startPrank(holder);
        vm.expectRevert(IRangeCall.ClaimBelowMin.selector);
        hook.exercise(id, type(uint128).max, e.claim + 1, type(uint256).max, "");
        vm.expectRevert(IRangeCall.StrikeAboveMax.selector);
        hook.exercise(id, type(uint128).max, 0, e.strikePaid - 1, "");
        vm.stopPrank();
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        assertEq(hook.balanceOf(holder, id), 1, "right still owned");

        uint256 snap = vm.snapshotState();
        _swapToDocTick(100);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NothingToExercise.selector);
        hook.exercise(id, 0, 0, 0, "");
        vm.revertToState(snap);

        // Exactly at the guards: passes.
        (uint256 x,) = _principal(lo, hi, liq);
        vm.prank(holder);
        (uint256 bought, uint256 paid, uint256 c) = hook.exercise(id, uint128(x + 1), e.claim, e.strikePaid, "");
        assertEq(bought, x, "x + 1 buys exactly x");
        assertEq(paid, e.strikePaid, "strike");
        assertEq(c, e.claim, "claim");
        _assertExercised(id, e);
    }

    /// E5 (I10): `quote()` immediately before an exercise equals the amounts of the exercise.
    function test_I10_quoteEqualsTheExercise() public {
        _toInside(450);
        (uint256 price, uint256 claimNow, uint256 baseNow, uint256 strikeForAll,) = hook.quote(id);
        assertEq(price, 0, "no auction price for a live series");
        assertGt(claimNow, 0);
        assertGt(baseNow, 0);
        (uint256 bought, uint256 paid, uint256 c) = _exerciseAs(holder, type(uint128).max);
        assertEq(bought, baseNow, "baseNow");
        assertEq(paid, strikeForAll, "strikeForAll");
        assertEq(c, claimNow, "claimNow");
        (, claimNow, baseNow, strikeForAll,) = hook.quote(id);
        assertEq(claimNow + baseNow + strikeForAll, 0, "nothing left to quote");
    }

    // ------------------------------------------------------------------------------------------------
    // E6-E9: the callback
    // ------------------------------------------------------------------------------------------------

    /// E6 (I19, I3): a holder contract with zero balance of both tokens buys the whole range at K1, sells the
    /// delivered base to an outside venue inside `onExercise`, pays the strike from the proceeds and keeps a
    /// profit. The hook holds no ERC-20.
    function test_I19_zeroCapital_sellsToAVenue() public {
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        RangeCallMockVenue venue = new RangeCallMockVenue(
            ERC20(Currency.unwrap(base)), ERC20(Currency.unwrap(quoteC)), 1.04e18
        );
        MockERC20(Currency.unwrap(quoteC)).mint(address(venue), 1e30);
        buyer.setVenue(venue);
        assertEq(_erc20(base, address(buyer)) + _erc20(quoteC, address(buyer)), 0, "zero balance of both tokens");

        Ex memory e = _expectExercise(id, type(uint128).max);
        uint256 owed = e.strikePaid - e.claim;
        assertGt(owed, 0, "a payment is owed");
        (uint256 bought, uint256 paid, uint256 c) = buyer.exercise(
            id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SellVenue, 0)
        );
        assertEq(bought, e.baseBought);
        assertEq(paid, e.strikePaid);
        assertEq(c, e.claim);
        assertEq(buyer.calls(), 1, "callback ran once");
        assertEq(buyer.seenBaseBought(), e.baseBought, "callback: baseBought");
        assertEq(buyer.seenOwed(), owed, "callback: owed");
        assertEq(buyer.seenClaim(), e.claim, "callback: claim");
        assertEq(buyer.baseAtCallback(), e.baseBought, "base delivered before payment");
        assertEq(buyer.quoteAtCallback(), 0, "no quote before the sale");
        uint256 proceeds = buyer.saleProceeds();
        assertEq(proceeds, e.baseBought * 1.04e18 / 1e18, "venue paid");
        assertGt(proceeds, owed, "the sale clears the payment");
        assertEq(_erc20(quoteC, address(buyer)), proceeds - owed, "profit kept");
        assertEq(_erc20(base, address(buyer)), 0, "all base sold");
        _assertExercised(id, e);
        _assertCustody(id);
    }

    /// E7 (I19, I4): the same holder sells the delivered base into this pool inside `onExercise` (its swap
    /// reaches `afterSwap`). Inside the callback the hook's quote delta is `-owed` before and after the swap;
    /// after `exercise` returns it is zero.
    function test_I19_I4_zeroCapital_sellsIntoThePool() public {
        _toInside(400);
        int24 tickBefore = _tick();
        RangeCallMockBuyer buyer = _buyer();
        assertEq(_erc20(base, address(buyer)) + _erc20(quoteC, address(buyer)), 0, "zero balance of both tokens");
        Ex memory e = _expectExercise(id, type(uint128).max);
        uint256 owed = e.strikePaid - e.claim;
        assertGt(owed, 0, "a payment is owed");

        buyer.exercise(id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SellPool, 0));
        assertGt(buyer.saleProceeds(), owed, "the pool sale clears the payment");
        assertEq(buyer.hookQuoteDeltaBefore(), -int256(owed), "I4: -owed before the nested swap");
        assertEq(buyer.hookQuoteDeltaAfter(), -int256(owed), "I4: -owed after the nested swap (unchanged)");
        assertEq(_erc20(quoteC, address(buyer)), buyer.saleProceeds() - owed, "profit kept");
        assertEq(_erc20(base, address(buyer)), 0, "all base sold");
        assertTrue(b0 ? _tick() < tickBefore : _tick() > tickBefore, "the sale moved the pool price down");
        _assertExercised(id, e);
        _assertCustody(id);
    }

    /// E8 (I6, I4, I24): the callback's swap crosses the cap tick of a second live series, which is latched
    /// inside the exercise; the hook's quote delta is `-owed` before and after that nested swap. Each series'
    /// ledger holds exactly its own amounts: the exercised series its two pots and its premium, the latched
    /// series its full-range quote (claim included), its fees and its premium.
    function test_I6_I4_I24_callbackSwapLatchesASecondSeries() public {
        (int24 lo2, int24 hi2) = _range(300, 800);
        (uint40 s2,,) = _schedule();
        vm.prank(curator);
        uint256 id2 = hook.openSeries(lo2, hi2, s2, s2 + 1 hours, s2 + 2 days, RESERVE_BPS, MAX_BASE);
        _deposit(lpC, id2, _liquidityFor(lo2, hi2, 1500e18));
        vm.warp(s2 + 30 minutes);
        uint256 premium2 = _bid(bidder, id2, stranger);
        uint128 liq2 = hook.receipt(id2).liquidity;
        _toInside(400);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Live), "second series live");
        assertEq(hook.harnessSeries(id).unpaidQuote, premium, "ledger 1 before: premium");
        assertEq(hook.harnessSeries(id2).unpaidQuote, premium2, "ledger 2 before: premium");

        RangeCallMockBuyer buyer = _buyer();
        MockERC20(Currency.unwrap(quoteC)).mint(address(buyer), 1e30);
        Ex memory e = _expectExercise(id, type(uint128).max);
        uint256 owed = e.strikePaid - e.claim;
        uint160 target = TickMath.getSqrtPriceAtTick(_poolTick(850));
        buyer.exercise(
            id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.BuyUp, uint256(target))
        );
        assertTrue(_filled(_tick(), lo2, hi2), "the nested swap crossed the second cap");
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.KnockedOut), "second series latched inside the exercise");
        assertGt(hook.receipt(id2).claimFunded, 0, "its claim was set aside");
        assertEq(buyer.hookQuoteDeltaBefore(), -int256(owed), "I4: -owed before");
        assertEq(buyer.hookQuoteDeltaAfter(), -int256(owed), "I4: -owed after the latch");
        (uint256 a, uint256 b) = hook.activeSeries();
        assertEq(a + b, 0, "both entries released");
        _assertExercised(id, e);

        _assertNestedLedgers(id2, lo2, hi2, liq2, premium2, e);

        // Each ledger pays its own holder and LPs, to the end.
        vm.prank(stranger);
        assertEq(hook.claim(id2), hook.receipt(id2).claimFunded, "claim of series 2");
        vm.prank(lpC);
        hook.redeem(id2);
        vm.prank(lpA);
        hook.redeem(id);
        vm.prank(lpB);
        hook.redeem(id);
        assertLe(hook.harnessSeries(id2).unpaidQuote, 1, "series 2 dust");
        assertLe(hook.harnessSeries(id).unpaidQuote, 2, "series 1 dust");
        _assertCustody(id2);
    }

    /// @dev I24 after E8: per series, the exercised series holds its pots and its unclaimed premium only;
    ///      the latched series its full-range quote, its fees and its premium.
    function _assertNestedLedgers(uint256 id2, int24 lo2, int24 hi2, uint128 liq2, uint256 premium2, Ex memory e)
        internal
        view
    {
        RangeCallHook.Series memory r1 = hook.harnessSeries(id);
        assertEq(r1.unpaidBase, e.lpBase, "I24 series 1 base: lpBase");
        assertEq(r1.unpaidQuote, e.lpQuote + premium, "I24 series 1 quote: lpQuote + premium");
        // The latched series: x = 0, y the full-range amount, claim = min(cap, y - notional), every swap bought
        // base so its fees are quote only.
        RangeCallHook.Series memory r2 = hook.harnessSeries(id2);
        uint256 y2 = _fullY(lo2, hi2, liq2);
        uint256 cap2 = _capQuote(lo2, hi2, r2.base0);
        uint256 raw2 = y2 - r2.notionalQuote;
        assertEq(r2.claimFunded, raw2 < cap2 ? raw2 : cap2, "I7 claim of series 2");
        assertEq(r2.feeBase, 0, "series 2: no base fees");
        assertGt(r2.feeQuote, 0, "series 2: quote fees");
        assertEq(r2.lpBase, 0, "series 2: lpBase");
        assertEq(r2.lpQuote, y2 + r2.feeQuote - r2.claimFunded, "series 2: lpQuote");
        assertEq(r2.unpaidBase, 0, "I24 series 2 base");
        assertEq(r2.unpaidQuote, y2 + r2.feeQuote + premium2, "I24 series 2 quote: y + fees + premium");
        _assertCustody(id2);
    }

    /// I4: the swap inside `onExercise` only flags a pre-sale series `Entered` (its strike lies below the
    /// target, it is not sold): the hook's quote delta is `-owed` before and after that swap.
    function test_I4_callbackSwapFlagsEntered_deltaUnchanged() public {
        (int24 lo2, int24 hi2) = _range(700, 1200);
        (uint40 s2,,) = _schedule();
        vm.prank(curator);
        uint256 id2 = hook.openSeries(lo2, hi2, s2, s2 + 1 hours, s2 + 2 days, RESERVE_BPS, MAX_BASE);
        _deposit(lpC, id2, _liquidityFor(lo2, hi2, 1500e18));
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        MockERC20(Currency.unwrap(quoteC)).mint(address(buyer), 1e30);
        Ex memory e = _expectExercise(id, type(uint128).max);
        uint256 owed = e.strikePaid - e.claim;
        assertGt(owed, 0, "a payment is owed");
        buyer.exercise(
            id,
            type(uint128).max,
            0,
            type(uint256).max,
            abi.encode(RangeCallMockBuyer.Mode.BuyUp, uint256(TickMath.getSqrtPriceAtTick(_poolTick(900))))
        );
        assertEq(hook.harnessWatch().mode1, 2, "series 2 Entered by the nested swap");
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Void), "series 2 void");
        assertEq(buyer.hookQuoteDeltaBefore(), -int256(owed), "I4: -owed before");
        assertEq(buyer.hookQuoteDeltaAfter(), -int256(owed), "I4: -owed after the Entered flag");
        _assertExercised(id, e);
        _assertCustody(id2);
    }

    /// I19: a callback that leaves its own PoolManager delta open (it swaps and never settles) makes the
    /// whole exercise revert with `CurrencyNotSettled`; the series, the right, the position and the balances
    /// are unchanged.
    function test_I19_callbackLeavesItsDeltaOpen_revertsEverything() public {
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        MockERC20(Currency.unwrap(quoteC)).mint(address(buyer), 1e30);
        uint256[4] memory before =
            [_claims(base), _claims(quoteC), _erc20(quoteC, address(buyer)), _erc20(base, address(manager))];
        RangeCallHook.Series memory s0 = hook.harnessSeries(id);
        uint256 w0 = hook.harnessWatchWord();
        vm.expectRevert(IPoolManager.CurrencyNotSettled.selector);
        buyer.exercise(
            id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SwapNoSettle, 1e18)
        );
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        assertEq(hook.balanceOf(address(buyer), id), 1, "right still owned");
        assertEq(_positionLiquidity(id), liq, "position intact");
        assertEq(abi.encode(hook.harnessSeries(id)), abi.encode(s0), "series unchanged");
        assertEq(hook.harnessWatchWord(), w0, "watch unchanged");
        assertEq(_claims(base), before[0]);
        assertEq(_claims(quoteC), before[1]);
        assertEq(_erc20(quoteC, address(buyer)), before[2]);
        assertEq(_erc20(base, address(manager)), before[3]);
    }

    /// E9 (I19): a callback that does not pay reverts the whole call: the right, the position, the ledgers
    /// and every balance are unchanged.
    function test_I19_callbackThatDoesNotPay_revertsEverything() public {
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        uint256[6] memory before = [
            _claims(base),
            _claims(quoteC),
            _erc20(base, address(buyer)),
            _erc20(quoteC, address(buyer)),
            _erc20(base, address(manager)),
            _erc20(quoteC, address(manager))
        ];
        Ex memory e = _expectExercise(id, type(uint128).max);
        assertGt(e.strikePaid, e.claim, "a payment is owed");
        vm.expectRevert(bytes("TRANSFER_FROM_FAILED"));
        buyer.exercise(id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.Refuse, 0));
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        assertEq(hook.balanceOf(address(buyer), id), 1, "right still owned");
        assertEq(_positionLiquidity(id), liq, "position intact");
        assertEq(uint8(_status(id)), uint8(IRangeCall.Status.Live), "status");
        (uint256 id0, uint256 id1) = hook.activeSeries();
        assertTrue(id0 == id || id1 == id, "watch entry kept");
        assertEq(_claims(base), before[0]);
        assertEq(_claims(quoteC), before[1]);
        assertEq(_erc20(base, address(buyer)), before[2]);
        assertEq(_erc20(quoteC, address(buyer)), before[3]);
        assertEq(_erc20(base, address(manager)), before[4]);
        assertEq(_erc20(quoteC, address(manager)), before[5]);
        assertEq(hook.receipt(id).claimFunded + hook.receipt(id).lpQuote, 0, "nothing written");
    }

    /// Re-entry from inside `onExercise` fails: every state-changing function of the hook reverts with
    /// `Reentrancy` (bubbled up bare through the hook's unlock), and a nested `unlock` reverts with the
    /// PoolManager's `AlreadyUnlocked`. Afterwards the right is still live and a normal exercise works.
    function test_reentrancyFromTheCallback_fails() public {
        _toInside(400);
        RangeCallMockBuyer buyer = _buyer();
        MockERC20(Currency.unwrap(quoteC)).mint(address(buyer), 1e30);
        for (uint256 t; t <= uint256(RangeCallMockBuyer.Target.Unlock); ++t) {
            bytes memory err = t == uint256(RangeCallMockBuyer.Target.Unlock)
                ? abi.encodeWithSelector(IPoolManager.AlreadyUnlocked.selector)
                : abi.encodeWithSelector(IRangeCall.Reentrancy.selector);
            vm.expectRevert(err);
            buyer.exercise(
                id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.Reenter, (t << 128) | id)
            );
            assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live after the failed re-entry");
        }
        Ex memory e = _expectExercise(id, type(uint128).max);
        buyer.approveQuote(type(uint256).max);
        buyer.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        _assertExercised(id, e);
    }

    // ------------------------------------------------------------------------------------------------
    // LP result
    // ------------------------------------------------------------------------------------------------

    /// I9, I17: with fees in both currencies and a partial purchase, each LP ends with exactly
    /// `floor((strikeQuote(sold) + strikeQuote(baseBought) + feeQuote) * s / L)` quote — K1 per token delivered
    /// to swappers and to the holder — plus `floor((x - baseBought + feeBase) * s / L)` base — its unsold
    /// tokens and base fees — plus `floor(premium * s / L)`.
    function test_I9_lpEndsWithK1PerTokenDelivered_plusUnsold_plusPremium_plusFees() public {
        // Swaps in both directions inside the range, so fees accrue in both currencies.
        _swapToDocTick(520);
        _swapToDocTick(320);
        _toInside(450);
        Ex memory e = _expectExercise(id, 0);
        (uint128 shareA, uint128 shareB) = (liqA, liqB);
        uint128 halfX = uint128(e.x / 2);
        e = _expectExercise(id, halfX);
        assertGt(e.feeBase, 0, "base fees");
        assertGt(e.feeQuote, 0, "quote fees");
        assertGt(e.sold, 0, "tokens delivered to swappers");
        uint256 strikeOfSold = _strikeQuote(lo, hi, e.sold);
        assertEq(e.claim, e.y - strikeOfSold, "uncapped claim: the LPs keep exactly K1 per sold token");
        _exerciseAs(holder, halfX);
        _assertExercised(id, e);

        uint256 quotePot = strikeOfSold + _strikeQuote(lo, hi, halfX) + e.feeQuote;
        uint256 basePot = e.x - halfX + e.feeBase;
        assertEq(hook.receipt(id).lpQuote, quotePot, "quote pot: K1 per delivered token + quote fees");
        assertEq(hook.receipt(id).lpBase, basePot, "base pot: unsold tokens + base fees");
        _redeemAndCheck(lpA, shareA, basePot, quotePot);
        _redeemAndCheck(lpB, shareB, basePot, quotePot);
        // Dust only.
        assertLe(hook.harnessSeries(id).unpaidBase, 2, "base dust");
        assertLe(hook.harnessSeries(id).unpaidQuote, 4, "quote dust");
        _assertCustody(id);
    }

    function _redeemAndCheck(address lp, uint128 share, uint256 basePot, uint256 quotePot) internal {
        uint256 bBefore = _erc20(base, lp);
        uint256 qBefore = _erc20(quoteC, lp);
        vm.prank(lp);
        hook.redeem(id);
        assertEq(_erc20(base, lp) - bBefore, FullMath.mulDiv(basePot, share, liq), "LP base");
        assertEq(
            _erc20(quoteC, lp) - qBefore,
            FullMath.mulDiv(quotePot, share, liq) + FullMath.mulDiv(premium, share, liq),
            "LP quote: K1 x delivered + fees + premium"
        );
    }

    /// Gas of the stage 3 entry points, logged with `-vv` (each from the same state, snapshot and replay):
    /// cash-only, full purchase paid from the balance, full purchase through the callback selling into the
    /// pool; and the LP redemption afterwards.
    function test_gas_exercise() public {
        _toInside(400);
        uint256 snap = vm.snapshotState();
        vm.prank(holder);
        uint256 g = gasleft();
        hook.exercise(id, 0, 0, 0, "");
        console2.log("gas, exercise cash-only:", g - gasleft());
        vm.revertToState(snap);
        vm.prank(holder);
        g = gasleft();
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        console2.log("gas, exercise full purchase paid from balance:", g - gasleft());
        vm.prank(lpA);
        g = gasleft();
        hook.redeem(id);
        console2.log("gas, redeem after the exercise (premium included):", g - gasleft());
        vm.revertToState(snap);
        RangeCallMockBuyer buyer = _buyer();
        g = gasleft();
        buyer.exercise(id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SellPool, 0));
        console2.log("gas, exercise full purchase via callback selling into the pool:", g - gasleft());
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Exercised));
    }

    // ------------------------------------------------------------------------------------------------
    // E11, E12: pushes before an exercise (I26)
    // ------------------------------------------------------------------------------------------------

    /// E11 (I26, known limit 1): the pool is pushed under the strike before a cash-only exercise whose
    /// `minClaim` came from `quote()`; it reverts and the right stays live. The push-proof call
    /// `exercise(id, max, 0, notionalQuote, "")`, paid from the holder's own balance, then buys all `base0`.
    function test_I26_pushUnderTheStrike_thenThePushProofCall() public {
        _toInside(400);
        (, uint256 claimNow,,,) = hook.quote(id);
        assertGt(claimNow, 0);
        _swapToDocTick(100);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.ClaimBelowMin.selector);
        hook.exercise(id, 0, claimNow, 0, "");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "right still live");

        uint256 notional = hook.receipt(id).notionalQuote;
        Ex memory e = _expectExercise(id, type(uint128).max);
        vm.prank(holder);
        (uint256 bought, uint256 paid, uint256 c) = hook.exercise(id, type(uint128).max, 0, notional, "");
        assertEq(bought, e.base0, "all base0");
        assertEq(paid, notional, "strike = notional");
        assertEq(c, 0, "no claim under the strike");
        _assertExercised(id, e);
    }

    /// E12 (I26, known limit 1): with the price at +400 the holder reads `quote()`; a stranger then trades.
    /// One tick down (base sold into the pool): the call with `maxStrike = strikeForAll` reverts with
    /// `StrikeAboveMax` and the one with `minClaim = claimNow` with `ClaimBelowMin`. In every run (one tick
    /// down, one tick up, and the smallest exact-input trade that changes `baseNow` in each direction) the
    /// push-proof call succeeds and buys exactly the new `x`.
    function test_I26_smallTradesBreakQuoteCopiedGuards_notThePushProofCall() public {
        _toInside(400);
        (, uint256 claimNow, uint256 baseNow, uint256 strikeForAll,) = hook.quote(id);
        uint256 notional = hook.receipt(id).notionalQuote;

        // One tick down: base sold into the pool.
        uint256 snap = vm.snapshotState();
        _swapToDocTick(399);
        (, uint256 claim1, uint256 base1,,) = hook.quote(id);
        assertGt(base1, baseNow, "x grew");
        assertLt(claim1, claimNow, "claim fell");
        vm.startPrank(holder);
        vm.expectRevert(IRangeCall.StrikeAboveMax.selector);
        hook.exercise(id, type(uint128).max, 0, strikeForAll, "");
        vm.expectRevert(IRangeCall.ClaimBelowMin.selector);
        hook.exercise(id, 0, claimNow, 0, "");
        vm.stopPrank();
        _pushProof(notional, base1);
        vm.revertToState(snap);

        // One tick up: base bought from the pool.
        snap = vm.snapshotState();
        _swapToDocTick(401);
        (,, base1,,) = hook.quote(id);
        assertLt(base1, baseNow, "x shrank");
        _pushProof(notional, base1);
        vm.revertToState(snap);

        // The smallest exact-input trade (a power of ten) that changes baseNow, in each direction.
        for (uint256 dir; dir < 2; ++dir) {
            bool zeroForOne = dir == 0 ? b0 : !b0; // dir 0 sells base, dir 1 buys base
            uint256 found;
            for (uint256 k; k <= 18 && found == 0; ++k) {
                snap = vm.snapshotState();
                _swap(key, zeroForOne, -int256(10 ** k), zeroForOne ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT);
                (,, base1,,) = hook.quote(id);
                if (base1 != baseNow) {
                    found = 10 ** k;
                    _pushProof(notional, base1);
                }
                vm.revertToState(snap);
            }
            assertGt(found, 0, "a trade that changes baseNow");
        }
    }

    /// I26, fuzzed: a stranger's swap of any direction and size that leaves the cap uncrossed (exact input or
    /// exact output, to any price from 500 ticks under the strike to one unit short of the cap, the strike
    /// price and the last prices before the cap included) never makes the push-proof call revert; it buys
    /// exactly the new `x` at `strikeQuote(x)` and pays the claim.
    function testFuzz_I26_pushProofCall_afterAnyStrangerSwap(uint256 seed, bool exactOut) public {
        _toInside(400);
        uint160 target;
        uint256 pick = seed % 5;
        // Pool prices of the strike edge and of the last prices short of the cap, per token order. A swap that
        // ends exactly on the cap tick's price crosses it in both orders (test L2), so the closest uncrossed
        // price is one unit inside the range.
        uint160 strikeEdge = TickMath.getSqrtPriceAtTick(b0 ? lo : hi);
        uint160 capEdge = TickMath.getSqrtPriceAtTick(b0 ? hi : lo);
        if (pick == 0) target = strikeEdge;
        else if (pick == 1) target = b0 ? capEdge - 1 : capEdge + 1;
        else if (pick == 2) target = b0 ? capEdge - 2 : capEdge + 2;
        else {
            int24 doc = int24(int256(bound(seed >> 8, 0, uint256(int256(CAP - STRIKE + 500 - 1))))) + STRIKE - 500;
            target = TickMath.getSqrtPriceAtTick(_poolTick(doc));
        }
        uint160 now_ = _sqrtPrice();
        if (target != now_) _swap(key, target < now_, exactOut ? int256(1e30) : -1e30, target);
        assertEq(_sqrtPrice(), target, "the swap reached its price");
        assertFalse(_filled(_tick(), lo, hi), "the cap is not crossed");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        Ex memory e = _expectExercise(id, type(uint128).max);
        assertGt(e.x + e.claim, 0, "something to exercise");
        uint256 notional = hook.receipt(id).notionalQuote;
        uint256 q0 = _erc20(quoteC, holder);
        vm.prank(holder);
        (uint256 bought, uint256 paid, uint256 c) = hook.exercise(id, type(uint128).max, 0, notional, "");
        assertEq(bought, e.x, "buys exactly x");
        assertEq(paid, _strikeQuote(lo, hi, e.x), "at K1");
        assertEq(c, e.claim, "claim");
        assertEq(int256(_erc20(quoteC, holder)) - int256(q0), int256(c) - int256(paid), "holder quote");
        _assertExercised(id, e);
    }

    function _pushProof(uint256 notional, uint256 expectedX) internal {
        Ex memory e = _expectExercise(id, type(uint128).max);
        assertEq(e.x, expectedX, "x as quoted");
        vm.prank(holder);
        (uint256 bought, uint256 paid, uint256 c) = hook.exercise(id, type(uint128).max, 0, notional, "");
        assertEq(bought, expectedX, "buys exactly the new x");
        assertEq(paid, _strikeQuote(lo, hi, expectedX), "at K1");
        assertEq(c, e.claim, "claim");
        assertLe(paid, notional, "within the push-proof maxStrike");
    }
}

contract RangeCallExerciseBase0Test is RangeCallExerciseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallExerciseBase1Test is RangeCallExerciseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
