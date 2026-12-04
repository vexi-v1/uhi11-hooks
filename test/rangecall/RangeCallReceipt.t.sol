// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Vm} from "forge-std/Vm.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {RangeCallDonor} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";

import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Receipts, curator records (rebuilt from events) and the per-series ledger (R1, R2, P2, P3; I3, I17,
///         I18, I24, I25).
abstract contract RangeCallReceiptTest is RangeCallSoldFixture {
    bytes32 internal constant SHADOW = bytes32(uint256(0x5ad0));

    RangeCallExerciseLens internal lens;

    /// Adds the shadow position: same ticks and liquidity as the series, owned by the modify-liquidity
    /// router. No swap has happened yet, so both positions start with the same fee growth.
    /// Logs are recorded from the start, so R2 can rebuild the curator's record from every event (the
    /// default series is opened and sold by the fixture).
    function setUp() public virtual override {
        vm.recordLogs();
        super.setUp();
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(lo, hi, int256(uint256(liq)), SHADOW), "");
        lens = new RangeCallExerciseLens();
    }

    /// @dev The lens decodes the hook's raw slots into exactly the receipt the hook used to return (the
    ///      harness keeps that view verbatim), every field and `lpVsPlain` included; `escrow` is the stored
    ///      escrow.
    function _assertLensReceipt(uint256 sid) internal view {
        IRangeCall.Receipt memory expected = hook.receipt(sid);
        expected.escrow = hook.harnessSeries(sid).escrow;
        expected.floorLiquidity = hook.harnessSeries(sid).floorLiquidity;
        assertEq(abi.encode(lens.receipt(IRangeCall(address(hook)), sid)), abi.encode(expected), "lens receipt");
    }

    /// @dev Removes the shadow position and returns what it pays, by role (principal plus fees).
    function _removeShadow(int24 l, int24 h, uint128 liquidity, bytes32 salt)
        internal
        returns (uint256 sb, uint256 sq)
    {
        BalanceDelta d =
            modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(l, h, -int256(uint256(liquidity)), salt), "");
        (int128 a0, int128 a1) = (d.amount0(), d.amount1());
        (sb, sq) = b0 ? (uint256(uint128(a0)), uint256(uint128(a1))) : (uint256(uint128(a1)), uint256(uint128(a0)));
    }

    /// @dev I18 against the shadow, and `lpVsPlain` against §6.7 recomputed from the receipt.
    function _assertReceipt(uint256 sid, uint256 sb, uint256 sq) internal view {
        IRangeCall.Receipt memory r = hook.receipt(sid);
        assertEq(r.lpBase, sb - r.baseBought, "I18 lpBase == shadowBase - baseBought");
        assertEq(r.lpQuote + r.claimFunded, sq + r.strikePaid, "I18 lpQuote == shadowQuote - claimFunded + strikePaid");
        int256 expected = int256(r.premium) - int256(r.claimFunded)
            - (int256(_valueQuote(r.closeSqrtPriceX96, r.baseBought)) - int256(r.strikePaid));
        assertEq(r.lpVsPlain, expected, "lpVsPlain formula");
        assertEq(hook.lpVsPlain(sid), expected, "lpVsPlain view");
        _assertLensReceipt(sid);
    }

    // ------------------------------------------------------------------------------------------------
    // R1
    // ------------------------------------------------------------------------------------------------

    /// R1 (I18): cash-only, partial and full exercise at +450 with fees pending in both currencies; each
    /// against the shadow removed at the same pool state.
    function test_I18_shadow_exercise_cashPartialFull() public {
        _swapToDocTick(520);
        _swapToDocTick(320);
        _toInside(450);
        (uint256 x,) = _principal(lo, hi, liq);
        uint128[3] memory asks = [uint128(0), uint128(x / 3), type(uint128).max];
        for (uint256 i; i < 3; ++i) {
            uint256 snap = vm.snapshotState();
            (uint256 sb, uint256 sq) = _removeShadow(lo, hi, liq, SHADOW);
            Ex memory e = _expectExercise(id, asks[i]);
            assertGt(e.feeBase + e.feeQuote, 0, "fees pending");
            _exerciseAs(holder, asks[i]);
            _assertExercised(id, e);
            _assertReceipt(id, sb, sq);
            assertLt(hook.lpVsPlain(id), 0, "the holder won");
            vm.revertToState(snap);
        }
    }

    /// A large v4 fee distribution exercises the upper bits of the packed pots in both token orders.
    function test_I24_I25_largeBaseFeesRemainPayableAcrossBothRedemptions() public {
        _toInside(450);
        uint256 donation = uint128(type(int128).max);
        MockERC20 token = MockERC20(Currency.unwrap(base));
        token.mint(address(this), donation);
        token.approve(address(donateRouter), donation);
        donateRouter.donate(key, b0 ? donation : 0, b0 ? 0 : donation, "");

        (uint256 basePot,) = _removeShadow(lo, hi, liq, SHADOW);
        assertGt(basePot, type(uint120).max, "upper base bits exercised");
        _exerciseAs(holder, 0);
        assertEq(hook.receipt(id).lpBase, basePot, "shadow equals immutable pot");
        assertEq(hook.harnessSeries(id).unpaidBase, basePot, "initial per-series base ledger");

        uint256 outstanding = basePot;
        address[2] memory writers = [lpA, lpB];
        uint128[2] memory shares = [liqA, liqB];
        for (uint256 i; i < writers.length; ++i) {
            uint256 beforeBalance = token.balanceOf(writers[i]);
            vm.prank(writers[i]);
            hook.redeem(id);
            uint256 received = token.balanceOf(writers[i]) - beforeBalance;
            assertEq(received, FullMath.mulDiv(basePot, shares[i], liq), "proportional payment");
            outstanding -= received;
            assertEq(hook.harnessSeries(id).unpaidBase, outstanding, "balance after actual transfer");
            assertEq(hook.receipt(id).lpBase, basePot, "redeeming preserves closure pot");
        }
    }

    /// R1 (I18): knock-out; the shadow is removed right after the crossing swap.
    function test_I18_shadow_knockOut() public {
        _swapToDocTick(750);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut));
        (uint256 sb, uint256 sq) = _removeShadow(lo, hi, liq, SHADOW);
        _assertReceipt(id, sb, sq);
        assertEq(hook.lpVsPlain(id), int256(premium) - int256(hook.receipt(id).claimFunded), "premium - claim");
    }

    /// R1 (I18): lapse in the money; `lpVsPlain == premium`.
    function test_I18_shadow_lapse() public {
        _toInside(400);
        vm.warp(expiry);
        (uint256 sb, uint256 sq) = _removeShadow(lo, hi, liq, SHADOW);
        hook.close(id);
        _assertReceipt(id, sb, sq);
        assertEq(hook.lpVsPlain(id), int256(premium), "+premium");
    }

    /// R1 (I18): an unsold series; `lpVsPlain == 0`.
    function test_I18_shadow_unsold() public {
        (int24 l2, int24 h2) = _range(300, 800);
        (uint40 s2,,) = _schedule();
        vm.prank(curator);
        uint256 id2 = hook.openSeries(l2, h2, s2, s2 + 1 hours, s2 + 2 days, RESERVE_BPS, MAX_BASE);
        uint128 l = _liquidityFor(l2, h2, 1500e18);
        _deposit(lpC, id2, l);
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(l2, h2, int256(uint256(l)), SHADOW), "");
        vm.warp(s2 + 1 hours);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Void), "auction over, no bid");
        (uint256 sb, uint256 sq) = _removeShadow(l2, h2, l, SHADOW);
        hook.close(id2);
        _assertReceipt(id2, sb, sq);
        assertEq(hook.lpVsPlain(id2), 0, "0 for an unsold series");
        assertEq(hook.receipt(id2).lpBase, sb, "everything to the LP");
    }

    // ------------------------------------------------------------------------------------------------
    // R2 with the per-series ledger (I24) and the write-once fields (I25)
    // ------------------------------------------------------------------------------------------------

    uint256[6] internal gB;
    uint256[6] internal gQ;
    address[4] internal allLps;
    address internal holder2 = makeAddr("holder2");

    /// @dev I3, I24 for every series 1..n: the hook's ledgers equal the ghost ledgers and cover what is owed
    ///      within the dust bound (`n` LPs per series ever: 2).
    function _checkLedgers(uint256 n) internal view {
        for (uint256 i = 1; i <= n; ++i) {
            RangeCallHook.Series memory s = hook.harnessSeries(i);
            assertEq(s.unpaidBase, gB[i], "I24 base ledger");
            assertEq(s.unpaidQuote, gQ[i], "I24 quote ledger");
            uint256 owedB;
            uint256 owedQ;
            for (uint256 j; j < 4; ++j) {
                (uint128 sh, bool claimed) = hook.sharesOf(i, allLps[j]);
                if (sh == 0) continue;
                owedB += FullMath.mulDiv(s.lpBase, sh, s.liquidity);
                owedQ += FullMath.mulDiv(s.lpQuote, sh, s.liquidity);
                if (!claimed) owedQ += FullMath.mulDiv(s.premium, sh, s.liquidity);
            }
            if (s.status == IRangeCall.Status.KnockedOut && !s.claimPaid) owedQ += s.claimFunded;
            assertGe(s.unpaidQuote, owedQ, "I24 quote covers what is owed");
            assertLe(s.unpaidQuote - owedQ, 4, "I24 quote dust <= 2n");
            assertGe(s.unpaidBase, owedB, "I24 base covers what is owed");
            assertLe(s.unpaidBase - owedB, 2, "I24 base dust <= n");
        }
        _assertCustody(n);
    }

    function _gClosure(uint256 i) internal {
        IRangeCall.Receipt memory r = hook.receipt(i);
        gB[i] += r.lpBase;
        gQ[i] += r.lpQuote + (r.status == IRangeCall.Status.KnockedOut ? r.claimFunded : 0);
    }

    function _gBid(uint256 i, address to) internal {
        _prepareBidder(bidder);
        uint256 q0 = _erc20(quoteC, bidder);
        vm.prank(bidder);
        hook.bid(i, type(uint256).max, to);
        gQ[i] += q0 - _erc20(quoteC, bidder);
    }

    function _gRedeem(uint256 i, address lp) internal {
        (uint256 b0_, uint256 q0) = (_erc20(base, lp), _erc20(quoteC, lp));
        vm.prank(lp);
        hook.redeem(i);
        gB[i] -= _erc20(base, lp) - b0_;
        gQ[i] -= _erc20(quoteC, lp) - q0;
    }

    function _gPremium(uint256 i, address lp) internal {
        uint256 q0 = _erc20(quoteC, lp);
        vm.prank(lp);
        hook.claimPremium(i);
        gQ[i] -= _erc20(quoteC, lp) - q0;
    }

    function _openAt(int24 strikeDoc, int24 capDoc, address lp1, address lp2, uint256 tokens)
        internal
        returns (uint256 i)
    {
        i = _open(strikeDoc, capDoc);
        (int24 l, int24 h) = _range(strikeDoc, capDoc);
        uint128 L = _liquidityFor(l, h, tokens);
        _deposit(lp1, i, L * 2 / 3);
        _deposit(lp2, i, L - L * 2 / 3);
    }

    /// R2 (I18, I24, I25, I3): one curator, one series of each outcome (exercised, knocked out, unsold, lapsed),
    /// with a ghost ledger per series checked after every step. The record equals the sums of the receipts,
    /// with a negative `cumVsPlain`. The write-once fields do not change after closure, and `liquidity` is
    /// unchanged by every `redeem`.
    function test_I24_I25_I18_recordAndLedgers_overEveryOutcome() public {
        allLps = [lpA, lpB, lpC, lpD];
        gQ[1] = premium;
        _checkLedgers(1);

        // Series 2: [300, 800], sold to holder2.
        uint256 id2 = _openAt(300, 800, lpC, lpD, 1500e18);
        vm.warp(block.timestamp + 1 hours + 45 minutes);
        _gBid(id2, holder2);
        _checkLedgers(2);

        // Series 1 exercised (full purchase) at +400.
        _toInside(400);
        _exerciseAs(holder, type(uint128).max);
        _gClosure(1);
        _checkLedgers(2);
        RangeCallHook.Series memory frozen1 = hook.harnessSeries(1);
        _gPremium(1, lpA);
        _checkLedgers(2);
        _gRedeem(1, lpA);
        _checkLedgers(2);
        _gRedeem(1, lpB);
        _checkLedgers(2);

        // Series 2 knocked out at +850.
        _swapToDocTick(850);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.KnockedOut));
        _gClosure(id2);
        _checkLedgers(2);
        RangeCallHook.Series memory frozen2 = hook.harnessSeries(id2);
        _gRedeem(id2, lpC);
        _checkLedgers(2);
        uint256 q0 = _erc20(quoteC, holder2);
        vm.prank(holder2);
        hook.claim(id2);
        gQ[id2] -= _erc20(quoteC, holder2) - q0;
        _checkLedgers(2);
        _gPremium(id2, lpD);
        _gRedeem(id2, lpD);
        _checkLedgers(2);

        // Series 3 [1000, 1500] sold and lapsed out of the money; series 4 [1100, 1600] unsold.
        uint256 id3 = _openAt(1000, 1500, lpA, lpB, 1500e18);
        uint256 id4 = _openAt(1100, 1600, lpC, lpD, 1500e18);
        vm.warp(block.timestamp + 1 hours + 30 minutes);
        _gBid(id3, holder2);
        _checkLedgers(4);
        vm.warp(block.timestamp + 30 minutes);
        hook.close(id4);
        _gClosure(id4);
        _checkLedgers(4);
        _gRedeem(id4, lpC);
        _gRedeem(id4, lpD);
        _checkLedgers(4);
        vm.warp(hook.receipt(id3).expiry);
        hook.close(id3);
        _gClosure(id3);
        _checkLedgers(4);
        _gRedeem(id3, lpA);
        _gPremium(id3, lpB);
        _gRedeem(id3, lpB);
        _checkLedgers(4);

        // I25: write-once fields unchanged after every payout.
        _assertFrozen(frozen1, hook.harnessSeries(1));
        _assertFrozen(frozen2, hook.harnessSeries(id2));

        // R2: the record, rebuilt from the hook's events, equals the sums of the receipts.
        Tally memory rec = _tally(address(hook), vm.getRecordedLogs());
        assertEq(rec.opened, 4);
        assertEq(rec.sold, 3);
        assertEq(rec.unsold, 1);
        assertEq(rec.exercised, 1);
        assertEq(rec.knockedOut, 1);
        assertEq(rec.lapsed, 1);
        uint256[5] memory sums;
        int256 vs;
        for (uint256 i = 1; i <= 4; ++i) {
            IRangeCall.Receipt memory r = hook.receipt(i);
            sums[0] += r.notionalQuote;
            sums[1] += r.premium;
            sums[2] += r.claimFunded;
            sums[3] += r.baseBought;
            sums[4] += r.strikePaid;
            vs += r.lpVsPlain;
        }
        assertEq(rec.cumNotionalQuote, sums[0], "cumNotionalQuote");
        assertEq(rec.cumPremium, sums[1], "cumPremium");
        assertEq(rec.cumClaimFunded, sums[2], "cumClaimFunded");
        assertEq(rec.cumBaseBought, sums[3], "cumBaseBought");
        assertEq(rec.cumStrikePaid, sums[4], "cumStrikePaid");
        assertEq(rec.cumVsPlain, vs, "cumVsPlain");
        assertLt(rec.cumVsPlain, 0, "a losing record is recorded");
        assertGt(sums[3], 0, "a purchase is included");
        assertEq(hook.lpVsPlain(id3), int256(hook.receipt(id3).premium), "lapsed: +premium");
        assertEq(hook.lpVsPlain(id4), 0, "unsold: 0");
        for (uint256 i = 1; i <= 4; ++i) {
            _assertLensReceipt(i);
        }
    }

    /// The lens receipt equals the hook's former receipt (kept verbatim by the harness) in every phase before
    /// closure as well: an unknown id, a fresh `PreSale` series with and without deposits, the sold series
    /// untouched and inside its range with fees pending, and after a partial exercise.
    function test_lensReceipt_equalsHarnessReceipt_beforeAndAfterExercise() public {
        _assertLensReceipt(99);
        (int24 l2, int24 h2) = _range(300, 800);
        (uint40 s2,,) = _schedule();
        vm.prank(curator);
        uint256 id2 = hook.openSeries(l2, h2, s2, s2 + 1 hours, s2 + 2 days, RESERVE_BPS, MAX_BASE);
        _assertLensReceipt(id2);
        _deposit(lpC, id2, _liquidityFor(l2, h2, 1500e18));
        _assertLensReceipt(id2);
        _assertLensReceipt(id);
        _swapToDocTick(520);
        _swapToDocTick(320);
        _toInside(450);
        _assertLensReceipt(id);
        (uint256 x,) = _principal(lo, hi, liq);
        _exerciseAs(holder, uint128(x / 3));
        IRangeCall.Receipt memory r = lens.receipt(IRangeCall(address(hook)), id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.Exercised), "exercised");
        assertGt(r.baseBought, 0, "a purchase");
        assertTrue(r.claimPaid, "claim paid");
        _assertLensReceipt(id);
    }

    function _assertFrozen(RangeCallHook.Series memory a, RangeCallHook.Series memory b) internal pure {
        assertEq(a.liquidity, b.liquidity, "I25 liquidity");
        assertEq(a.base0, b.base0, "I25 base0");
        assertEq(a.notionalQuote, b.notionalQuote, "I25 notional");
        assertEq(a.premium, b.premium, "I25 premium");
        assertEq(a.claimFunded, b.claimFunded, "I25 claimFunded");
        assertEq(a.baseBought, b.baseBought, "I25 baseBought");
        assertEq(a.strikePaid, b.strikePaid, "I25 strikePaid");
        assertEq(a.lpBase, b.lpBase, "I25 lpBase");
        assertEq(a.lpQuote, b.lpQuote, "I25 lpQuote");
        assertEq(a.feeBase, b.feeBase, "I25 feeBase");
        assertEq(a.feeQuote, b.feeQuote, "I25 feeQuote");
        assertEq(a.closeSqrtPriceX96, b.closeSqrtPriceX96, "I25 close price");
        assertEq(a.closedAt, b.closedAt, "I25 closedAt");
        assertGt(a.liquidity, 0, "non-trivial");
    }

    // ------------------------------------------------------------------------------------------------
    // P2, P3
    // ------------------------------------------------------------------------------------------------

    /// @dev Exercise (a purchase of 100 tokens) at +400, then every payout; returns the amounts paid, in order.
    function _payouts() internal returns (uint256[7] memory p) {
        _toInside(400);
        uint256 q0 = _erc20(quoteC, holder);
        (p[0], p[1], p[2]) = _exerciseAs(holder, 100e18);
        p[3] = q0 - _erc20(quoteC, holder);
        vm.prank(lpA);
        p[4] = hook.claimPremium(id);
        vm.prank(lpA);
        (p[5],) = hook.redeem(id);
        vm.prank(lpB);
        (, p[6]) = hook.redeem(id);
    }

    function _donate(RangeCallDonor donor, uint256 n) internal {
        donor.donate(quoteC, address(hook), n, n + 1);
        donor.donate(base, address(hook), n + 2, n + 3);
        vm.prank(address(donor));
        MockERC20(Currency.unwrap(quoteC)).transfer(address(hook), n + 4);
        vm.prank(address(donor));
        MockERC20(Currency.unwrap(base)).transfer(address(hook), n + 5);
    }

    /// P2 (I3): claims minted to the hook, claims moved to it with an ERC-6909 transfer and plain ERC-20 sent
    /// to it, before the closure and again before the payouts, change no payout and block none; afterwards
    /// the hook's claims exceed the ledgers by exactly the donated claims.
    function test_I3_donationsChangeNoPayout() public {
        RangeCallDonor donor = new RangeCallDonor(manager);
        MockERC20(Currency.unwrap(base)).mint(address(donor), 1e30);
        MockERC20(Currency.unwrap(quoteC)).mint(address(donor), 1e30);

        uint256 snap = vm.snapshotState();
        uint256[7] memory clean = _payouts();
        vm.revertToState(snap);

        _donate(donor, 1e18);
        _toInside(400);
        uint256 q0 = _erc20(quoteC, holder);
        uint256[7] memory donated;
        (donated[0], donated[1], donated[2]) = _exerciseAs(holder, 100e18);
        donated[3] = q0 - _erc20(quoteC, holder);
        _donate(donor, 7);
        vm.prank(lpA);
        donated[4] = hook.claimPremium(id);
        vm.prank(lpA);
        (donated[5],) = hook.redeem(id);
        vm.prank(lpB);
        (, donated[6]) = hook.redeem(id);
        for (uint256 i; i < 7; ++i) {
            assertEq(donated[i], clean[i], "same payout");
            assertGt(clean[i], 0, "non-zero payout");
        }
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(_claims(quoteC) - s.unpaidQuote, (1e18 + 1e18 + 1) + (7 + 8), "quote claims: ledger + donations");
        assertEq(_claims(base) - s.unpaidBase, (1e18 + 2 + 1e18 + 3) + (9 + 10), "base claims: ledger + donations");
        assertEq(_erc20(quoteC, address(hook)), (1e18 + 4) + 11, "ERC-20 stays in the hook");
    }

    /// @dev Knock-out at +750, then every payout of a knocked-out series: the holder's claim, a premium
    ///      claim and two redemptions. `donor` gives the hook claims and ERC-20 before the knock-out and again
    ///      before the payouts when it is set.
    function _knockOutPayouts(RangeCallDonor donor) internal returns (uint256[5] memory p) {
        if (address(donor) != address(0)) _donate(donor, 1e18);
        _swapToDocTick(750);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        if (address(donor) != address(0)) _donate(donor, 7);
        uint256 q0 = _erc20(quoteC, holder);
        vm.prank(holder);
        p[0] = hook.claim(id);
        assertEq(_erc20(quoteC, holder) - q0, p[0], "claim received");
        vm.prank(lpA);
        p[1] = hook.claimPremium(id);
        vm.prank(lpA);
        (, p[2]) = hook.redeem(id);
        vm.prank(lpB);
        (p[3], p[4]) = hook.redeem(id);
    }

    /// P2 (I3) for a knock-out: donations before the knock-out and again before the payouts change neither
    /// the holder's claim nor any LP payout and block none; afterwards the hook's claims exceed the ledger by
    /// exactly the donated claims.
    function test_I3_donationsChangeNoKnockOutPayout() public {
        RangeCallDonor donor = new RangeCallDonor(manager);
        MockERC20(Currency.unwrap(base)).mint(address(donor), 1e30);
        MockERC20(Currency.unwrap(quoteC)).mint(address(donor), 1e30);
        uint256 snap = vm.snapshotState();
        uint256[5] memory clean = _knockOutPayouts(RangeCallDonor(address(0)));
        vm.revertToState(snap);
        uint256[5] memory donated = _knockOutPayouts(donor);
        for (uint256 i; i < 5; ++i) {
            assertEq(donated[i], clean[i], "same payout");
        }
        assertEq(clean[0], hook.receipt(id).claimFunded, "the claim is claimFunded");
        assertGt(clean[0], 0, "non-zero claim");
        assertGt(clean[1], 0, "non-zero premium share");
        assertGt(clean[2], 0, "non-zero quote share A");
        assertGt(clean[4], 0, "non-zero quote share B");
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(_claims(quoteC) - s.unpaidQuote, (1e18 + 1e18 + 1) + (7 + 8), "quote claims: ledger + donations");
        assertEq(_claims(base) - s.unpaidBase, (1e18 + 2 + 1e18 + 3) + (9 + 10), "base claims: ledger + donations");
    }

    /// P3 (I17): a knock-out without base fees (`lpBase == 0`): `redeem` makes no base transfer at all and pays
    /// the quote share.
    function test_I17_knockOutWithoutBaseFees_redeemMakesNoBaseTransfer() public {
        _swapToDocTick(750);
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.KnockedOut));
        assertEq(r.lpBase, 0, "no base in the pot");
        vm.recordLogs();
        vm.prank(lpA);
        (uint256 outB, uint256 outQ) = hook.redeem(id);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        for (uint256 i; i < logs.length; ++i) {
            assertTrue(logs[i].emitter != Currency.unwrap(base), "no base token event");
        }
        assertEq(outB, 0);
        assertEq(outQ, FullMath.mulDiv(r.lpQuote, liqA, liq) + FullMath.mulDiv(premium, liqA, liq), "quote share");
    }
}

contract RangeCallReceiptBase0Test is RangeCallReceiptTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallReceiptBase1Test is RangeCallReceiptTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
