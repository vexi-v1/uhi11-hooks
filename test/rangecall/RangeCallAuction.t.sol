// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallDipBidder} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice The falling-price auction (§6.6), the bid checks of §5.2 in order, the stale-auction rule (D9),
///         the distance rule (D7), the minimum lot, and the unsold series (U1-U8 of the test plan).
abstract contract RangeCallAuctionTest is RangeCallFixture {
    using StateLibrary for IPoolManager;

    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    uint128 internal liq;
    uint128 internal liqA;
    uint128 internal liqB;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;

    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");
    address internal stranger = makeAddr("stranger");

    /// Background option A, the default series, two LPs (three quarters and one quarter of 1,000 tokens).
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        liqA = liq * 3 / 4;
        liqB = liq - liqA;
        _deposit(lpA, id, liqA);
        _deposit(lpB, id, liqB);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _price() internal view returns (uint256 p) {
        (p,,,,) = hook.quote(id);
    }

    /// @dev Distance `d` of §4.1 between the pool tick and the strike edge of the default range.
    function _distanceNow() internal view returns (int256) {
        int24 t = _tick();
        return b0 ? int256(lo) - int256(t) : int256(t) - int256(hi);
    }

    /// @dev Asserts what `quote()` reports for an untouched series before or at a sale (U7, I14).
    function _assertUntouchedQuote(Terms memory t) internal view {
        (, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched) = hook.quote(id);
        assertEq(claimNow, 0, "claimNow 0");
        assertEq(baseNow, t.base0, "baseNow == base0");
        assertEq(strikeForAll, t.notional, "strikeForAll == notional");
        assertTrue(untouched, "untouched");
    }

    /// @dev Bids for the default series as `bidder` (right to `holder`) with `maxPrice` equal to the price,
    ///      and checks every effect of T6 to the wei.
    function _checkedBid(Terms memory t) internal returns (uint256 price) {
        uint256 expected = _priceAt(t, start, end, block.timestamp);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "in auction");
        assertEq(_price(), expected, "quote price");
        _assertUntouchedQuote(t);
        _prepareBidder(bidder);
        uint256 balBefore = _erc20(quoteC, bidder);
        uint256 pmBefore = _erc20(quoteC, address(manager));

        vm.recordLogs();
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Transfer(bidder, address(0), holder, id, 1);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Sold(id, bidder, holder, expected, t.base0, t.notional);
        vm.prank(bidder);
        price = hook.bid(id, expected, holder);
        Tally memory r = _tally(address(hook), vm.getRecordedLogs());

        assertEq(price, expected, "price returned");
        assertEq(balBefore - _erc20(quoteC, bidder), expected, "bidder paid exactly the price");
        assertEq(_erc20(quoteC, address(manager)) - pmBefore, expected, "PoolManager received it");
        assertEq(_claims(quoteC), expected, "premium held as quote claims");
        assertEq(_claims(base), 0, "no base claims");
        assertEq(_erc20(currency0, address(hook)) + _erc20(currency1, address(hook)), 0, "hook holds no ERC-20");

        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Live), "status Live");
        assertEq(s.premium, expected, "premium");
        assertEq(s.base0, t.base0, "base0");
        assertEq(s.notionalQuote, t.notional, "notional");
        assertEq(s.unpaidQuote, expected, "unpaidQuote");
        assertEq(s.unpaidBase, 0, "unpaidBase");
        assertEq(s.liquidity, liq, "liquidity frozen");
        assertEq(_positionLiquidity(id), liq, "position stays in the pool");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "phase Live");
        assertEq(hook.balanceOf(holder, id), 1, "right minted to `to`");
        assertEq(hook.balanceOf(bidder, id), 0, "not to the bidder");

        assertEq(r.sold, 1, "record sold");
        assertEq(r.cumNotionalQuote, t.notional, "record notional");
        assertEq(r.cumPremium, expected, "record premium");

        // The watch entry now guards the cap tick until expiry.
        RangeCallHook.Watch memory w = hook.harnessWatch();
        assertEq(w.id0, id, "entry");
        assertEq(w.mode0, 3, "mode Live");
        assertEq(w.tick0, b0 ? hi : lo, "cap tick");
        assertEq(w.expiry0, expiry, "expiry");
        // U7 still holds after the sale.
        _assertUntouchedQuote(t);
    }

    // ------------------------------------------------------------------------------------------------
    // U1: the price schedule
    // ------------------------------------------------------------------------------------------------

    /// The auction price at the start, in the middle (four interior times) and one second before the end
    /// equals §6.6; it never rises, never leaves [R, S], and is 0 outside the window.
    function test_I15_priceSchedule_startMiddleEnd() public {
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        assertGt(t.reserve, 0, "reserve");
        assertEq(t.start, 4 * t.reserve, "default series: S = 4R");
        assertLt(t.start, t.cap, "the cap does not bind");
        assertEq(t.reserve, FullMath.mulDivRoundingUp(t.notional, 20, 10_000), "R rounded up");

        uint256[7] memory at =
            [uint256(start), start + 1, start + 15 minutes, start + 30 minutes, start + 45 minutes, end - 2, end - 1];
        uint256 prev = type(uint256).max;
        for (uint256 i; i < at.length; ++i) {
            vm.warp(at[i]);
            uint256 p = _price();
            assertEq(p, _priceAt(t, start, end, at[i]), "price(t)");
            assertLe(p, prev, "non-increasing");
            assertGe(p, t.reserve, ">= R");
            assertLe(p, t.start, "<= S");
            prev = p;
        }
        vm.warp(start);
        assertEq(_price(), t.start, "start price S");
        vm.warp(start + 30 minutes);
        assertEq(_price(), t.start - (t.start - t.reserve) / 2, "half time");
        vm.warp(end - 1);
        assertEq(_price(), t.start - (t.start - t.reserve) * 3599 / 3600, "one second before the end");
        assertGt(_price(), t.reserve, "still above R before the end");

        vm.warp(start - 1);
        assertEq(_price(), 0, "0 before the window");
        vm.warp(end);
        assertEq(_price(), 0, "0 at the end");
    }

    /// A bid pays exactly price(t) at the start, in the middle and one second before the end (U1, I15).
    function test_bid_paysExactlyThePrice_atStartMiddleEnd() public {
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        uint256[3] memory at = [uint256(start), start + 30 minutes, end - 1];
        for (uint256 i; i < at.length; ++i) {
            uint256 snap = vm.snapshotState();
            vm.warp(at[i]);
            uint256 paid = _checkedBid(t);
            if (i == 0) assertEq(paid, t.start, "S at the start");
            if (i == 2) assertGt(paid, t.reserve, "above R at the end");
            vm.revertToState(snap);
        }
    }

    /// With the largest reserve the cap binds: S = C < 4R, and the price still falls to R.
    function test_startPrice_capBinds_atMaxReserve() public {
        (int24 lo2, int24 hi2) = _range(300, 790);
        vm.prank(curator);
        uint256 id2 = hook.openSeries(lo2, hi2, start, end, expiry, 200, MAX_BASE);
        uint128 l2 = _liquidityFor(lo2, hi2, 1000e18);
        _deposit(lpC, id2, l2);
        Terms memory t = _terms(lo2, hi2, l2, 200);
        assertLt(t.cap, 4 * t.reserve, "4R above the cap");
        assertGt(t.cap, t.reserve, "R below the cap");
        assertEq(t.start, t.cap, "S = C");

        vm.warp(start);
        (uint256 p,,,,) = hook.quote(id2);
        assertEq(p, t.cap, "starts at the cap");
        vm.warp(end - 1);
        (p,,,,) = hook.quote(id2);
        uint256 expected = _priceAt(t, start, end, end - 1);
        assertEq(p, expected, "price at end - 1");
        _prepareBidder(bidder);
        uint256 before = _erc20(quoteC, bidder);
        vm.prank(bidder);
        assertEq(hook.bid(id2, expected, holder), expected, "paid");
        assertEq(before - _erc20(quoteC, bidder), expected, "bidder paid exactly");
    }

    // ------------------------------------------------------------------------------------------------
    // U2: bids above and below the price, the window, the receiver
    // ------------------------------------------------------------------------------------------------

    /// `maxPrice` one wei below the price reverts and moves nothing; a `maxPrice` far above it pays exactly
    /// the price: the excess is never taken (nothing to refund), as the allowance left over shows.
    function test_bid_maxPrice_belowAndAbove_excessNeverTaken() public {
        vm.warp(start + 20 minutes);
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        uint256 p = _priceAt(t, start, end, block.timestamp);
        MockERC20 q = MockERC20(Currency.unwrap(quoteC));
        q.mint(bidder, 10 * p);
        vm.prank(bidder);
        q.approve(address(hook), 3 * p);

        vm.prank(bidder);
        vm.expectRevert(IRangeCall.PriceAboveMax.selector);
        hook.bid(id, p - 1, holder);
        assertEq(_erc20(quoteC, bidder), 10 * p, "nothing taken");
        assertEq(_claims(quoteC), 0, "no claims");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "still in auction");

        vm.prank(bidder);
        uint256 paid = hook.bid(id, 3 * p, holder);
        assertEq(paid, p, "pays the price, not the maximum");
        assertEq(_erc20(quoteC, bidder), 9 * p, "balance fell by exactly the price");
        assertEq(q.allowance(bidder, address(hook)), 2 * p, "the excess allowance is untouched");
        assertEq(_claims(quoteC), p, "claims == price");
        assertEq(_erc20(quoteC, address(hook)), 0, "no ERC-20 kept by the hook");
    }

    /// Bids before `auctionStart`, at `auctionEnd`, for an unknown id, after the sale, and to address zero.
    function test_bid_outsideTheWindow_afterTheSale_zeroReceiver() public {
        _prepareBidder(bidder);
        _prepareBidder(stranger);
        vm.warp(start - 1);
        vm.prank(bidder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Open));
        hook.bid(id, type(uint256).max, holder);

        vm.prank(bidder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.None));
        hook.bid(99, type(uint256).max, holder);

        uint256 snap = vm.snapshotState();
        vm.warp(end);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void at the end");
        vm.prank(bidder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Void));
        hook.bid(id, type(uint256).max, holder);
        vm.revertToState(snap);

        vm.warp(start + 30 minutes);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.ZeroAddress.selector);
        hook.bid(id, type(uint256).max, address(0));

        vm.prank(bidder);
        uint256 paid = hook.bid(id, type(uint256).max, holder);
        assertGt(paid, 0, "sold");
        // First taker buys the whole lot; a later bid takes nothing.
        uint256 before = _erc20(quoteC, stranger);
        vm.prank(stranger);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.bid(id, type(uint256).max, stranger);
        assertEq(_erc20(quoteC, stranger), before, "nothing taken from the late bidder");
    }

    /// A lot exactly at `minLotQuote` is in `Auction` and can be sold; one wei of `minLotQuote` more makes it
    /// `Void` at `auctionStart`: `bid` reverts with `LotTooSmall`, `close` works in the same block and the LP
    /// redeems its base.
    function test_minimumLot_boundary() public {
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        uint256 snap = vm.snapshotState();
        _useHookWithMinLot(2, t.notional);
        uint256 id2 = _open(STRIKE, CAP);
        _deposit(lpC, id2, liq);
        vm.warp(start);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Auction), "exactly at the minimum: auction");
        _prepareBidder(bidder);
        vm.prank(bidder);
        assertEq(hook.bid(id2, type(uint256).max, holder), t.start, "sold at S");
        vm.revertToState(snap);

        _useHookWithMinLot(3, t.notional + 1);
        id2 = _open(STRIKE, CAP);
        uint256 paidIn = _deposit(lpC, id2, liq);
        vm.warp(start);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Void), "one wei below the minimum: void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.LotTooSmall.selector);
        hook.bid(id2, type(uint256).max, holder);
        hook.close(id2);
        assertEq(uint8(_status(id2)), uint8(IRangeCall.Status.Unsold), "closed at once");
        uint256 before = _erc20(base, lpC);
        vm.prank(lpC);
        (uint256 baseOut, uint256 quoteOut) = hook.redeem(id2);
        assertEq(baseOut, _baseOut(lo, hi, liq), "the whole position");
        assertEq(quoteOut, 0, "no quote");
        assertEq(_erc20(base, lpC) - before, baseOut, "received");
        assertLe(paidIn - baseOut, 1, "everything back but the pool's rounding");
    }

    /// An empty lot is `Void` from `auctionStart`: `bid` reverts with `LotTooSmall`, `close` works at once
    /// without touching the PoolManager.
    function test_emptyLot_isVoid_closeAtOnce() public {
        vm.recordLogs();
        (int24 lo2, int24 hi2) = _range(300, 790);
        vm.prank(curator);
        uint256 id2 = hook.openSeries(lo2, hi2, start, end, expiry, RESERVE_BPS, MAX_BASE);
        vm.warp(start - 1);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Open));
        vm.prank(curator);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Open));
        hook.close(id2);
        vm.warp(start);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Void), "empty: void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.LotTooSmall.selector);
        hook.bid(id2, type(uint256).max, holder);
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.Closed(id2, IRangeCall.Status.Unsold, 0, 0, _sqrtPrice());
        hook.close(id2);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Unsold));
        (uint256 e0, uint256 e1) = hook.activeSeries();
        assertEq(e0, id, "default series still watched");
        assertEq(e1, 0, "entry released");
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.redeem(id2);
        assertEq(_tally(address(hook), vm.getRecordedLogs()).unsold, 1, "record unsold");
    }

    // ------------------------------------------------------------------------------------------------
    // U3: the distance rule
    // ------------------------------------------------------------------------------------------------

    /// `TooCloseToStrike` at distance 49, success at distance 50 (mirrored ticks for base = currency1).
    function test_distanceRule_49Reverts_50Succeeds() public {
        vm.warp(start + 30 minutes);
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        _prepareBidder(bidder);
        uint256 snap = vm.snapshotState();

        _swapToDocTick(STRIKE - 49);
        assertEq(_tick(), _poolTick(STRIKE - 49), "tick");
        assertEq(_distanceNow(), 49, "distance 49");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "not entered, not traded");
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.TooCloseToStrike.selector);
        hook.bid(id, type(uint256).max, holder);
        vm.revertToState(snap);

        _swapToDocTick(STRIKE - 50);
        assertEq(_distanceNow(), 50, "distance 50");
        _checkedBid(t);
    }

    /// U9 (I14, known limit 3, measured): the price sits 30 ticks short of the strike, so at the reserve time
    /// a plain bid reverts with `TooCloseToStrike`. One contract, in one transaction, sells base until the
    /// tick is 50 ticks outside, bids, and buys the same base back. The bid succeeds at the reserve-time
    /// price and the tick ends within 50 ticks of the strike again. The round-trip cost of the two swaps is
    /// printed next to the premium and the notional (copied into RESULT.md, known limit 3).
    function test_I14_U9_dipBidRestore_inOneTransaction() public {
        _swapToDocTick(STRIKE - 30);
        assertEq(_distanceNow(), 30, "30 ticks short of the strike");
        vm.warp(end - 1);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "untouched, in auction");
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        uint256 expected = _priceAt(t, start, end, block.timestamp);
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.TooCloseToStrike.selector);
        hook.bid(id, type(uint256).max, holder);

        RangeCallDipBidder dip = new RangeCallDipBidder();
        MockERC20(Currency.unwrap(base)).mint(address(dip), 1e30);
        MockERC20(Currency.unwrap(quoteC)).mint(address(dip), 1e30);
        uint256 premium = dip.run(
            IRangeCall(address(hook)), manager, swapRouter, id, b0, TickMath.getSqrtPriceAtTick(_poolTick(STRIKE - 50))
        );
        assertEq(dip.tickAtBid(), _poolTick(STRIKE - 50), "bid placed 50 ticks outside");
        assertEq(premium, expected, "paid the reserve-time price");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "sold");
        assertEq(hook.balanceOf(address(dip), id), 1, "right to the dipper");
        assertGt(dip.baseSold(), 0, "base sold for the dip");
        assertLt(_distanceNow(), 50, "the tick ends within 50 ticks of the strike");
        assertGt(_distanceNow(), 0, "and outside the range");
        uint256 cost = dip.quoteOut() - dip.quoteIn();
        assertGt(cost, 0, "the round trip costs two swap fees");
        console2.log("U9 base sold for the dip (wei):", dip.baseSold());
        console2.log("U9 round-trip cost of the two swaps (quote wei):", cost);
        console2.log("U9 premium paid (quote wei):", premium);
        console2.log("U9 notionalQuote (quote wei):", t.notional);
        console2.log("U9 cost in basis points of the premium:", cost * 10_000 / premium);
    }

    /// The distance rule also covers a tick at the strike edge: the swap stops exactly on the strike price,
    /// which sets `Entered` but accrues no fee inside the range; with the flag cleared by the harness the
    /// bid still fails, on the distance.
    function test_distanceRule_tickAtTheStrikeEdge() public {
        vm.warp(start + 30 minutes);
        _swapToDocTick(STRIKE);
        assertTrue(_entered(_tick(), lo, hi), "entered");
        assertLe(_distanceNow(), 0, "distance <= 0");
        assertFalse(hook.harnessTraded(id), "no fee accrued inside the range");
        hook.harnessSetMode(id, 1);
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.TooCloseToStrike.selector);
        hook.bid(id, type(uint256).max, holder);
    }

    // ------------------------------------------------------------------------------------------------
    // U4-U6: the stale-auction rule, every branch
    // ------------------------------------------------------------------------------------------------

    /// Branch "flag only": a swap stops exactly on the strike price and goes back far below it. The series
    /// is stale through the `Entered` flag alone (fee growth inside is unchanged); `bid` reverts with
    /// `AuctionVoid`. Clearing the flag in the harness shows the flag was the only obstacle.
    function test_stale_flagOnly_auctionVoid() public {
        vm.warp(start + 10 minutes);
        _swapToDocTick(STRIKE);
        assertTrue(_entered(_tick(), lo, hi), "touched the strike");
        _swapToDocTick(-100);
        assertEq(_distanceNow(), 300, "far below the strike again");
        assertEq(hook.harnessWatch().mode0, 2, "Entered");
        assertFalse(hook.harnessTraded(id), "fee growth inside unchanged");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        (,,,, bool untouched) = hook.quote(id);
        assertFalse(untouched, "quote reports it");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.AuctionVoid.selector);
        hook.bid(id, type(uint256).max, holder);

        hook.harnessSetMode(id, 1);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "only the flag made it void");
        vm.prank(bidder);
        hook.bid(id, type(uint256).max, holder);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live));
    }

    /// U4, both witnesses: a swap into the range during the auction and back out beyond 50 ticks. `bid`
    /// reverts with `AuctionVoid` (the flag is checked first); `close` works before `auctionEnd`; the LPs
    /// redeem their base plus the fees, to the wei.
    function test_I14_stale_enteredDuringAuction_closeAndRedeemWithFees() public {
        vm.recordLogs();
        vm.warp(start + 10 minutes);
        _swapToDocTick(400);
        _swapToDocTick(-100);
        assertEq(_distanceNow(), 300, "beyond 50 ticks again");
        assertEq(hook.harnessWatch().mode0, 2, "Entered");
        assertTrue(hook.harnessTraded(id), "fee growth changed");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.AuctionVoid.selector);
        hook.bid(id, type(uint256).max, holder);

        (uint256 feeBase, uint256 feeQuote) = _pendingFees(id);
        assertGt(feeBase, 0, "base fees");
        assertGt(feeQuote, 0, "quote fees");
        uint256 x = _baseOut(lo, hi, liq);
        assertLt(block.timestamp, end, "before auctionEnd");
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.Closed(id, IRangeCall.Status.Unsold, x + feeBase, feeQuote, _sqrtPrice());
        vm.prank(stranger);
        hook.close(id);

        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Unsold), "Unsold");
        assertEq(s.lpBase, x + feeBase, "lpBase");
        assertEq(s.lpQuote, feeQuote, "lpQuote");
        assertEq(s.feeBase, feeBase, "feeBase");
        assertEq(s.feeQuote, feeQuote, "feeQuote");
        assertEq(s.premium, 0, "no premium");
        assertEq(_claims(base), x + feeBase, "base claims");
        assertEq(_claims(quoteC), feeQuote, "quote claims");
        assertEq(_positionLiquidity(id), 0, "position removed");
        assertEq(_tally(address(hook), vm.getRecordedLogs()).unsold, 1, "record");
        (uint256 e0,) = hook.activeSeries();
        assertEq(e0, 0, "entry released");
        assertEq(hook.lpVsPlain(id), 0, "receipt 0 for an unsold series");

        _redeemExact(lpA, liqA, s.lpBase, s.lpQuote, 0);
        _redeemExact(lpB, liqB, s.lpBase, s.lpQuote, 0);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.redeem(id);
        assertLt(_claims(base), 2, "base dust below the number of LPs");
        assertLt(_claims(quoteC), 2, "quote dust below the number of LPs");
        assertEq(hook.receipt(id).liquidity, liq, "liquidity is the denominator for good");

        vm.prank(bidder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Unsold));
        hook.bid(id, type(uint256).max, holder);
    }

    /// U6, fee growth only: after U4's swaps the harness resets the mode to `PreSale`; the series is still
    /// void through the fee-growth witness and `bid` reverts with `RangeTraded`.
    function test_stale_feeGrowthOnly_rangeTraded() public {
        vm.warp(start + 10 minutes);
        _swapToDocTick(400);
        _swapToDocTick(-100);
        hook.harnessSetMode(id, 1);
        assertEq(hook.harnessWatch().mode0, 1, "flag cleared");
        assertTrue(hook.harnessTraded(id), "fee growth changed");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "still void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.RangeTraded.selector);
        hook.bid(id, type(uint256).max, holder);
    }

    /// U5: the range is entered while deposits are open. `deposit` and `withdraw` revert, `close` and
    /// `redeem` work at once, and the series can never be sold.
    function test_stale_enteredDuringOpen_closeAndRedeemAtOnce() public {
        _swapToDocTick(400);
        _swapToDocTick(-100);
        assertLt(block.timestamp, start, "still in Open time");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        vm.prank(lpA);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Void));
        hook.withdraw(id, 1);
        vm.prank(lpA);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Void));
        hook.deposit(id, 1, type(uint256).max);

        (uint256 feeBase, uint256 feeQuote) = _pendingFees(id);
        assertGt(feeBase + feeQuote, 0, "fees");
        hook.close(id);
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(s.lpBase, _baseOut(lo, hi, liq) + feeBase, "lpBase");
        assertEq(s.lpQuote, feeQuote, "lpQuote");
        _redeemExact(lpB, liqB, s.lpBase, s.lpQuote, 0);
        _redeemExact(lpA, liqA, s.lpBase, s.lpQuote, 0);

        vm.warp(start + 10 minutes);
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Unsold));
        hook.bid(id, type(uint256).max, holder);
    }

    /// The fee-growth witness reads the same state as `StateLibrary.getFeeGrowthInside` and
    /// `getPositionInfo` in every tick branch (below, inside and beyond the range, both token orders).
    function test_feeGrowthWitness_matchesStateLibrary_everyBranch() public {
        assertFalse(hook.harnessTraded(id), "untraded");
        assertFalse(_tradedByStateLibrary(), "untraded (StateLibrary)");
        int24[4] memory path = [int24(400), int24(800), int24(-100), int24(300)];
        bool[3] memory seen;
        for (uint256 i; i < path.length; ++i) {
            _swapToDocTick(path[i]);
            int24 t = _tick();
            seen[t < lo ? 0 : t < hi ? 1 : 2] = true;
            assertTrue(_tradedByStateLibrary(), "fees accrued inside (StateLibrary)");
            assertEq(hook.harnessTraded(id), _tradedByStateLibrary(), "same answer");
        }
        assertTrue(seen[0] && seen[1] && seen[2], "all three tick branches visited");
    }

    function _tradedByStateLibrary() internal view returns (bool) {
        (, uint256 last0, uint256 last1) = manager.getPositionInfo(poolId, address(hook), lo, hi, bytes32(id));
        (uint256 g0, uint256 g1) = manager.getFeeGrowthInside(poolId, lo, hi);
        return g0 != last0 || g1 != last1;
    }

    // ------------------------------------------------------------------------------------------------
    // U8: nobody bids
    // ------------------------------------------------------------------------------------------------

    /// No bid by the end: `close` reverts until `auctionEnd` and works at it; every LP, a single liquidity
    /// unit and a very small one included, gets back everything it deposited except the pool's own rounding
    /// (at most two wei), with the exact pro-rata amounts, and no quote transfer at all.
    function test_noBid_lpsGetBackEverythingTheyDeposited() public {
        _deposit(lpC, id, 1); // a single liquidity unit
        _deposit(lpD, id, 1_000_003); // a very small LP
        address[4] memory lps = [lpA, lpB, lpC, lpD];
        uint128[4] memory shares = [liqA, liqB, uint128(1), uint128(1_000_003)];
        uint128 total = liq + 1 + 1_000_003;

        vm.warp(end - 1);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "still in auction");
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Auction));
        hook.close(id);
        vm.warp(end);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void at auctionEnd");
        hook.close(id);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Unsold), "Unsold");
        uint256 lpBase = _baseOut(lo, hi, total);
        assertEq(hook.receipt(id).lpBase, lpBase, "the whole position, below the range");
        assertEq(hook.receipt(id).lpQuote, 0, "nothing traded");

        uint256 paidOut;
        for (uint256 i; i < 4; ++i) {
            uint256 deposited = _baseIn(lo, hi, shares[i]);
            uint256 quoteBefore = _erc20(quoteC, lps[i]);
            uint256 baseOut = _redeemExact(lps[i], shares[i], lpBase, 0, 0);
            assertLe(baseOut, deposited, "never more than deposited");
            assertLe(deposited - baseOut, 2, "everything back but the pool's rounding");
            assertEq(_erc20(quoteC, lps[i]), quoteBefore, "no quote");
            paidOut += baseOut;
        }
        assertEq(_claims(base), lpBase - paidOut, "dust stays in the hook");
        assertLt(_claims(base), 4, "dust below the number of LPs");
        assertEq(_claims(quoteC), 0, "no quote claims");
    }

    /// A swap far beyond the cap of an unsold series never latches it; it stays `Void` and `close` hands the
    /// LPs the quote the range collected plus the fees.
    function test_unsold_swapBeyondCap_neverLatches() public {
        vm.warp(end);
        _swapToDocTick(800);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");
        assertEq(uint8(_status(id)), uint8(IRangeCall.Status.PreSale), "not latched");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        assertEq(hook.harnessWatch().mode0, 2, "only flagged");
        assertEq(_positionLiquidity(id), liq, "position intact");
        (uint256 feeBase, uint256 feeQuote) = _pendingFees(id);
        hook.close(id);
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(s.lpBase, feeBase, "no base principal left");
        assertEq(s.lpQuote, _fullY(lo, hi, liq) + feeQuote, "full-range quote plus fees");
        assertEq(s.claimFunded, 0, "nothing for a holder");
        _redeemExact(lpA, liqA, s.lpBase, s.lpQuote, 0);
        _redeemExact(lpB, liqB, s.lpBase, s.lpQuote, 0);
    }

    // ------------------------------------------------------------------------------------------------
    // Once the right is sold
    // ------------------------------------------------------------------------------------------------

    /// After the sale LPs cannot withdraw, deposit, redeem or close; they can claim their premium share once.
    /// After expiry anyone closes; the right is burned and the LPs redeem the position plus any unclaimed
    /// premium.
    function test_afterSale_lpsMayOnlyClaimPremium_untilClosure() public {
        vm.recordLogs();
        vm.prank(lpA);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Open));
        hook.claimPremium(id);
        vm.warp(start + 30 minutes);
        uint256 premium = _bid(bidder, id, holder);

        bytes memory live = _wrongPhase(IRangeCall.Phase.Live);
        vm.startPrank(lpA);
        vm.expectRevert(live);
        hook.withdraw(id, 1);
        vm.expectRevert(live);
        hook.deposit(id, 1, type(uint256).max);
        vm.expectRevert(live);
        hook.redeem(id);
        vm.expectRevert(live);
        hook.close(id);
        vm.stopPrank();

        uint256 shareA = FullMath.mulDiv(premium, liqA, liq);
        uint256 before = _erc20(quoteC, lpA);
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.PremiumClaimed(id, lpA, shareA);
        vm.prank(lpA);
        assertEq(hook.claimPremium(id), shareA, "pro-rata premium");
        assertEq(_erc20(quoteC, lpA) - before, shareA, "paid");
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.AlreadyPaid.selector);
        hook.claimPremium(id);
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.claimPremium(id);
        assertEq(_positionLiquidity(id), liq, "position untouched by the premium");
        assertEq(hook.harnessSeries(id).unpaidQuote, premium - shareA, "ledger");
        assertEq(_claims(quoteC), premium - shareA, "claims");

        vm.warp(expiry - 1);
        vm.expectRevert(live);
        hook.close(id);
        vm.warp(expiry);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Lapsed), "lapsed");
        vm.prank(lpB);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.withdraw(id, 1);

        uint256 x = _baseOut(lo, hi, liq);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Transfer(stranger, holder, address(0), id, 1);
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.Closed(id, IRangeCall.Status.Expired, x, 0, _sqrtPrice());
        vm.prank(stranger);
        hook.close(id);
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
        assertEq(hook.lpVsPlain(id), int256(premium), "receipt: +premium for a lapsed right");
        Tally memory r = _tally(address(hook), vm.getRecordedLogs());
        assertEq(r.lapsed, 1, "record lapsed");
        assertEq(r.cumVsPlain, int256(premium), "record vs plain");

        _redeemExact(lpA, liqA, x, 0, 0); // premium already claimed
        _redeemExact(lpB, liqB, x, 0, premium); // premium included
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.claimPremium(id);
    }

    // ------------------------------------------------------------------------------------------------
    // Shared
    // ------------------------------------------------------------------------------------------------

    /// @dev Redeems for `lp` and checks the amounts against `floor(pot * shares / liquidity)`, the premium
    ///      share included when `premium` is non-zero.
    function _redeemExact(address lp, uint128 shares, uint256 lpBase, uint256 lpQuote, uint256 premium)
        internal
        returns (uint256 baseOut)
    {
        uint256[2] memory exp;
        {
            uint128 total = hook.receipt(id).liquidity;
            exp[0] = FullMath.mulDiv(lpBase, shares, total);
            exp[1] = FullMath.mulDiv(lpQuote, shares, total) + FullMath.mulDiv(premium, shares, total);
        }
        uint256[2] memory bal = [_erc20(base, lp), _erc20(quoteC, lp)];
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.Redeemed(id, lp, exp[0], exp[1]);
        vm.prank(lp);
        (uint256 outB, uint256 outQ) = hook.redeem(id);
        assertEq(outB, exp[0], "redeem base");
        assertEq(outQ, exp[1], "redeem quote");
        assertEq(_erc20(base, lp) - bal[0], exp[0], "base received");
        assertEq(_erc20(quoteC, lp) - bal[1], exp[1], "quote received");
        baseOut = outB;
        (uint128 left,) = hook.sharesOf(id, lp);
        assertEq(left, 0, "shares burned");
    }
}

contract RangeCallAuctionBase0Test is RangeCallAuctionTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallAuctionBase1Test is RangeCallAuctionTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
