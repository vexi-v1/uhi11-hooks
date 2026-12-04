// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallCapacity} from "../../script/RangeCallCapacity.s.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallMath} from "../../src/rangecall/RangeCallMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";

/// The capacity planner on a hook with `floorBps = 2500`: every base figure counts the floor, before the
/// sale as the split the sale would make and after it as the escrow, with the same figures either side of
/// the sale. A target above the floor has its boundary where the range's remainder covers the rest (checked
/// against a real exercise one price step either side), and a target the floor alone covers stays
/// deliverable past the cap, after the knock-out.
abstract contract RangeCallCapacityFloorTest is RangeCallFixture {
    /// @dev LP shares deposited: the sale leaves 50,000e18 of liquidity in the range and moves 12,500e18 out.
    uint128 private constant TOTAL = 62_500e18;
    uint128 private constant FLOOR_LIQUIDITY = 12_500e18;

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
        _deposit(lpA, id, TOTAL);
    }

    function _inspect(uint128 target, int24 docTick) private view returns (RangeCallCapacity.Capacity memory) {
        return capacity.inspect(hook, id, target, _poolTick(docTick));
    }

    function _escrow() private view returns (uint256) {
        return hook.harnessSeries(id).escrow;
    }

    function _baseOfLiquidity(uint128 liquidity) private view returns (uint256) {
        IRangeCall.Receipt memory r = hook.receipt(id);
        return RangeCallMath.baseOf(
            liquidity, TickMath.getSqrtPriceAtTick(r.tickLower), TickMath.getSqrtPriceAtTick(r.tickUpper), b0
        );
    }

    /// @dev The base the sale leaves in the range.
    function _rangeLot() private view returns (uint256) {
        return _baseOfLiquidity(TOTAL - FLOOR_LIQUIDITY);
    }

    /// @dev The base the sale moves out of the range.
    function _floor() private view returns (uint256) {
        return _baseOfLiquidity(FLOOR_LIQUIDITY);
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

    function test_capacityFloor_everyBaseFigureCountsTheFloor() public {
        // Before the sale nothing is escrowed, and the planner reports the split the sale would make.
        assertEq(_escrow(), 0, "no escrow before the sale");
        uint256 e = _floor();
        assertGt(e, 0, "a floor");
        RangeCallCapacity.Capacity memory p = _inspect(1, STRIKE - 2000);
        assertEq(p.maxLot, _rangeLot() + e, "maxLot: range + floor");
        assertEq(p.currentBase, p.maxLot, "quote == maxLot while open");
        assertEq(p.stressedBase, p.maxLot, "below the strike: everything");
        assertEq(_inspect(1, CAP).stressedBase, e, "at the cap: the floor only");
        uint160 boundaryOpen = _inspect(uint128(e + 100e18), 480).lastDeliverableSqrtPriceX96;
        RangeCallCapacity.Capacity memory over = _inspect(uint128(p.maxLot + 1), STRIKE);
        assertEq(over.lastDeliverableSqrtPriceX96, 0, "unattainable");

        // The sale makes that split real: the same figures, now with the floor in escrow.
        vm.warp(start);
        _bid(holder, id, holder);
        assertEq(_escrow(), e, "the sale escrowed the floor the planner reported");
        RangeCallCapacity.Capacity memory q = _inspect(1, STRIKE - 2000);
        assertEq(q.maxLot, p.maxLot, "maxLot unchanged by the sale");
        assertEq(q.currentBase, p.currentBase, "current base unchanged by the sale");
        assertEq(q.stressedBase, p.stressedBase, "stressed base unchanged by the sale");
        assertEq(_inspect(1, CAP).stressedBase, e, "at the cap: the floor only");
        assertEq(
            _inspect(uint128(e + 100e18), 480).lastDeliverableSqrtPriceX96, boundaryOpen, "boundary unchanged by the sale"
        );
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
