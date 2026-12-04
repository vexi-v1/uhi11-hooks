// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {stdError} from "forge-std/StdError.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";


/// @notice The right: an ERC-6909 token of supply one per series (G1, L10 parts, I11, I21).
abstract contract RangeCallRightTest is RangeCallFixture {
    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    uint128 internal liq;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;
    uint256 internal premium;

    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");
    address internal alice = makeAddr("alice");
    address internal bob = makeAddr("bob");
    address internal carol = makeAddr("carol");
    address internal operator = makeAddr("operator");
    address internal spender = makeAddr("spender");
    address internal stranger = makeAddr("stranger");

    /// Background option A, the default series with one LP, sold at half time with the right sent to
    /// `holder` (not to the bidder).
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        assertEq(hook.balanceOf(holder, id), 0, "no right before the sale");
        _deposit(lpA, id, liq);
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
    }

    function _move(address from, address to, uint256 amount) internal {
        vm.prank(from);
        hook.transfer(to, id, amount);
    }

    /// Supply one; `transfer` needs amount 1, a non-zero receiver and the owner as sender.
    function test_I21_right_supplyAndTransfer() public {
        assertEq(hook.balanceOf(holder, id), 1, "holder owns it");
        assertEq(hook.balanceOf(bidder, id), 0, "the bidder does not");
        assertEq(hook.balanceOf(address(0), id), 0, "zero address owns nothing");
        assertEq(hook.balanceOf(holder, id + 1), 0, "no other id");

        vm.startPrank(holder);
        vm.expectRevert(IRangeCall.InvalidRightAmount.selector);
        hook.transfer(alice, id, 0);
        vm.expectRevert(IRangeCall.InvalidRightAmount.selector);
        hook.transfer(alice, id, 2);
        vm.expectRevert(IRangeCall.ZeroAddress.selector);
        hook.transfer(address(0), id, 1);
        vm.stopPrank();
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transfer(alice, id, 1);

        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Transfer(holder, holder, alice, id, 1);
        vm.prank(holder);
        assertTrue(hook.transfer(alice, id, 1));
        assertEq(hook.balanceOf(alice, id), 1, "moved");
        assertEq(hook.balanceOf(holder, id), 0, "supply stays one");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transfer(bob, id, 1);
    }

    /// Operators and allowances may move the right; an allowance is spent; without either `transferFrom`
    /// fails. ERC-165 reports ERC-6909.
    function test_right_operatorAndAllowance() public {
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.OperatorSet(holder, operator, true);
        vm.prank(holder);
        hook.setOperator(operator, true);
        assertTrue(hook.isOperator(holder, operator));
        vm.prank(operator);
        hook.transferFrom(holder, alice, id, 1);
        assertEq(hook.balanceOf(alice, id), 1, "operator moved it");

        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Approval(alice, spender, id, 1);
        vm.prank(alice);
        hook.approve(spender, id, 1);
        assertEq(hook.allowance(alice, spender, id), 1);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Transfer(spender, alice, bob, id, 1);
        vm.prank(spender);
        hook.transferFrom(alice, bob, id, 1);
        assertEq(hook.balanceOf(bob, id), 1, "spender moved it");
        assertEq(hook.allowance(alice, spender, id), 0, "allowance spent");

        // No allowance, no operator: the transfer fails.
        vm.prank(spender);
        vm.expectRevert(stdError.arithmeticError);
        hook.transferFrom(bob, carol, id, 1);
        // The old operator of `holder` cannot move a right `holder` no longer owns.
        vm.prank(operator);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transferFrom(holder, carol, id, 1);
        // An unlimited allowance is not spent.
        vm.prank(bob);
        hook.approve(spender, id, type(uint256).max);
        vm.prank(spender);
        hook.transferFrom(bob, carol, id, 1);
        assertEq(hook.allowance(bob, spender, id), type(uint256).max, "unlimited");
        assertEq(hook.balanceOf(carol, id), 1);

        assertTrue(hook.supportsInterface(0x01ffc9a7), "ERC-165");
        assertTrue(hook.supportsInterface(0x0f632fb3), "ERC-6909");
        assertFalse(hook.supportsInterface(0xffffffff));
    }

    /// Only the owner of the right can act: `exercise` and `claim` check the owner first. The owner passes
    /// that check and reaches the exercise itself, here a cash-only call below the strike, which reverts
    /// with `NothingToExercise`. The bidder who paid is not the owner; after a transfer the previous owner
    /// is not either.
    function test_onlyTheHolderActs() public {
        bytes4 nothing = IRangeCall.NothingToExercise.selector;
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(holder);
        vm.expectRevert(nothing);
        hook.exercise(id, 0, 0, type(uint256).max, "");
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.claim(id);

        _move(holder, alice, 1);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(alice);
        vm.expectRevert(nothing);
        hook.exercise(id, 0, 0, type(uint256).max, "");
    }

    /// Only the owner itself may exercise or claim (§5.4, Q4): an ERC-6909 operator of the owner and a
    /// spender with an allowance for the right both revert with `NotHolder`, for `exercise` while live and
    /// for `claim` after a knock-out. The owner then claims.
    function test_I11_operatorAndSpender_cannotExerciseOrClaim() public {
        vm.startPrank(holder);
        hook.setOperator(operator, true);
        hook.approve(spender, id, 1);
        vm.stopPrank();
        assertTrue(hook.isOperator(holder, operator), "operator set");
        assertEq(hook.allowance(holder, spender, id), 1, "allowance set");
        _swapToDocTick(400);
        address[2] memory agents = [operator, spender];
        for (uint256 i; i < 2; ++i) {
            vm.prank(agents[i]);
            vm.expectRevert(IRangeCall.NotHolder.selector);
            hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
            vm.prank(agents[i]);
            vm.expectRevert(IRangeCall.NotHolder.selector);
            hook.exercise(id, 0, 0, 0, "");
        }
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        _swapToDocTick(800);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        for (uint256 i; i < 2; ++i) {
            vm.prank(agents[i]);
            vm.expectRevert(IRangeCall.NotHolder.selector);
            hook.claim(id);
        }
        assertEq(hook.balanceOf(holder, id), 1, "the owner still holds it");
        uint256 claimFunded = hook.receipt(id).claimFunded;
        assertGt(claimFunded, 0);
        vm.prank(holder);
        assertEq(hook.claim(id), claimFunded, "the owner claims");
    }

    /// L10 and I13 with a real sale: a knocked-out right can be transferred while its claim is unpaid, only
    /// its owner claims, exactly `claimFunded`, once; afterwards the right does not exist. A knocked-out
    /// right cannot be exercised. LPs then collect the premium and the pot.
    function test_knockedOutRight_transferBeforeClaim_notAfter() public {
        vm.recordLogs();
        _swapToDocTick(800);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        uint256 base0 = _baseOut(lo, hi, liq);
        uint256 notional = _strikeQuote(lo, hi, base0);
        uint256 y = _fullY(lo, hi, liq);
        uint256 cap = _capQuote(lo, hi, base0);
        uint256 expectedClaim = y - notional < cap ? y - notional : cap;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(s.claimFunded, expectedClaim, "claimFunded");
        assertGt(expectedClaim, 0, "a real claim");
        assertEq(hook.balanceOf(holder, id), 1, "supply one while the claim is unpaid");
        assertEq(
            _tally(address(hook), vm.getRecordedLogs()).cumVsPlain, int256(premium) - int256(expectedClaim), "record"
        );

        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);

        _move(holder, alice, 1);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);

        uint256 before = _erc20(quoteC, alice);
        vm.expectEmit(true, true, true, true, address(hook));
        emit IRangeCall.Transfer(alice, alice, address(0), id, 1);
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.ClaimPaid(id, alice, expectedClaim);
        vm.prank(alice);
        assertEq(hook.claim(id), expectedClaim, "claim");
        assertEq(_erc20(quoteC, alice) - before, expectedClaim, "paid to the owner");
        assertEq(hook.balanceOf(alice, id), 0, "burned");
        assertTrue(hook.receipt(id).claimPaid, "claimPaid");

        vm.prank(alice);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.prank(alice);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transfer(bob, id, 1);

        // The LP collects its premium in status KnockedOut, then the pot.
        vm.prank(lpA);
        assertEq(hook.claimPremium(id), premium, "single LP: the whole premium");
        s = hook.harnessSeries(id);
        vm.prank(lpA);
        (uint256 baseOut, uint256 quoteOut) = hook.redeem(id);
        assertEq(baseOut, s.lpBase, "base pot");
        assertEq(quoteOut, s.lpQuote, "quote pot");
        assertEq(_claims(currency0) + _claims(currency1), 0, "everything paid");
        assertEq(hook.harnessSeries(id).unpaidQuote, 0, "ledger quote");
        assertEq(hook.harnessSeries(id).unpaidBase, 0, "ledger base");
    }

    /// I12/I21: at expiry the right can no longer move or act; `close` burns it.
    function test_lapsedRight_cannotMove_closeBurnsIt() public {
        vm.warp(expiry - 1);
        uint256 snap = vm.snapshotState();
        _move(holder, alice, 1);
        assertEq(hook.balanceOf(alice, id), 1, "movable one second before expiry");
        vm.revertToState(snap);

        vm.warp(expiry);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Lapsed));
        assertEq(hook.balanceOf(holder, id), 1, "still owned while lapsed");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.RightNotTransferable.selector);
        hook.transfer(alice, id, 1);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Lapsed));
        hook.claim(id);

        hook.close(id);
        assertEq(hook.balanceOf(holder, id), 0, "burned by close");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.transfer(alice, id, 1);
    }
}

contract RangeCallRightBase0Test is RangeCallRightTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallRightBase1Test is RangeCallRightTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
