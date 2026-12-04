// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {stdError} from "forge-std/StdError.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallProbeRouter} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice The two watch entries under every combination the swap path can meet (I6, I22, I24): an entry
///         latched in slot 1 while slot 0 holds a live series, one swap that latches one entry and flags the
///         other `Entered`, a freed slot 0 reused while slot 1 is live; the strict entry lookup (a lost entry
///         reverts instead of overwriting the other slot); `close` of a closed series; the probe router on a
///         swap that only flags `Entered`; and what `quote` reports in each phase.
abstract contract RangeCallWatchTest is RangeCallFixture {
    uint128 internal liq;
    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");

    /// Background option A sized for the default series.
    function setUp() public virtual override {
        super.setUp();
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
        _fundQuote(holder, 1e30);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Opens a series at document ticks with two LPs holding `tokens` base in total.
    function _openFunded(int24 strikeDoc, int24 capDoc, uint256 tokens) internal returns (uint256 sid) {
        sid = _open(strikeDoc, capDoc);
        (int24 l, int24 h) = _range(strikeDoc, capDoc);
        uint128 L = _liquidityFor(l, h, tokens);
        _deposit(lpA, sid, L / 2);
        _deposit(lpB, sid, L - L / 2);
    }

    /// @dev Warps to half time of the auction of `sid` and sells it to `holder`.
    function _sell(uint256 sid) internal returns (uint256 price) {
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        if (block.timestamp < s.auctionStart + 30 minutes) vm.warp(s.auctionStart + 30 minutes);
        price = _bid(bidder, sid, holder);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Live), "sold");
    }

    /// @dev Raw watch entry in slot `slot` (0 or 1).
    function _slot(uint256 slot) internal view returns (uint256) {
        return (hook.harnessWatchWord() >> (slot * 104)) & ((uint256(1) << 104) - 1);
    }

    /// @dev Exact knock-out amounts of a sold series that a swap has just latched, from v4-core math; fees
    ///      come from the receipt and are checked to be quote only (every swap here buys base).
    function _assertLatched(uint256 sid, uint256 premiumPaid) internal view {
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        (int24 l, int24 h) = (s.tickLower, s.tickUpper);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "knocked out");
        assertEq(_positionLiquidity(sid), 0, "position removed");
        uint256 y = _fullY(l, h, s.liquidity);
        uint256 cap = _capQuote(l, h, s.base0);
        uint256 raw = y > s.notionalQuote ? y - s.notionalQuote : 0;
        assertEq(s.claimFunded, raw < cap ? raw : cap, "I7 claimFunded");
        assertGt(s.claimFunded, 0, "a real claim");
        assertEq(s.feeBase, 0, "no base fees: every swap bought base");
        assertEq(s.lpBase, 0, "x == 0");
        assertEq(s.lpQuote + s.claimFunded, y + s.feeQuote, "I9 quote");
        // I24: this series' ledger holds exactly its own pot, claim and premium.
        assertEq(s.unpaidBase, s.lpBase, "I24 unpaidBase");
        assertEq(s.unpaidQuote, s.lpQuote + s.claimFunded + premiumPaid, "I24 unpaidQuote");
    }

    /// @dev A live, untouched series: its ledger holds only its premium, its position is whole.
    function _assertUntouchedLive(uint256 sid, uint256 premiumPaid, uint128 L) internal view {
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Live), "live");
        assertEq(s.unpaidBase, 0, "unpaidBase untouched");
        assertEq(s.unpaidQuote, premiumPaid, "unpaidQuote untouched");
        assertEq(s.lpQuote + s.claimFunded + s.closedAt, 0, "no closure fields");
        assertEq(_positionLiquidity(sid), L, "position whole");
    }

    // ------------------------------------------------------------------------------------------------
    // Two entries in one swap
    // ------------------------------------------------------------------------------------------------

    /// @notice A falling base price cannot newly reach either an unsold strike or a sold cap.
    function test_swapsAwayFromBothTriggers_skipWatchStorage() public {
        uint256 sold = _openFunded(STRIKE, CAP, 1000e18);
        uint256 premium = _sell(sold);
        uint256 unsold = _openFunded(800, 1300, 1000e18);
        uint160 limit = TickMath.getSqrtPriceAtTick(_poolTick(-1000));
        vm.record();
        uint256 gasBefore = gasleft();
        _swap(key, b0, -1e18, limit);
        uint256 exactInputGas = gasBefore - gasleft();
        _swap(key, b0, 1e18, limit);
        (bytes32[] memory reads, bytes32[] memory writes) = vm.accesses(address(hook));
        emit log_named_uint("away from both triggers, exact input through test router", exactInputGas);
        assertEq(reads.length, 0, "no watch reads");
        assertEq(writes.length, 0, "no watch writes");

        _swapToDocTick(900);
        _assertLatched(sold, premium);
        assertEq(_phaseOf(unsold), uint8(IRangeCall.Phase.Void));
    }

    /// Slot 0 holds a live series with cap +1000, slot 1 a live series with cap +690. A swap to +800 latches
    /// slot 1 only and leaves slot 0 bit for bit as it was; a later swap to +1100 latches slot 0.
    function test_I6_I24_slot1Latches_slot0LiveUnchanged() public {
        uint256 idA = _openFunded(400, 1000, 1000e18);
        uint256 idB = _openFunded(STRIKE, CAP, 1000e18);
        (uint256 a0, uint256 a1) = hook.activeSeries();
        assertEq(a0, idA, "A in slot 0");
        assertEq(a1, idB, "B in slot 1");
        uint256 pA = _sell(idA);
        uint256 pB = _sell(idB);
        uint256 entry0 = _slot(0);
        assertEq(entry0 >> 96, 3, "slot 0 live");
        assertEq(_slot(1) >> 96, 3, "slot 1 live");

        _swapToDocTick(800);
        (int24 loA, int24 hiA) = _ticksOf(idA);
        assertTrue(_entered(_tick(), loA, hiA) && !_filled(_tick(), loA, hiA), "inside A, short of its cap");
        _assertLatched(idB, pB);
        assertEq(_slot(0), entry0, "slot 0 unchanged bit for bit");
        assertEq(_slot(1), 0, "slot 1 released");
        _assertUntouchedLive(idA, pA, hook.receipt(idA).liquidity);
        _assertCustody(idB);

        _swapToDocTick(1100);
        _assertLatched(idA, pA);
        assertEq(hook.harnessWatchWord(), 0, "both released");
        _assertCustody(idB);
    }

    /// Slot 0 holds a live series [200, 690], slot 1 a pre-sale series whose strike (+800) lies above slot 0's
    /// cap. One swap to +900 latches slot 0 and flags slot 1 `Entered`; slot 1 keeps its id, tick and expiry.
    function test_I6_oneSwap_latchesSlot0_andFlagsSlot1Entered() public {
        uint256 idA = _openFunded(STRIKE, CAP, 1000e18);
        uint256 pA = _sell(idA);
        uint256 idC = _openFunded(800, 1300, 1000e18);
        (, uint256 a1) = hook.activeSeries();
        assertEq(a1, idC, "C in slot 1");
        uint256 entry1 = _slot(1);
        assertEq(entry1 >> 96, 1, "slot 1 pre-sale");

        _swapToDocTick(900);
        _assertLatched(idA, pA);
        assertEq(_slot(0), 0, "slot 0 released");
        assertEq(_slot(1), (entry1 & ((uint256(1) << 96) - 1)) | (uint256(2) << 96), "only the mode changed: Entered");
        assertEq(_phaseOf(idC), uint8(IRangeCall.Phase.Void), "C can no longer be sold");
        assertEq(hook.harnessSeries(idC).unpaidQuote + hook.harnessSeries(idC).unpaidBase, 0, "C ledger untouched");
        hook.close(idC);
        assertEq(uint8(_status(idC)), uint8(IRangeCall.Status.Unsold), "closed at once");
        assertEq(hook.harnessWatchWord(), 0, "both released");
        _assertCustody(idC);
    }

    /// Slot 0 is freed by an exercise while slot 1 holds a live series [300, 1000]; a new series is opened
    /// into slot 0 without touching slot 1, and sold. A swap to +800 latches the new series only; a swap to
    /// +1100 then latches the series in slot 1.
    function test_I6_I24_freedSlot0Reused_whileSlot1Live_thenSlot1Latches() public {
        uint256 id1 = _openFunded(STRIKE, CAP, 1000e18);
        uint256 id2 = _openFunded(300, 1000, 1000e18);
        _sell(id1);
        uint256 p2 = _sell(id2);
        vm.prank(holder);
        hook.exercise(id1, 10e18, 0, type(uint256).max, "");
        (uint256 a0, uint256 a1) = hook.activeSeries();
        assertEq(a0, 0, "slot 0 freed");
        assertEq(a1, id2, "slot 1 still live");
        uint256 entry1 = _slot(1);

        uint256 id3 = _openFunded(STRIKE, CAP, 1000e18);
        (a0, a1) = hook.activeSeries();
        assertEq(a0, id3, "new series in slot 0");
        assertEq(_slot(1), entry1, "slot 1 unchanged by the open");
        uint256 p3 = _sell(id3);
        assertEq(_slot(1), entry1, "slot 1 unchanged by the sale");
        assertLt(block.timestamp, hook.receipt(id2).expiry, "series 2 not expired");

        _swapToDocTick(800);
        _assertLatched(id3, p3);
        assertEq(_slot(0), 0, "slot 0 released");
        assertEq(_slot(1), entry1, "slot 1 unchanged by the latch of slot 0");
        _assertUntouchedLive(id2, p2, hook.receipt(id2).liquidity);

        _swapToDocTick(1100);
        _assertLatched(id2, p2);
        assertEq(hook.harnessWatchWord(), 0, "both released");
        _assertCustody(id3);
    }

    // ------------------------------------------------------------------------------------------------
    // The strict entry lookup
    // ------------------------------------------------------------------------------------------------

    /// A series whose watch entry was lost (zeroed through the harness) cannot be exercised, closed or sold:
    /// the lookup panics (0x01) instead of releasing or overwriting slot 0, which belongs to another series.
    function test_lostEntry_panics_neverOverwritesTheOtherSlot() public {
        uint256 idA = _openFunded(STRIKE, CAP, 1000e18);
        uint256 idB = _openFunded(300, 1000, 1000e18);
        _sell(idA);
        _sell(idB);
        uint256 entry0 = _slot(0);
        hook.harnessClearEntry(idB);
        assertEq(_slot(1), 0, "entry of B lost");

        vm.prank(holder);
        vm.expectRevert(stdError.assertionError);
        hook.exercise(idB, 10e18, 0, type(uint256).max, "");
        assertEq(_slot(0), entry0, "slot 0 untouched");

        vm.warp(hook.receipt(idB).expiry);
        assertEq(_phaseOf(idB), uint8(IRangeCall.Phase.Lapsed), "lapsed");
        vm.expectRevert(stdError.assertionError);
        hook.close(idB);
        assertEq(_slot(0), entry0, "slot 0 untouched");
        // Series A still closes normally.
        hook.close(idA);
        assertEq(hook.harnessWatchWord(), 0, "A released");

        // A pre-sale series with a lost entry cannot be sold.
        uint256 idC = _openFunded(STRIKE, CAP, 1000e18);
        uint256 idD = _openFunded(300, 1000, 1000e18);
        entry0 = _slot(0);
        hook.harnessClearEntry(idD);
        vm.warp(hook.receipt(idD).expiry - 7 days + 30 minutes);
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(stdError.assertionError);
        hook.bid(idD, type(uint256).max, holder);
        assertEq(_slot(0), entry0, "slot 0 untouched by the failed sale");
        assertEq(idC, uint32(entry0), "slot 0 is C");
    }

    // ------------------------------------------------------------------------------------------------
    // close on a closed series
    // ------------------------------------------------------------------------------------------------

    /// @dev `close(sid)` reverts with `WrongPhase(p)` and changes neither the watch word nor the record.
    function _assertCloseRejected(uint256 sid, IRangeCall.Phase p) internal {
        assertEq(_phaseOf(sid), uint8(p), "phase");
        uint256 w = hook.harnessWatchWord();
        assertTrue(w != 0, "another series holds a watch entry");
        RangeCallHook.Series memory s0 = hook.harnessSeries(sid);
        vm.recordLogs();
        vm.expectRevert(_wrongPhase(p));
        hook.close(sid);
        assertEq(hook.harnessWatchWord(), w, "watch unchanged");
        // The record is rebuilt from events; a rejected close emits none, so it leaves the record unchanged.
        Tally memory none;
        assertEq(abi.encode(_tally(address(hook), vm.getRecordedLogs())), abi.encode(none), "record unchanged");
        assertEq(abi.encode(hook.harnessSeries(sid)), abi.encode(s0), "series unchanged");
    }

    /// `close` of an unsold series, empty or not, of an expired, an exercised and a knocked-out series
    /// reverts with `WrongPhase` of that phase, while another series holds a watch entry.
    function test_close_onEveryClosedPhase_reverts() public {
        // Unsold and empty: void at auctionStart, closed without an unlock.
        uint256 empty = _open(STRIKE, CAP);
        uint256 full = _openFunded(300, 1000, 1000e18);
        vm.warp(hook.receipt(empty).expiry - 7 days);
        hook.close(empty);
        _assertCloseRejected(empty, IRangeCall.Phase.Unsold);

        // Unsold with a position: no bid until auctionEnd.
        uint256 other = _openFunded(STRIKE, CAP, 1000e18);
        vm.warp(hook.receipt(full).expiry - 7 days + 1 hours);
        hook.close(full);
        _assertCloseRejected(full, IRangeCall.Phase.Unsold);
        _assertCloseRejected(empty, IRangeCall.Phase.Unsold);

        // Exercised.
        _sell(other);
        uint256 lapsing = _openFunded(300, 1000, 1000e18);
        vm.prank(holder);
        hook.exercise(other, 10e18, 0, type(uint256).max, "");
        _assertCloseRejected(other, IRangeCall.Phase.Exercised);

        // Expired.
        _sell(lapsing);
        uint256 knocked = _openFunded(STRIKE, CAP, 1000e18);
        _sell(knocked);
        vm.warp(hook.receipt(lapsing).expiry);
        hook.close(lapsing);
        _assertCloseRejected(lapsing, IRangeCall.Phase.Expired);

        // Knocked out (series `knocked` expires a little later than `lapsing`).
        uint256 last = _openFunded(1100, 1600, 1000e18);
        vm.warp(hook.receipt(knocked).expiry - 1);
        _swapToDocTick(800);
        assertEq(uint8(_status(knocked)), uint8(IRangeCall.Status.KnockedOut), "latched");
        (uint256 w0, uint256 w1) = hook.activeSeries();
        assertEq(w0 + w1, last, "only the last series still holds an entry");
        _assertCloseRejected(knocked, IRangeCall.Phase.KnockedOut);
        _assertCloseRejected(empty, IRangeCall.Phase.Unsold);
    }

    // ------------------------------------------------------------------------------------------------
    // I4 on a swap that only flags Entered
    // ------------------------------------------------------------------------------------------------

    /// I4: the probe router reads the hook's delta right after a third party's swap that only sets `Entered`
    /// on a pre-sale series: zero in both currencies.
    function test_I4_probeRouter_enteredOnlySwap_hookDeltaZero() public {
        uint256 sid = _openFunded(STRIKE, CAP, 1000e18);
        RangeCallProbeRouter probe = new RangeCallProbeRouter(manager, address(hook));
        MockERC20(Currency.unwrap(currency0)).mint(address(this), 1e30);
        MockERC20(Currency.unwrap(currency1)).mint(address(this), 1e30);
        MockERC20(Currency.unwrap(currency0)).approve(address(probe), type(uint256).max);
        MockERC20(Currency.unwrap(currency1)).approve(address(probe), type(uint256).max);
        probe.swap(key, SwapParams(!b0, -1e30, TickMath.getSqrtPriceAtTick(_poolTick(400))));
        assertEq(_slot(0) >> 96, 2, "Entered");
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Void), "void");
        assertEq(probe.hookDelta0(), 0, "hook delta 0");
        assertEq(probe.hookDelta1(), 0, "hook delta 1");
    }

    // ------------------------------------------------------------------------------------------------
    // quote by phase (§5.5)
    // ------------------------------------------------------------------------------------------------

    /// `quote` reports amounts only in a phase where a bid or an exercise can succeed. A lapsed series in the
    /// money reports zeros (exercise reverts with `WrongPhase(Lapsed)`); one second earlier it reports the
    /// claim. A void series inside the auction window reports no price (bid reverts).
    function test_quote_zeroWhereNothingCanSucceed() public {
        uint256 sid = _openFunded(STRIKE, CAP, 1000e18);
        uint256 stale = _openFunded(300, 1000, 1000e18);
        RangeCallHook.Series memory s = hook.harnessSeries(stale);
        vm.warp(s.auctionStart + 10 minutes);
        (uint256 price,,,,) = hook.quote(stale);
        assertGt(price, 0, "auction price before the range is entered");
        _sell(sid);
        // Enter both ranges, then leave them: `stale` is void inside its auction window.
        _swapToDocTick(400);
        (, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched) = hook.quote(stale);
        assertEq(_phaseOf(stale), uint8(IRangeCall.Phase.Void), "void");
        assertLt(block.timestamp, s.auctionEnd, "inside the window");
        (price, claimNow, baseNow, strikeForAll, untouched) = hook.quote(stale);
        assertEq(price + claimNow + baseNow + strikeForAll, 0, "void: zeros");
        assertFalse(untouched, "stale");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.AuctionVoid.selector);
        hook.bid(stale, type(uint256).max, holder);

        RangeCallHook.Series memory l = hook.harnessSeries(sid);
        vm.warp(l.expiry - 1);
        (price, claimNow, baseNow, strikeForAll,) = hook.quote(sid);
        assertEq(price, 0, "no auction price for a live series");
        assertGt(claimNow, 0, "in the money one second before expiry");
        assertGt(baseNow, 0);
        assertGt(strikeForAll, 0);
        vm.warp(l.expiry);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Lapsed), "lapsed");
        (price, claimNow, baseNow, strikeForAll,) = hook.quote(sid);
        assertEq(price + claimNow + baseNow + strikeForAll, 0, "lapsed: zeros");
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.exercise(sid, type(uint128).max, 0, type(uint256).max, "");
    }

    /// A lot below `minLotQuote` is void inside its auction window: `quote` reports no price.
    function test_quote_lotBelowMinimum_noPrice() public {
        _useHookWithMinLot(5, 2000e18);
        _addBackground(key, 20 * liq);
        uint256 sid = _openFunded(STRIKE, CAP, 1000e18);
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        (uint256 price,, uint256 baseNow,,) = hook.quote(sid);
        assertGt(baseNow, 0, "open: reports the lot");
        vm.warp(s.auctionStart);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Void), "void: lot too small");
        bool untouched;
        (price,, baseNow,, untouched) = hook.quote(sid);
        assertEq(price, 0, "no price");
        assertEq(baseNow, 0, "no lot");
        assertTrue(untouched, "not stale");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.LotTooSmall.selector);
        hook.bid(sid, type(uint256).max, holder);
    }
}

contract RangeCallWatchBase0Test is RangeCallWatchTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallWatchBase1Test is RangeCallWatchTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
