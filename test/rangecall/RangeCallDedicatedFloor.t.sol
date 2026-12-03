// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

abstract contract RangeCallDedicatedFloorTest is RangeCallFixture {
    uint128 constant WRITER = 1_000_000_000;
    uint128 constant CAP_BASE = 23_960_322;
    address buyer = makeAddr("floor buyer");
    uint40 start;
    uint40 end;
    uint40 expiry;

    function setUp() public override {
        super.setUp();
        _useHookWithMinLot(2, 1e6);
        (start, end, expiry) = _schedule();
    }

    function _series(uint16 bps) internal returns (uint256) {
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        assertEq(_baseOut(lo, hi, WRITER + 14), CAP_BASE);
        assertEq(_baseOut(lo, hi, WRITER + 15), CAP_BASE + 1);
        vm.prank(curator);
        return hook.openSeries(lo, hi, start, end, expiry, bps, CAP_BASE);
    }

    function test_capControlsLotSizeAndCuratorCanOpenWithoutReservingWriterAddress() public {
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        vm.expectRevert(IRangeCall.NotCurator.selector);
        vm.prank(lpA);
        hook.openSeries(lo, hi, start, end, expiry, 20, CAP_BASE);
        uint256 id = _series(20);
        _deposit(lpB, id, 15);
        _prepareLp(lpA);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        vm.prank(lpA);
        hook.deposit(id, WRITER, CAP_BASE + 1);
        (uint128 shares,) = hook.sharesOf(id, lpA);
        assertEq(shares, 0);
        vm.prank(lpB);
        hook.withdraw(id, 15);
        _deposit(lpA, id, WRITER);
    }

    function test_lastPossibleSalePaysWorstRoundedShareAfterOtherLPWithdrawsAndRejoins() public {
        uint256 id = _series(20);
        _deposit(lpA, id, WRITER);
        uint256 snap = vm.snapshotState();
        vm.warp(end - 1);
        assertEq(_bid(buyer, id, buyer), 48_930);
        vm.prank(lpA);
        assertEq(hook.claimPremium(id), 48_930);
        assertTrue(vm.revertToState(snap));

        _deposit(lpB, id, 14);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        vm.prank(lpB);
        hook.deposit(id, 1, type(uint256).max);
        vm.prank(lpB);
        hook.withdraw(id, 14);
        _deposit(lpB, id, 14);
        vm.warp(end - 1);
        assertEq(_bid(buyer, id, buyer), 48_930);
        vm.prank(lpA);
        assertEq(hook.claimPremium(id), 48_929);
        vm.prank(lpB);
        assertEq(hook.claimPremium(id), 0);
    }
}

contract RangeCallDedicatedFloorBase0Test is RangeCallDedicatedFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallDedicatedFloorBase1Test is RangeCallDedicatedFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
