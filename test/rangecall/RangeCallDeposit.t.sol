// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

/// @notice Deposits and withdrawals before the auction: exact base amounts, shares and every revert.
abstract contract RangeCallDepositTest is RangeCallFixture {
    uint256 internal id;
    int24 internal lo;
    int24 internal hi;

    /// Opens the default series.
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        id = _open(STRIKE, CAP);
    }

    struct Lp {
        address who;
        uint128 liquidity;
        uint256 paid;
    }

    function _depositChecked(address lp, uint128 liquidity, uint128 totalBefore) internal returns (uint256 baseIn) {
        _prepareLp(lp);
        uint256 expected = _baseIn(lo, hi, liquidity);
        uint256 lpBefore = _erc20(base, lp);
        uint256 pmBefore = _erc20(base, address(manager));
        (uint128 sharesBefore,) = hook.sharesOf(id, lp);
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.Deposited(id, lp, liquidity, expected);
        vm.prank(lp);
        baseIn = hook.deposit(id, liquidity, type(uint256).max);
        assertEq(baseIn, expected, "baseIn");
        assertEq(lpBefore - _erc20(base, lp), expected, "lp paid");
        assertEq(_erc20(base, address(manager)) - pmBefore, expected, "pool received");
        (uint128 shares,) = hook.sharesOf(id, lp);
        assertEq(shares, sharesBefore + liquidity, "shares");
        assertEq(hook.receipt(id).liquidity, totalBefore + liquidity, "series liquidity");
        assertEq(_positionLiquidity(id), totalBefore + liquidity, "pool position liquidity");
    }

    function _withdrawChecked(address lp, uint128 liquidity, uint128 totalBefore) internal returns (uint256 baseOut) {
        uint256 expected = _baseOut(lo, hi, liquidity);
        uint256 lpBefore = _erc20(base, lp);
        (uint128 sharesBefore,) = hook.sharesOf(id, lp);
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.Withdrawn(id, lp, liquidity, expected);
        vm.prank(lp);
        baseOut = hook.withdraw(id, liquidity);
        assertEq(baseOut, expected, "baseOut");
        assertEq(_erc20(base, lp) - lpBefore, expected, "lp received");
        (uint128 shares,) = hook.sharesOf(id, lp);
        assertEq(shares, sharesBefore - liquidity, "shares");
        assertEq(hook.receipt(id).liquidity, totalBefore - liquidity, "series liquidity");
        assertEq(_positionLiquidity(id), totalBefore - liquidity, "pool position liquidity");
    }

    function _assertHookHoldsNothing() internal view {
        assertEq(_erc20(currency0, address(hook)), 0, "hook erc20 0");
        assertEq(_erc20(currency1, address(hook)), 0, "hook erc20 1");
        assertEq(_claims(currency0), 0, "hook claims 0");
        assertEq(_claims(currency1), 0, "hook claims 1");
    }

    /// Several LPs, one of them a single liquidity unit and one tiny; deposits and withdrawals to the wei.
    function test_depositWithdraw_severalLps_exactToTheWei() public {
        Lp[4] memory lps;
        lps[0] = Lp(lpA, _liquidityFor(lo, hi, 1000e18), 0);
        lps[1] = Lp(lpB, _liquidityFor(lo, hi, 250e18) + 7, 0);
        lps[2] = Lp(lpC, 1, 0); // a single liquidity unit
        lps[3] = Lp(lpD, 1_000_003, 0); // a very small LP
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Open));

        // The rounding the test relies on really happens: one unit costs one wei and returns nothing.
        assertEq(_baseIn(lo, hi, 1), 1, "one unit costs 1 wei");
        assertEq(_baseOut(lo, hi, 1), 0, "one unit returns 0");

        uint256 pmBefore = _erc20(base, address(manager));
        uint128 total;
        uint256 totalIn;
        for (uint256 i; i < 4; ++i) {
            lps[i].paid = _depositChecked(lps[i].who, lps[i].liquidity, total);
            total += lps[i].liquidity;
            totalIn += lps[i].paid;
            assertGt(lps[i].paid, 0, "every deposit pays something");
        }
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Open), "still open");
        _assertHookHoldsNothing();

        // A partial withdrawal, then everyone leaves completely.
        uint256 totalOut;
        uint128 half = lps[0].liquidity / 2;
        uint256 outA1 = _withdrawChecked(lpA, half, total);
        total -= half;
        totalOut += outA1;
        uint256 outA2 = _withdrawChecked(lpA, lps[0].liquidity - half, total);
        total -= lps[0].liquidity - half;
        totalOut += outA2;
        assertLe(lps[0].paid - (outA1 + outA2), 2, "A loses at most two rounding wei");

        for (uint256 i = 1; i < 4; ++i) {
            uint256 out = _withdrawChecked(lps[i].who, lps[i].liquidity, total);
            total -= lps[i].liquidity;
            totalOut += out;
            assertLe(lps[i].paid - out, 1, "one rounding wei per LP");
        }
        assertEq(total, 0);
        assertEq(_positionLiquidity(id), 0, "position empty");
        assertEq(hook.receipt(id).liquidity, 0, "series empty");
        // Only rounding dust stays in the PoolManager; the hook holds nothing.
        assertEq(_erc20(base, address(manager)) - pmBefore, totalIn - totalOut, "dust in the pool");
        _assertHookHoldsNothing();
    }

    /// `maxBaseIn` one wei below the cost reverts with `BaseInAboveMax`; exactly the cost succeeds.
    function test_deposit_maxBaseIn() public {
        _prepareLp(lpA);
        uint128 liquidity = _liquidityFor(lo, hi, 100e18);
        uint256 expected = _baseIn(lo, hi, liquidity);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.BaseInAboveMax.selector);
        hook.deposit(id, liquidity, expected - 1);
        vm.prank(lpA);
        assertEq(hook.deposit(id, liquidity, expected), expected);
    }

    /// `LotTooLarge`: one liquidity unit over the room reverts, exactly the room succeeds.
    function test_I16_deposit_lotTooLarge_atTheBoundary() public {
        uint128 room = _liquidityFor(lo, hi, MAX_BASE);
        while (_baseOut(lo, hi, room + 1) <= MAX_BASE) room++;
        while (_baseOut(lo, hi, room) > MAX_BASE) room--;
        assertLe(_baseOut(lo, hi, room), MAX_BASE);
        assertGt(_baseOut(lo, hi, room + 1), MAX_BASE);

        uint128 first = room / 3;
        _deposit(lpA, id, first);
        _prepareLp(lpB);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        hook.deposit(id, room - first + 1, type(uint256).max);
        _deposit(lpB, id, room - first);
        assertEq(hook.receipt(id).liquidity, room);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        hook.deposit(id, 1, type(uint256).max);
    }

    /// S5 (I16, I22, known limit 8): LP A fills the series up to `maxBase`, so LP B's deposit reverts with
    /// `LotTooLarge`; A withdraws everything one second before the cut-off; B deposits during the cut-off
    /// window and that deposit is sold in the auction; A cannot withdraw after the cut-off.
    function test_I16_I22_S5_squattingTheRoomUnderMaxBase() public {
        uint128 room = _liquidityFor(lo, hi, MAX_BASE);
        while (_baseOut(lo, hi, room + 1) <= MAX_BASE) room++;
        while (_baseOut(lo, hi, room) > MAX_BASE) room--;
        _deposit(lpA, id, room);
        uint128 lB = _liquidityFor(lo, hi, 1000e18);
        _prepareLp(lpB);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        hook.deposit(id, lB, type(uint256).max);

        uint256 start = hook.harnessSeries(id).auctionStart;
        uint256 cutoff = hook.WITHDRAW_CUTOFF();
        vm.warp(start - cutoff - 1);
        vm.prank(lpA);
        assertEq(hook.withdraw(id, room), _baseOut(lo, hi, room), "A leaves with everything");
        assertEq(hook.receipt(id).liquidity, 0, "the room is free again");

        vm.warp(start - cutoff);
        _deposit(lpB, id, lB);
        _deposit(lpA, id, 1000);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.WithdrawClosed.selector);
        hook.withdraw(id, 1000);

        vm.warp(start + 30 minutes);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "B's lot is in the auction");
        _bid(makeAddr("bidder"), id, makeAddr("holder"));
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "sold");
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(r.liquidity, lB + 1000, "the lot is B's deposit plus A's late one");
        assertEq(r.base0, _baseOut(lo, hi, lB + 1000), "base0");
        (uint128 sharesB,) = hook.sharesOf(id, lpB);
        assertEq(sharesB, lB, "B's shares were sold");
        vm.prank(lpA);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.withdraw(id, 1000);
    }

    /// Withdrawals stop at `auctionStart - WITHDRAW_CUTOFF`; deposits continue until `auctionStart`; both stop in `Auction`.
    function test_I22_withdraw_cutoff_and_auction() public {
        uint128 liquidity = _liquidityFor(lo, hi, 1000e18);
        _deposit(lpA, id, liquidity);
        uint256 start = block.timestamp + 1 hours;
        uint256 cutoff = hook.WITHDRAW_CUTOFF();
        assertEq(cutoff, 30 minutes);

        vm.warp(start - cutoff - 1);
        vm.prank(lpA);
        hook.withdraw(id, 1);

        vm.warp(start - cutoff);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.WithdrawClosed.selector);
        hook.withdraw(id, 1);
        // Deposits stay open during the cut-off window.
        _deposit(lpB, id, 1000);

        vm.warp(start);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Auction), "lot at or above the minimum");
        bytes memory wrong = abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.Auction);
        vm.prank(lpA);
        vm.expectRevert(wrong);
        hook.withdraw(id, 1);
        vm.prank(lpB);
        vm.expectRevert(wrong);
        hook.deposit(id, 1, type(uint256).max);
    }

    /// A lot below `minLotQuote` is `Void` from `auctionStart`.
    function test_smallLot_isVoidAtAuctionStart() public {
        _deposit(lpA, id, _liquidityFor(lo, hi, 10e18));
        vm.warp(block.timestamp + 1 hours);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Void));
        vm.prank(lpA);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.Void));
        hook.deposit(id, 1, type(uint256).max);
    }

    /// `InsufficientShares`, `ZeroAmount` and `WrongPhase(None)`.
    function test_withdraw_insufficientShares_and_zero() public {
        uint128 liquidity = _liquidityFor(lo, hi, 10e18);
        _deposit(lpA, id, liquidity);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.InsufficientShares.selector);
        hook.withdraw(id, liquidity + 1);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.InsufficientShares.selector);
        hook.withdraw(id, 1);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.ZeroAmount.selector);
        hook.withdraw(id, 0);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.ZeroAmount.selector);
        hook.deposit(id, 0, type(uint256).max);
        vm.prank(lpA);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.None));
        hook.deposit(99, 1, type(uint256).max);
    }

    /// Entering the range voids the series: deposit and withdraw then revert with `WrongPhase(Void)`.
    function test_enteredRange_blocksDepositAndWithdraw() public {
        uint128 liquidity = _liquidityFor(lo, hi, 1000e18);
        _deposit(lpA, id, liquidity);
        _addBackground(key, 20 * liquidity);
        _swapToDocTick(400);
        assertTrue(_entered(_tick(), lo, hi), "entered");
        _swapToDocTick(0);
        assertFalse(_entered(_tick(), lo, hi), "back below the strike");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Void));
        bytes memory wrong = abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.Void);
        vm.prank(lpA);
        vm.expectRevert(wrong);
        hook.withdraw(id, 1);
        vm.prank(lpA);
        vm.expectRevert(wrong);
        hook.deposit(id, 1, type(uint256).max);
    }

    /// Fee growth inside the range is a second, independent witness of trading (harness clears the flag).
    function test_feeGrowthWitness_voidsWithoutTheFlag() public {
        uint128 liquidity = _liquidityFor(lo, hi, 1000e18);
        _deposit(lpA, id, liquidity);
        _addBackground(key, 20 * liquidity);
        _swapToDocTick(400);
        _swapToDocTick(0);
        hook.harnessSetMode(id, 1); // back to PreSale
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Void), "fee growth changed");
    }

    /// S3: the defensive `UnexpectedDelta` of `deposit`, reached through the harness: a series with zero
    /// liquidity, a swap into the middle of the range, the harness clears `Entered`.
    function test_deposit_unexpectedDelta_throughHarness() public {
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
        _swapToDocTick(400);
        assertEq(hook.harnessWatch().mode0, 2, "entered");
        hook.harnessSetMode(id, 1);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Open), "looks open");
        _prepareLp(lpA);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.UnexpectedDelta.selector);
        hook.deposit(id, 1e18, type(uint256).max);
    }
}

contract RangeCallDepositBase0Test is RangeCallDepositTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallDepositBase1Test is RangeCallDepositTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
