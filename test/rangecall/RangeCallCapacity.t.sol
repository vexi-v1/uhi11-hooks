// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallCapacity} from "../../script/RangeCallCapacity.s.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";

abstract contract RangeCallCapacityTest is RangeCallFixture {
    RangeCallCapacity private capacity;
    uint256 private id;
    uint40 private start;
    uint40 private expiry;
    address private holder = makeAddr("capacity holder");

    function setUp() public override {
        super.setUp();
        capacity = new RangeCallCapacity();
        (start,, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        _addBackground(key, 500_000e18);
        _deposit(lpA, id, 50_000e18);
    }

    function _inspect(uint128 target, int24 docTick) private view returns (RangeCallCapacity.Capacity memory) {
        return capacity.inspect(hook, id, target, _poolTick(docTick));
    }

    function _buy() private {
        vm.warp(start);
        _bid(holder, id, holder);
    }

    function _tryDelivery(uint160 atPrice, uint128 target, bool shouldPass) private {
        uint256 snap = vm.snapshotState();
        _swapToPrice(key, atPrice);
        (uint160 reached,,,) = StateLibrary.getSlot0(manager, poolId);
        assertEq(reached, atPrice);
        (,, uint256 currentBase,,) = hook.quote(id);
        assertEq(currentBase >= target, shouldPass);
        vm.prank(holder);
        if (shouldPass) {
            (uint256 bought,,) = hook.exerciseWithMinBase(id, target, target, 0, type(uint256).max, "");
            assertEq(bought, target);
            assertEq(hook.balanceOf(holder, id), 0);
        } else {
            vm.expectRevert(IRangeCall.BaseBelowMin.selector);
            hook.exerciseWithMinBase(id, target, target, 0, type(uint256).max, "");
            assertEq(hook.balanceOf(holder, id), 1);
        }
        assertTrue(vm.revertToState(snap));
    }

    function _checkBoundary(uint128 target) private {
        RangeCallCapacity.Capacity memory p = _inspect(target, 480);
        uint160 boundary = p.lastDeliverableSqrtPriceX96;
        assertGt(boundary, 0);
        _tryDelivery(b0 ? boundary - 1 : boundary + 1, target, true);
        _tryDelivery(boundary, target, true);
        _tryDelivery(b0 ? boundary + 1 : boundary - 1, target, false);
    }

    function test_exactBoundaryForRequestedAndWholeLot_againstV4Removal() public {
        _buy();
        _checkBoundary(100e18);
        _checkBoundary(uint128(_inspect(1, STRIKE).maxLot));
    }

    function test_stressAndCurrentAgreeAtTheExactPoolTick() public {
        RangeCallCapacity.Capacity memory p = _inspect(100e18, 480);
        assertEq(uint256(p.phase), uint256(IRangeCall.Phase.Open));
        assertEq(p.currentBase, p.maxLot);
        assertEq(p.auctionPrice, 0);
        assertEq(p.baseIs0, b0);
        vm.warp(start);
        RangeCallCapacity.Capacity memory auction = _inspect(100e18, 480);
        (uint256 ask,,,,) = hook.quote(id);
        assertEq(uint256(auction.phase), uint256(IRangeCall.Phase.Auction));
        assertGt(ask, 0);
        assertEq(auction.auctionPrice, ask);
        _buy();
        _swapToDocTick(480);
        RangeCallCapacity.Capacity memory live = _inspect(100e18, 480);
        assertEq(uint256(live.phase), uint256(IRangeCall.Phase.Live));
        assertEq(live.auctionPrice, 0);
        assertEq(live.currentBase, p.stressedBase);
        assertEq(live.stressedBase, live.currentBase);
        assertGt(live.currentBase, 0);
        assertLt(live.currentBase, live.maxLot);
    }

    function test_unattainableTargetAndClampOutsideBothEnds() public view {
        RangeCallCapacity.Capacity memory p = _inspect(100e18, STRIKE - 2000);
        assertEq(p.stressedBase, p.maxLot);
        p = _inspect(uint128(p.maxLot + 1), STRIKE);
        assertEq(p.lastDeliverableSqrtPriceX96, 0);
        assertEq(p.currentBase, p.stressedBase);
        p = _inspect(100e18, CAP);
        assertEq(p.stressedBase, 0);
        p = capacity.inspect(hook, id, 100e18, b0 ? TickMath.MAX_TICK : TickMath.MIN_TICK);
        assertEq(p.stressedBase, 0);
    }

    function test_priorCapReversalAndLapseCannotRestoreCapacity() public {
        _buy();
        uint256 snap = vm.snapshotState();
        _swapToDocTick(CAP + 10);
        _swapToDocTick(300);
        vm.expectRevert(abi.encodeWithSelector(RangeCallCapacity.Unavailable.selector, IRangeCall.Phase.KnockedOut));
        capacity.inspect(hook, id, 1, 0);
        assertTrue(vm.revertToState(snap));
        vm.warp(expiry);
        vm.expectRevert(abi.encodeWithSelector(RangeCallCapacity.Unavailable.selector, IRangeCall.Phase.Lapsed));
        capacity.inspect(hook, id, 1, 0);
    }

    /// @notice A self-contained running example with an actual funded auction, before any buyer bids.
    function test_printAuctionCapacityAtTick650() public {
        vm.warp(start);
        RangeCallCapacity.Capacity memory p = _inspect(100e18, 650);
        assertGt(p.currentBase, 100e18);
        assertLt(p.stressedBase, 100e18);
        capacity.run(vm.getBlockNumber(), hook, id, 100e18, _poolTick(650));
    }

    function test_zeroTargetAndWrongObservationBlockFail() public {
        vm.expectRevert(IRangeCall.ZeroAmount.selector);
        capacity.inspect(hook, id, 0, 0);
        vm.expectRevert(RangeCallCapacity.ObservationBlockMismatch.selector);
        capacity.run(block.number + 1, hook, id, 1, 0);
    }
}

contract RangeCallCapacityBase0Test is RangeCallCapacityTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallCapacityBase1Test is RangeCallCapacityTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
