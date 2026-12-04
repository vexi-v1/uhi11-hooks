// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallCapacity} from "../../script/RangeCallCapacity.s.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallMath} from "../../src/rangecall/RangeCallMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";

/// The capacity planner on a hook with `floorBps = 2500`: every base figure counts the escrowed floor, a
/// target above the floor has its boundary where the range's remainder covers the rest (checked against a
/// real exercise one price step either side), and a target the floor alone covers stays deliverable past
/// the cap, after the knock-out.
abstract contract RangeCallCapacityFloorTest is RangeCallFixture {
    RangeCallCapacity private capacity;
    uint256 private id;
    uint40 private start;
    address private holder = makeAddr("capacity holder");

    function floorBps() internal view virtual override returns (uint16) {
        return 2500;
    }

    function setUp() public override {
        super.setUp();
        capacity = new RangeCallCapacity();
        (start,,) = _schedule();
        id = _open(STRIKE, CAP);
        _addBackground(key, 500_000e18);
        _deposit(lpA, id, 50_000e18);
    }

    function _inspect(uint128 target, int24 docTick) private view returns (RangeCallCapacity.Capacity memory) {
        return capacity.inspect(hook, id, target, _poolTick(docTick));
    }

    function _escrow() private view returns (uint256) {
        return hook.harnessSeries(id).escrow;
    }

    function _rangeLot() private view returns (uint256) {
        IRangeCall.Receipt memory r = hook.receipt(id);
        return RangeCallMath.baseOf(
            r.liquidity, TickMath.getSqrtPriceAtTick(r.tickLower), TickMath.getSqrtPriceAtTick(r.tickUpper), b0
        );
    }

    function _tryDelivery(uint160 atPrice, uint128 target, bool shouldPass) private {
        uint256 snap = vm.snapshotState();
        _swapToPrice(key, atPrice);
        (,, uint256 currentBase,,) = hook.quote(id);
        assertEq(currentBase >= target, shouldPass, "quote agrees");
        vm.prank(holder);
        if (shouldPass) {
            (uint256 bought,,) = hook.exerciseWithMinBase(id, target, target, 0, type(uint256).max, "");
            assertEq(bought, target);
        } else {
            vm.expectRevert(IRangeCall.BaseBelowMin.selector);
            hook.exerciseWithMinBase(id, target, target, 0, type(uint256).max, "");
        }
        assertTrue(vm.revertToState(snap));
    }

    function test_capacityFloor_everyBaseFigureCountsTheFloor() public view {
        uint256 e = _escrow();
        assertGt(e, 0, "a floor");
        RangeCallCapacity.Capacity memory p = _inspect(1, STRIKE - 2000);
        assertEq(p.maxLot, _rangeLot() + e, "maxLot: range + floor");
        assertEq(p.currentBase, p.maxLot, "quote == maxLot while open");
        assertEq(p.stressedBase, p.maxLot, "below the strike: everything");
        assertEq(_inspect(1, CAP).stressedBase, e, "at the cap: the floor only");
        p = _inspect(uint128(p.maxLot + 1), STRIKE);
        assertEq(p.lastDeliverableSqrtPriceX96, 0, "unattainable");
    }

    function test_capacityFloor_boundaryAboveTheFloor_againstV4Removal() public {
        vm.warp(start);
        _bid(holder, id, holder);
        uint256 e = _escrow();
        uint128[2] memory targets = [uint128(e + 100e18), uint128(_inspect(1, STRIKE).maxLot)];
        for (uint256 i; i < 2; ++i) {
            uint160 boundary = _inspect(targets[i], 480).lastDeliverableSqrtPriceX96;
            assertGt(boundary, 0);
            _tryDelivery(b0 ? boundary - 1 : boundary + 1, targets[i], true);
            _tryDelivery(boundary, targets[i], true);
            _tryDelivery(b0 ? boundary + 1 : boundary - 1, targets[i], false);
        }
    }

    function test_capacityFloor_targetWithinTheFloor_deliverablePastTheCap() public {
        vm.warp(start);
        _bid(holder, id, holder);
        uint128 target = uint128(_escrow());
        RangeCallCapacity.Capacity memory p = _inspect(target, 480);
        assertEq(p.lastDeliverableSqrtPriceX96, TickMath.getSqrtPriceAtTick(b0 ? hook.receipt(id).tickUpper : hook.receipt(id).tickLower));
        _swapToDocTick(CAP + 10);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "knocked out");
        vm.prank(holder);
        (uint256 bought,,) = hook.exerciseWithMinBase(id, target, target, 0, type(uint256).max, "");
        assertEq(bought, target, "the floor after the knock-out");
    }
}

contract RangeCallCapacityFloorBase0Test is RangeCallCapacityFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallCapacityFloorBase1Test is RangeCallCapacityFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
