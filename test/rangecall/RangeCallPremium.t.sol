// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {FullMath} from "v4-core/src/libraries/FullMath.sol";

/// @notice Premium custody and the pro-rata premium split (I17, I3, I24, I25 for the premium).
abstract contract RangeCallPremiumTest is RangeCallFixture {
    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;
    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");

    address[4] internal lps;
    uint128[4] internal shares;
    uint128 internal total;

    /// Background option A and the default series with four LPs: 1,000 tokens, 250 tokens plus 7 units,
    /// a single liquidity unit, and a very small LP of 1,000,003 units.
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        uint128 liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        lps = [lpA, lpB, lpC, lpD];
        shares = [liq, _liquidityFor(lo, hi, 250e18) + 7, uint128(1), uint128(1_000_003)];
        for (uint256 i; i < 4; ++i) {
            _deposit(lps[i], id, shares[i]);
            total += shares[i];
        }
    }

    function _unpaidQuote() internal view returns (uint256) {
        return hook.harnessSeries(id).unpaidQuote;
    }

    /// The premium is held as quote claims of exactly the price and split `floor(premium * shares / L)`
    /// to the wei: the single-unit LP gets 0 (no transfer), the very small LP a few wei, the dust left is
    /// below the number of LPs, and after every payout the claims equal the series' ledger.
    function test_premiumSplit_toTheWei_severalLps() public {
        vm.warp(start + 30 minutes);
        uint256 premium = _bid(bidder, id, holder);
        assertEq(_claims(quoteC), premium, "held as claims");
        assertEq(_unpaidQuote(), premium, "ledger");
        assertEq(hook.receipt(id).liquidity, total, "denominator");

        uint256 sum;
        uint256[4] memory expected;
        for (uint256 i; i < 4; ++i) {
            expected[i] = FullMath.mulDiv(premium, shares[i], total);
        }
        assertEq(expected[2], 0, "the single unit's share rounds to zero");
        assertGt(expected[3], 0, "the very small LP gets something");
        assertLt(expected[3], 1e12, "and it is very small");

        for (uint256 i; i < 4; ++i) {
            uint256 before = _erc20(quoteC, lps[i]);
            vm.expectEmit(true, true, false, true, address(hook));
            emit IRangeCall.PremiumClaimed(id, lps[i], expected[i]);
            vm.prank(lps[i]);
            uint256 paid = hook.claimPremium(id);
            assertEq(paid, expected[i], "floor(premium * shares / L)");
            assertEq(_erc20(quoteC, lps[i]) - before, expected[i], "received");
            sum += paid;
            assertEq(_unpaidQuote(), premium - sum, "ledger falls by the payout");
            assertEq(_claims(quoteC), _unpaidQuote(), "claims == ledger (I3)");
            (, bool claimed) = hook.sharesOf(id, lps[i]);
            assertTrue(claimed, "marked");
            vm.prank(lps[i]);
            vm.expectRevert(IRangeCall.AlreadyPaid.selector);
            hook.claimPremium(id);
        }
        assertLe(sum, premium, "never more than the premium");
        assertLt(premium - sum, 4, "dust below the number of LPs");
        assertEq(_erc20(quoteC, address(hook)), 0, "no ERC-20 in the hook");
        assertEq(hook.receipt(id).liquidity, total, "liquidity unchanged");
    }

    /// Every order of `claimPremium` and `redeem` across three LPs (all six orders of the LPs, and for each
    /// LP whether it claims the premium before redeeming or lets `redeem` include it) pays every LP the same
    /// amounts, each once; `liquidity` never changes.
    function test_I17_I25_premiumAndRedeem_everyOrder_identicalPayouts() public {
        vm.warp(start + 30 minutes);
        uint256 premium = _bid(bidder, id, holder);
        // Lapse and close: the LP pot is the whole position (below the range, no fees).
        vm.warp(expiry);
        hook.close(id);
        uint256 lpBase = _baseOut(lo, hi, total);
        assertEq(hook.receipt(id).lpBase, lpBase, "pot");

        uint8[3][6] memory orders = [[0, 1, 3], [0, 3, 1], [1, 0, 3], [1, 3, 0], [3, 0, 1], [3, 1, 0]];
        for (uint256 o; o < 6; ++o) {
            for (uint256 pattern; pattern < 8; ++pattern) {
                uint256 snap = vm.snapshotState();
                _runOrder(orders[o], pattern, premium, lpBase, 0);
                vm.revertToState(snap);
            }
        }
    }

    /// I17 with every pot non-zero: after a partial purchase with fees in both currencies (`lpBase`,
    /// `lpQuote`, `feeBase`, `feeQuote` all non-zero) every order of `claimPremium` and `redeem` pays each LP
    /// exactly `floor(lpBase * s / L)` base and `floor(lpQuote * s / L) + floor(premium * s / L)` quote, once.
    function test_I17_I25_premiumAndRedeem_everyOrder_afterExerciseWithFees() public {
        vm.warp(start + 30 minutes);
        uint256 premium = _bid(bidder, id, holder);
        _swapToDocTick(520);
        _swapToDocTick(320);
        _swapToDocTick(450);
        (uint256 x,) = _principal(lo, hi, total);
        _fundQuote(holder, 1e30);
        vm.prank(holder);
        hook.exercise(id, uint128(x / 2), 0, type(uint256).max, "");
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.Exercised), "exercised");
        assertGt(r.feeBase, 0, "base fees");
        assertGt(r.feeQuote, 0, "quote fees");
        assertGt(r.lpBase, r.feeBase, "base pot beyond fees");
        assertGt(r.lpQuote, r.feeQuote, "quote pot beyond fees");

        uint8[3][6] memory orders = [[0, 1, 3], [0, 3, 1], [1, 0, 3], [1, 3, 0], [3, 0, 1], [3, 1, 0]];
        for (uint256 o; o < 6; ++o) {
            for (uint256 pattern; pattern < 8; ++pattern) {
                uint256 snap = vm.snapshotState();
                _runOrder(orders[o], pattern, premium, r.lpBase, r.lpQuote);
                vm.revertToState(snap);
            }
        }
    }

    /// `claimPremium` on an unsold series reverts with `WrongPhase(Unsold)`: there is no premium.
    function test_claimPremium_unsold_reverts() public {
        vm.warp(end);
        hook.close(id);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Unsold), "unsold");
        vm.prank(lpA);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Unsold));
        hook.claimPremium(id);
    }

    /// @dev The three pots every LP is paid from.
    struct Pots {
        uint256 premium;
        uint256 lpBase;
        uint256 lpQuote;
    }

    function _runOrder(uint8[3] memory order, uint256 pattern, uint256 premium, uint256 lpBase, uint256 lpQuote)
        internal
    {
        Pots memory p = Pots(premium, lpBase, lpQuote);
        uint256 paidQuote;
        uint256 paidBase;
        for (uint256 k; k < 3; ++k) {
            (uint256 q, uint256 b) = _payLp(order[k], (pattern >> k) & 1 == 1, p);
            paidQuote += q;
            paidBase += b;
            RangeCallHook.Series memory s = hook.harnessSeries(id);
            assertEq(s.unpaidQuote, p.premium + p.lpQuote - paidQuote, "quote ledger");
            assertEq(s.unpaidBase, p.lpBase - paidBase, "base ledger");
            assertEq(_claims(quoteC), s.unpaidQuote, "quote claims == ledger");
            assertEq(_claims(base), s.unpaidBase, "base claims == ledger");
        }
        // lpC (one unit) has not acted; what is left is its share plus dust.
        uint256 owedC = FullMath.mulDiv(p.premium, shares[2], total) + FullMath.mulDiv(p.lpQuote, shares[2], total);
        assertLt(p.premium + p.lpQuote - paidQuote - owedC, 8, "quote dust: under the number of LPs per pot, two pots");
        assertLt(p.lpBase - paidBase - FullMath.mulDiv(p.lpBase, shares[2], total), 4, "base dust");
        assertGt(paidQuote, 0, "paid");
        assertGt(paidBase, 0, "paid");
    }

    /// @dev LP `i` claims the premium first or not, then redeems; asserts and returns what it received.
    function _payLp(uint256 i, bool premiumFirst, Pots memory p) internal returns (uint256 expQ, uint256 expB) {
        address lp = lps[i];
        uint256 q = _erc20(quoteC, lp);
        uint256 b = _erc20(base, lp);
        if (premiumFirst) {
            vm.prank(lp);
            hook.claimPremium(id);
        }
        vm.prank(lp);
        hook.redeem(id);
        vm.prank(lp);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.claimPremium(id);
        expQ = FullMath.mulDiv(p.premium, shares[i], total) + FullMath.mulDiv(p.lpQuote, shares[i], total);
        expB = FullMath.mulDiv(p.lpBase, shares[i], total);
        assertEq(_erc20(quoteC, lp) - q, expQ, "premium and quote share, in any order");
        assertEq(_erc20(base, lp) - b, expB, "base share, in any order");
        assertEq(hook.receipt(id).liquidity, total, "liquidity unchanged by redeem");
    }
}

contract RangeCallPremiumBase0Test is RangeCallPremiumTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallPremiumBase1Test is RangeCallPremiumTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
