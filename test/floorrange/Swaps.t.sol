// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams, ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @notice Third-party swaps through the hooked range behave exactly as in a twin pool without a hook.
abstract contract SwapsTest is FloorRangeFixture {
    using StateLibrary for IPoolManager;

    uint256 internal swapsCompared;

    /// @notice Swaps in every phase return the same BalanceDelta as a pool without a hook (I13).
    function test_swap_matchesPoolWithoutHook_throughAFullTerm() public {
        uint256 termId = _open();
        _depositBoth(lpA, termId, 1000e18);
        _assertPhase(termId, IFloorRangeHook.Phase.Deposit);
        _swapSet();

        _moveBoth(_sqrt(_poolTick(120)));
        _depositBoth(lpB, termId, 250e18);
        _swapSet();

        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
        _swapSet();

        _underwrite(uw1, termId);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        _swapSet();
        // Through the floor into the empty region below the range, and back up through the whole range.
        _swapBoth(_baseDown(), -int256(FUNDS), _sqrt(_poolTick(-1500)));
        _swapBoth(!_baseDown(), -int256(FUNDS), _sqrt(_poolTick(1500)));
        _swapBoth(_baseDown(), -int256(FUNDS), SQRT_PRICE_1_1);
        assertTrue(hook.floorReached(termId), "the live term recorded the crossing");
        _swapSet();

        vm.warp(expiry);
        _assertPhase(termId, IFloorRangeHook.Phase.Expired);
        _swapSet();
        assertEq(swapsCompared, 6 * 6 + 3 + 1);
    }

    /// @notice Swaps in a void term match a pool without a hook (I13).
    function test_swap_matchesPoolWithoutHook_voidTerm() public {
        uint256 termId = _open();
        _depositBoth(lpA, termId, 800e18);
        vm.warp(auctionEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Void);
        _swapSet();
        assertEq(swapsCompared, 6);
    }

    /// @notice Both kinds of swap away from the floor leave the hook's storage untouched.
    function test_swapAwayFromFloor_skipsTermStorage() public {
        uint256 termId = _open();
        _depositBoth(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        _moveBoth(_sqrt(_poolTick(-300)));
        int24 extreme = hook.getTerm(termId).extremeTick;

        bool zeroForOne = !_baseDown();
        uint160 limit = zeroForOne ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT;
        vm.record();
        _swapBoth(zeroForOne, -1e18, limit);
        _swapBoth(zeroForOne, 1e18, limit);
        (bytes32[] memory reads, bytes32[] memory writes) = vm.accesses(address(hook));
        assertEq(reads.length, 0, "no term reads");
        assertEq(writes.length, 0, "no term writes");
        assertEq(hook.getTerm(termId).extremeTick, extreme);
    }

    /// @notice A moved hooked pool and an unchanged twin distinguish the constructor's cached pool slot.
    function test_cachedSlot0_matchesCanonicalPriceAndSignedTick() public {
        uint256 id = _open();
        _depositBoth(lpA, id, 1000e18);
        vm.warp(depositEnd + 1980);
        uint256 snapshot = vm.snapshotState();
        _activateAtCanonicalMark(id, -300);
        assertTrue(vm.revertToState(snapshot));
        _activateAtCanonicalMark(id, 300);
    }

    function _activateAtCanonicalMark(uint256 id, int24 targetTick) internal {
        _moveTo(key, _sqrt(targetTick));
        (uint160 sqrtPriceX96, int24 actualTick,,) = manager.getSlot0(poolId);
        (uint160 twinPrice, int24 twinTick,,) = manager.getSlot0(twinKey.toId());
        assertEq(sqrtPriceX96, _sqrt(targetTick));
        assertTrue(twinPrice != sqrtPriceX96 && twinTick != actualTick);
        assertTrue(targetTick > 0 ? actualTick > 0 : actualTick < 0);
        uint256 expectedPrice = _floorPriceX96(targetTick, targetTick);
        vm.expectRevert(IFloorRangeHook.SlippageExceeded.selector);
        vm.prank(uw1);
        hook.underwriteWithMinPrice(id, block.timestamp, expectedPrice + 1);
        vm.prank(uw1);
        hook.underwriteWithMinPrice(id, block.timestamp, expectedPrice);
        assertEq(hook.getTerm(id).extremeTick, actualTick);
    }

    /// @dev Logs the gas of one swap with and without the hook, while a term is live. The swap that moves
    ///      the base price down past the recorded extreme writes one storage slot; the one that moves it up
    ///      skips the term record. Every touched account is made cold before each measurement, but the whole test is
    ///      one transaction: the hot slot was already changed earlier in it, so the write is priced as a
    ///      re-write (100 gas). In a fresh transaction the write costs about 2,800 gas more.
    function test_gas_swapWithAndWithoutHook() public {
        uint256 termId = _open();
        _depositBoth(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
        _swapBoth(_baseDown(), -1e18, _baseDown() ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT); // warm-up, both pools
        _swapBoth(!_baseDown(), -1e18, _baseDown() ? MAX_PRICE_LIMIT : MIN_PRICE_LIMIT);

        (uint256 hookedDown, uint256 plainDown) = _measure(_baseDown());
        (uint256 hookedUp, uint256 plainUp) = _measure(!_baseDown());
        emit log_named_uint("swap gas, base price down, hooked pool (record written)", hookedDown);
        emit log_named_uint("swap gas, base price down, pool without hook", plainDown);
        emit log_named_uint("swap gas, base price up, hooked pool (record skipped)", hookedUp);
        emit log_named_uint("swap gas, base price up, pool without hook", plainUp);
        emit log_named_uint("hook overhead, record written", hookedDown - plainDown);
        emit log_named_uint("hook overhead, record skipped", hookedUp - plainUp);
        assertGt(hookedDown, plainDown);
        assertGt(hookedUp, plainUp);
        // The callback is constant size: a static read and at most one storage write.
        assertLt(hookedDown - plainDown, 40_000);
        assertLt(hookedUp - plainUp, 15_000);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev True if a zeroForOne swap lowers the base price.
    function _baseDown() internal pure returns (bool) {
        return _baseIsCurrency0();
    }

    function _depositBoth(address lp, uint256 termId, uint128 liquidity) internal {
        _deposit(lp, termId, liquidity);
        modifyLiquidityRouter.modifyLiquidity(
            twinKey,
            ModifyLiquidityParams({tickLower: TL, tickUpper: TU, liquidityDelta: int256(uint256(liquidity)), salt: 0}),
            ZERO_BYTES
        );
        assertEq(manager.getLiquidity(poolId), manager.getLiquidity(twinKey.toId()));
    }

    function _moveBoth(uint160 target) internal {
        (uint160 cur,) = _slot0(key);
        if (cur == target) return;
        _swapBoth(target < cur, -int256(FUNDS), target);
    }

    /// @dev Exact input and exact output in both directions, inside the range.
    function _swapSet() internal {
        _swapBoth(true, -3e18, MIN_PRICE_LIMIT);
        _swapBoth(false, -5e18, MAX_PRICE_LIMIT);
        _swapBoth(true, 1e18, MIN_PRICE_LIMIT);
        _swapBoth(false, 2e18, MAX_PRICE_LIMIT);
        _swapBoth(true, -12_345, MIN_PRICE_LIMIT);
        _swapBoth(false, 777, MAX_PRICE_LIMIT);
    }

    function _swapBoth(bool zeroForOne, int256 amount, uint160 limit) internal {
        SwapParams memory sp = SwapParams({zeroForOne: zeroForOne, amountSpecified: amount, sqrtPriceLimitX96: limit});
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        BalanceDelta hooked = swapRouter.swap(key, sp, ts, ZERO_BYTES);
        BalanceDelta plain = swapRouter.swap(twinKey, sp, ts, ZERO_BYTES);
        assertEq(BalanceDelta.unwrap(hooked), BalanceDelta.unwrap(plain), "same BalanceDelta");
        assertTrue(hooked.amount0() != 0 || hooked.amount1() != 0, "the swap traded");
        (uint160 s1, int24 t1) = _slot0(key);
        (uint160 s2, int24 t2) = _slot0(twinKey);
        assertEq(s1, s2, "same price");
        assertEq(t1, t2, "same tick");
        (uint256 g0a, uint256 g1a) = manager.getFeeGrowthGlobals(poolId);
        (uint256 g0b, uint256 g1b) = manager.getFeeGrowthGlobals(twinKey.toId());
        assertEq(g0a, g0b, "same fee growth0");
        assertEq(g1a, g1b, "same fee growth1");
        swapsCompared++;
    }

    function _measure(bool zeroForOne) internal returns (uint256 hookedGas, uint256 plainGas) {
        SwapParams memory sp = SwapParams({
            zeroForOne: zeroForOne,
            amountSpecified: -2e18,
            sqrtPriceLimitX96: zeroForOne ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT
        });
        hookedGas = _gasOf(key, sp);
        plainGas = _gasOf(twinKey, sp);
    }

    /// @dev Gas of one swap from the current state; the state is restored afterwards.
    function _gasOf(PoolKey memory k, SwapParams memory sp) internal returns (uint256 used) {
        uint256 snap = vm.snapshotState();
        PoolSwapTest.TestSettings memory ts = PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false});
        // Make every account the swap touches cold again, as at the start of a transaction.
        vm.cool(address(hook));
        vm.cool(address(manager));
        vm.cool(address(swapRouter));
        vm.cool(Currency.unwrap(currency0));
        vm.cool(Currency.unwrap(currency1));
        uint256 g = gasleft();
        swapRouter.swap(k, sp, ts, ZERO_BYTES);
        used = g - gasleft();
        vm.revertToState(snap);
    }
}

contract SwapsTest_Base0 is SwapsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract SwapsTest_Base1 is SwapsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
