// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";

/// @notice I5 away from price 1. The other tests run around a base price of 1, where the floor price K is
///         below 2^97, so `K >> 96` is 0 and the bound `floorPayout − (K >> 96) − 2` only tests its `− 2`.
///         Here a second deployment serves a pool around a base price of about 4.9e8 quote per base
///         (base tick 199,980: one base unit is worth many quote units, `K >> 96` is about 4.8e8) and one
///         around the smallest floor price the hook accepts (`K` just above `MIN_FLOOR_PRICE_X96 = 2^32`).
abstract contract PriceExtremesTest is FloorRangeFixture {
    /// @dev Base tick at the centre of the high-price range.
    int24 internal constant HIGH_CENTRE = 199_980;
    /// @dev Base tick at the centre of the low-price range: its floor boundary, base tick -443,460, is the
    ///      first multiple of 60 whose floor price clears 2^32 by a safe margin (about 1.8%).
    int24 internal constant LOW_CENTRE = -442_620;

    /// @dev Pool ticks of the range of the pool in use.
    int24 internal lowerTick;
    int24 internal upperTick;
    int24 internal centre;

    // ------------------------------------------------------------------------------------------------
    // High price
    // ------------------------------------------------------------------------------------------------

    /// @notice I5 at 21 prices from below to above the range and at the lowest pool price, around a base
    ///         price of about 4.9e8: the bound holds and is met with the exercise succeeding, and the
    ///         only-base exercises pay exactly floorPayout.
    function test_I5_floorBound_highPrice() public {
        _usePool(HIGH_CENTRE);
        uint256 termId = _liveTermHere(77e18 + 1, 1e21);
        uint256 k = hook.getTerm(termId).floorPriceX96;
        assertGt(k >> 96, 1e8, "K >> 96 is large: one base unit is worth many quote units");
        _checkAllPrices(termId, 77e18 + 1);
    }

    /// @notice I5 fuzzed around the high price: random liquidity and price, never below the bound.
    function testFuzz_exerciseNeverBelowFloor_highPrice(uint128 l, int256 baseTick, bool extreme) public {
        l = uint128(bound(l, 1, 1e21));
        _usePool(HIGH_CENTRE);
        _fuzzOnce(l, int24(bound(baseTick, HIGH_CENTRE - 60_000, HIGH_CENTRE + 3_000)), extreme);
    }

    // ------------------------------------------------------------------------------------------------
    // Low price
    // ------------------------------------------------------------------------------------------------

    /// @notice I5 around the smallest floor price the hook accepts (K just above 2^32).
    function test_I5_floorBound_lowPrice() public {
        _usePool(LOW_CENTRE);
        uint256 termId = _liveTermHere(7e18 + 1, 1e20);
        uint256 k = hook.getTerm(termId).floorPriceX96;
        assertGe(k, hook.MIN_FLOOR_PRICE_X96(), "at or above the smallest floor price");
        assertLt(k, hook.MIN_FLOOR_PRICE_X96() * 103 / 100, "within 3% of the smallest floor price");
        _checkAllPrices(termId, 7e18 + 1);
    }

    /// @notice I5 fuzzed around the low price.
    function testFuzz_exerciseNeverBelowFloor_lowPrice(uint128 l, int256 baseTick, bool extreme) public {
        l = uint128(bound(l, 1, 1e20));
        _usePool(LOW_CENTRE);
        _fuzzOnce(l, int24(bound(baseTick, LOW_CENTRE - 60_000, LOW_CENTRE + 3_000)), extreme);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Deploys a second hook whose pool starts at base tick `c`, makes it the fixture's hook, funds
    ///      the actors for it and sets the range to `c ± 840` base ticks.
    function _usePool(int24 c) internal {
        hook = FloorRangeHook(
            _deployHook(
                "FloorRangeHook.sol:FloorRangeHook", abi.encode(manager, base, quote, FEE, SPACING, curator), FLAGS, 2
            )
        );
        key = PoolKey(currency0, currency1, FEE, SPACING, IHooks(address(hook)));
        poolId = key.toId();
        manager.initialize(key, _sqrt(_poolTick(c)));
        address[6] memory actors = [lpA, lpB, lpC, uw1, uw2, stranger];
        for (uint256 i; i < actors.length; i++) {
            _fund(currency0, actors[i], FUNDS, address(hook));
            _fund(currency1, actors[i], FUNDS, address(hook));
        }
        int24 a = _poolTick(c - 840);
        int24 b = _poolTick(c + 840);
        (lowerTick, upperTick) = a < b ? (a, b) : (b, a);
        centre = c;
    }

    /// @dev Opens a term over the range, deposits `la` for lpA and `lb` for lpB and activates it.
    function _liveTermHere(uint128 la, uint128 lb) internal returns (uint256 termId) {
        termId = _openWith(_paramsHere());
        assertEq(hook.getTerm(termId).floorPriceX96, _floorPriceX96(lowerTick, upperTick), "floor price");
        _deposit(lpA, termId, la);
        _deposit(lpB, termId, lb);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
    }

    function _paramsHere() internal view returns (IFloorRangeHook.TermParams memory p) {
        p = _defaultParams();
        p.tickLower = lowerTick;
        p.tickUpper = upperTick;
        p.maxLiquidity = type(uint128).max;
    }

    function _checkAllPrices(uint256 termId, uint128 l) internal {
        uint256 bound_ = _floorBound(termId, l);
        assertGt(bound_, 0, "a non-trivial bound");
        uint256 onlyBase;
        for (int24 bt = centre - 2400; bt <= centre + 2400; bt += 240) {
            if (_checkAt(termId, l, bound_, bt, false)) onlyBase++;
        }
        if (_checkAt(termId, l, bound_, 0, true)) onlyBase++;
        assertGt(onlyBase, 1, "several prices with the position holding only base");
    }

    function _fuzzOnce(uint128 l, int24 bt, bool extreme) internal {
        uint256 termId = _liveTermHere(l, l < 1e18 ? 1e18 : l);
        _checkAt(termId, l, _floorBound(termId, l), bt, extreme);
    }

    /// @dev Moves to the base tick `bt` (or the lowest base price), exercises `l` with the I5 bound as
    ///      `minQuoteOut`, checks the result and restores the state. Returns true when the position held
    ///      only base, where the payout must be exactly floorPayout.
    function _checkAt(uint256 termId, uint128 l, uint256 bound_, int24 bt, bool lowest) internal returns (bool onlyBase) {
        uint256 snap = vm.snapshotState();
        if (lowest) _moveTo(key, _extremeBaseSqrt(true));
        else _moveTo(key, _sqrt(_poolTick(bt)));
        vm.prank(lpA);
        (uint256 b, uint256 q) = hook.exercise(termId, l, bound_);
        assertGe(q, bound_, "I5 bound");
        (, int24 tick) = _slot0(key);
        onlyBase = _baseIsCurrency0() ? tick < lowerTick : tick >= upperTick;
        if (onlyBase) {
            assertEq(b, _maxBase(lowerTick, upperTick, l, false), "only base delivered");
            assertEq(q, _expectedFloorPayout(termId, l), "only base: exactly floorPayout");
        }
        vm.revertToState(snap);
    }

    /// @dev floorPayout(l) − (K >> 96) − 2, floored at 0 (section 4.3).
    function _floorBound(uint256 termId, uint128 l) internal view returns (uint256) {
        uint256 payout = _expectedFloorPayout(termId, l);
        uint256 slack = (hook.getTerm(termId).floorPriceX96 >> 96) + 2;
        return payout > slack ? payout - slack : 0;
    }
}

contract PriceExtremesTest_Base0 is PriceExtremesTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract PriceExtremesTest_Base1 is PriceExtremesTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
