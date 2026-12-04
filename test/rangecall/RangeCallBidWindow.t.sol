// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallBidWindow} from "../../script/RangeCallBidWindow.s.sol";

contract BidWindowHarness is RangeCallBidWindow {
    function preview(IRangeCall hook, uint256 id, Window memory w, uint256 budget, address recipient)
        external
        returns (Plan memory)
    {
        return _plan(hook, id, w, budget, recipient);
    }
}

contract RangeCallBidWindowTest is RangeCallFixture {
    BidWindowHarness private planner;
    RangeCallBidWindow.Window private window;
    uint256 private id;

    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function setUp() public override {
        super.setUp();
        planner = new BidWindowHarness();
        (window.start, window.end,) = _schedule();
        id = _open(STRIKE, CAP);
        _deposit(lpA, id, 100_000e18);
    }

    function _preview(uint256 budget) private returns (RangeCallBidWindow.Plan memory) {
        return planner.preview(hook, id, window, budget, lpB);
    }

    function test_firstAffordable_matchesActualBidOneSecondApart() public {
        uint256 observed = uint256(window.start) + 5;
        uint256 target = uint256(window.start) + 101;
        vm.warp(target);
        (uint256 budget,,,,) = hook.quote(id);
        vm.warp(observed);
        RangeCallBidWindow.Plan memory p = _preview(budget);
        assertEq(vm.getBlockTimestamp(), observed);
        assertTrue(p.distancePasses);
        assertEq(p.first, target);
        assertEq(p.next, target);
        assertEq(p.nextPrice, budget);
        assertEq(p.bidData, abi.encodeCall(IRangeCall.bid, (id, budget, lpB)));
        assertEq(uint256(hook.phase(id)), uint256(IRangeCall.Phase.Auction));

        _prepareBidder(lpB);
        vm.warp(target - 1);
        vm.expectRevert(IRangeCall.PriceAboveMax.selector);
        vm.prank(lpB);
        hook.bid(id, budget, lpB);
        vm.warp(target);
        vm.prank(lpB);
        (bool success, bytes memory result) = address(hook).call(p.bidData);
        assertTrue(success);
        assertEq(abi.decode(result, (uint256)), budget);
    }

    function test_firstAlreadyPassed_lastSecondAndClosedAuction() public {
        vm.warp(uint256(window.start) + 30);
        RangeCallBidWindow.Plan memory p = _preview(type(uint256).max);
        assertEq(p.first, window.start);
        assertEq(p.next, uint256(window.start) + 31);
        vm.warp(window.end - 1);
        p = _preview(type(uint256).max);
        assertEq(p.first, window.start);
        assertEq(p.next, 0);
        assertEq(p.bidData.length, 0);
        vm.warp(window.end);
        vm.expectRevert(abi.encodeWithSelector(RangeCallBidWindow.Unavailable.selector, IRangeCall.Phase.Void));
        planner.preview(hook, id, window, type(uint256).max, lpB);
    }

    function test_preAuctionLotCanGrow_lastSecondBudgetIsInclusive() public {
        RangeCallBidWindow.Plan memory beforeDeposit = _preview(type(uint256).max);
        assertTrue(beforeDeposit.preAuction);
        _deposit(lpA, id, 10_000e18);
        RangeCallBidWindow.Plan memory p = _preview(beforeDeposit.lastPrice);
        assertGt(p.lastPrice, beforeDeposit.lastPrice);
        assertEq(p.first, 0);
        assertEq(p.bidData.length, 0);
        p = _preview(p.lastPrice);
        assertEq(p.first, window.end - 1);
        assertEq(p.nextPrice, p.lastPrice);
    }

    function test_affordableButCurrentlyTooCloseToStrike() public {
        _addBackground(key, 30_000e18);
        vm.warp(window.start);
        _swapToDocTick(180);
        RangeCallBidWindow.Plan memory p = _preview(type(uint256).max);
        assertFalse(p.distancePasses);
        assertEq(p.first, window.start);
        assertGt(p.bidData.length, 0);
        vm.expectRevert(IRangeCall.TooCloseToStrike.selector);
        hook.bid(id, type(uint256).max, lpB);

        _swapToDocTick(220);
        vm.expectRevert(abi.encodeWithSelector(RangeCallBidWindow.Unavailable.selector, IRangeCall.Phase.Void));
        planner.preview(hook, id, window, type(uint256).max, lpB);
    }

    function test_flatQuotes_noAffordableSecondOrFirstSecond() public {
        vm.mockCall(address(hook), abi.encodeCall(IRangeCall.quote, (id)), abi.encode(12, 0, 0, 0, true));
        RangeCallBidWindow.Plan memory p = _preview(11);
        assertEq(p.first, 0);
        p = _preview(12);
        assertEq(p.first, window.start);
        assertEq(p.nextPrice, 12);
        assertEq(p.lastPrice, 12);
    }

    function test_soldSeriesAndUnexpectedProbeFailClosed() public {
        vm.warp(window.start);
        bytes memory unexpected = abi.encodeWithSelector(IRangeCall.ZeroAmount.selector);
        vm.mockCallRevert(address(hook), abi.encodeCall(IRangeCall.bid, (id, 0, lpB)), unexpected);
        vm.expectRevert(abi.encodeWithSelector(RangeCallBidWindow.UnexpectedProbeResult.selector, unexpected));
        planner.preview(hook, id, window, type(uint256).max, lpB);
        vm.clearMockedCalls();
        _bid(lpB, id, lpB);
        vm.expectRevert(abi.encodeWithSelector(RangeCallBidWindow.Unavailable.selector, IRangeCall.Phase.Live));
        planner.preview(hook, id, window, type(uint256).max, lpB);
    }

    function test_zeroRecipient_andUnfundedLot() public {
        vm.expectRevert(IRangeCall.ZeroAddress.selector);
        planner.preview(hook, id, window, 1, address(0));
        uint256 emptyId = _open(STRIKE + 10, CAP + 10);
        vm.expectRevert(RangeCallBidWindow.NoFundedAuction.selector);
        planner.preview(hook, emptyId, window, 1, lpB);
    }
}
