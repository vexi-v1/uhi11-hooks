// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

abstract contract PurchasedBaseTest is FloorRangeFixture {
    function _collect(uint256 id, uint256 expected) private {
        uint256 quoteBefore = _bal(quote, address(hook));
        uint256 inventoryBefore = _bal(base, uw1);
        vm.prank(uw1);
        assertEq(hook.claimPurchasedBase(id), expected);
        ghost[id].baseClaimedEarly += expected;
        assertEq(_bal(base, uw1) - inventoryBefore, expected);
        assertEq(hook.baseClaimedEarly(id), ghost[id].baseClaimedEarly);
        assertEq(_bal(quote, address(hook)), quoteBefore);
        _assertFunded(id);
        _assertSolvent(_actors());
    }

    function test_partialInventoryCanBePulledOnceBetweenSuccessiveLpExercises() public {
        uint256 id = _liveTermChecked(1000e18, 600e18);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claimPurchasedBase(id);
        _moveBase(-2877);
        (uint256 first,) = _exerciseChecked(lpA, id, 480e18);
        vm.prank(lpB);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claimPurchasedBase(id);
        _collect(id, first);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claimPurchasedBase(id);
        (uint256 second,) = _exerciseChecked(lpA, id, 520e18);
        _collect(id, second);
        assertEq(hook.termRecord(id).baseBought, first + second);
        (uint256 last,) = _exerciseChecked(lpB, id, 600e18);
        _settleChecked(id);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Settled));
        hook.claimPurchasedBase(id);
        (, uint256 finalBase,,) = _claimChecked(uw1, id);
        assertEq(finalBase, last);
        _assertSolvent(_actors());
    }

    function test_expiryAndNextTermKeepUndeliveredInventorySeparate() public {
        uint256 first = _liveTermChecked(1000e18, 0);
        _moveBase(-1200);
        (uint256 bought,) = _exerciseChecked(lpA, first, 500e18);
        _collect(first, bought);
        (uint256 remainder,) = _exerciseChecked(lpA, first, 100e18);
        vm.warp(expiry);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Expired));
        hook.claimPurchasedBase(first);
        _settleChecked(first);
        _moveTo(key, SQRT_PRICE_1_1);
        uint256 second = _liveTermChecked(1000e18, 0);
        assertEq(hook.baseClaimedEarly(second), 0);
        _moveBase(-1200);
        (uint256 newInventory,) = _exerciseChecked(lpA, second, 400e18);
        _collect(second, newInventory);
        (, uint256 delivered,,) = _claimChecked(uw1, first);
        assertEq(delivered, remainder);
        assertEq(hook.baseClaimedEarly(first), bought);
        assertEq(hook.baseClaimedEarly(second), newInventory);
        _assertSolvent(_actors());
    }

    function _sellPurchased(uint256 quantity) private returns (uint256 proceeds) {
        uint256 beforeQuote = _bal(quote, uw1);
        uint256 beforeBase = _bal(base, uw1);
        vm.startPrank(uw1);
        MockERC20(Currency.unwrap(base)).approve(address(swapRouter), quantity);
        swapRouter.swap(
            twinKey,
            SwapParams(_baseIsCurrency0(), -int256(quantity), _extremeBaseSqrt(true)),
            PoolSwapTest.TestSettings(false, false),
            ""
        );
        vm.stopPrank();
        assertEq(beforeBase - _bal(base, uw1), quantity);
        proceeds = _bal(quote, uw1) - beforeQuote;
    }

    function _finishAtPrice(uint256 id, int24 finalTick, uint256 expectedFinalBase) private returns (bytes32 payouts) {
        _moveTo(twinKey, _sqrt(_poolTick(finalTick)));
        vm.warp(expiry);
        _settleChecked(id);
        (uint256 lp0, uint256 lp1) = _withdrawSettledChecked(lpB, id);
        (uint256 escrow, uint256 finalBase, uint256 fee0, uint256 fee1) = _claimChecked(uw1, id);
        assertEq(finalBase, expectedFinalBase);
        payouts = keccak256(abi.encode(lp0, lp1, escrow, fee0, fee1));
    }

    function _compareSaleTimes(int24 finalTick) internal returns (uint256 earlyQuote, uint256 lateQuote) {
        // Wide, independently funded spot pool for this sale example. Other venues can have different depth.
        modifyLiquidityRouter.modifyLiquidity(twinKey, ModifyLiquidityParams(-14400, 14400, 1e25, 0), "");
        uint256 id = _liveTermChecked(1000e18, 1000e18);
        uint256 openingBase = _bal(base, uw1);
        vm.prank(uw1);
        MockERC20(Currency.unwrap(base)).transfer(uw2, openingBase);
        _moveBase(-2877);
        _moveTo(twinKey, _sqrt(_poolTick(-2877)));
        (uint256 purchased,) = _exerciseChecked(lpA, id, 1000e18);
        assertEq(_bal(base, uw1), 0);
        // Existing final-claim route cannot be used while LP B still owns a live floor.
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.claim(id);
        uint256 branch = vm.snapshotState();
        _collect(id, purchased);
        earlyQuote = _sellPurchased(purchased);
        bytes32 otherPayouts = _finishAtPrice(id, finalTick, 0);
        vm.revertToState(branch);
        assertEq(_finishAtPrice(id, finalTick, purchased), otherPayouts, "LP, quote escrow and fee payouts match");
        lateQuote = _sellPurchased(purchased);
        emit log_named_decimal_uint("Purchased BASE", purchased, 18);
        emit log_named_decimal_uint("Sell on partial exercise near 0.75, after fees", earlyQuote, 18);
        emit log_named_decimal_uint("Sell on settlement at scenario price, after fees", lateQuote, 18);
    }

    function test_saleWindowWhileOtherLpRetainsFullyFundedFloor() public {
        (uint256 earlyQuote, uint256 lateQuote) = _compareSaleTimes(-6932);
        assertGt(earlyQuote, lateQuote);
    }

    function test_saleBeforeRecoveryForfeitsTheUpside() public {
        (uint256 earlyQuote, uint256 lateQuote) = _compareSaleTimes(0);
        assertLt(earlyQuote, lateQuote);
    }
}

contract PurchasedBaseTest_Base0 is PurchasedBaseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract PurchasedBaseTest_Base1 is PurchasedBaseTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
