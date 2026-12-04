// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {BaseHook} from "../../src/common/BaseHook.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {CustomRevert} from "v4-core/src/libraries/CustomRevert.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";

/// @notice Permissions, pool binding, constructor checks, and every hard limit of `openSeries`.
abstract contract RangeCallSeriesTest is RangeCallFixture {
    using StateLibrary for IPoolManager;

    struct Args {
        int24 lo;
        int24 hi;
        uint40 start;
        uint40 end;
        uint40 expiry;
        uint16 reserve;
        uint128 maxBase;
    }

    function _defaults() internal view returns (Args memory a) {
        (a.lo, a.hi) = _range(STRIKE, CAP);
        (a.start, a.end, a.expiry) = _schedule();
        a.reserve = RESERVE_BPS;
        a.maxBase = MAX_BASE;
    }

    function _call(Args memory a) internal returns (uint256) {
        vm.prank(curator);
        return hook.openSeries(a.lo, a.hi, a.start, a.end, a.expiry, a.reserve, a.maxBase);
    }

    /// @dev Opens `a` in a snapshot that is reverted afterwards, so each success uses a fresh watch slot.
    function _ok(Args memory a) internal {
        uint256 snap = vm.snapshotState();
        uint256 id = _call(a);
        assertEq(id, 1, "opened");
        assertEq(uint8(hook.receipt(id).status), uint8(IRangeCall.Status.PreSale));
        vm.revertToState(snap);
    }

    function _fails(Args memory a, bytes4 err) internal {
        vm.prank(curator);
        vm.expectRevert(err);
        hook.openSeries(a.lo, a.hi, a.start, a.end, a.expiry, a.reserve, a.maxBase);
    }

    /// @dev Range with document strike `s` and width `w`.
    function _withRange(Args memory a, int24 s, int24 w) internal view returns (Args memory) {
        (a.lo, a.hi) = _range(s, s + w);
        return a;
    }

    // ------------------------------------------------------------------------------------------------
    // A1, A2: permissions and pool binding
    // ------------------------------------------------------------------------------------------------

    /// A1: permission flags and the pool the constructor created.
    function test_I1_permissions_andPoolCreatedByConstructor() public view {
        Hooks.Permissions memory p = hook.getHookPermissions();
        assertTrue(p.beforeInitialize && p.afterSwap);
        assertFalse(
            p.afterInitialize || p.beforeAddLiquidity || p.afterAddLiquidity || p.beforeRemoveLiquidity
                || p.afterRemoveLiquidity || p.beforeSwap || p.beforeDonate || p.afterDonate
                || p.beforeSwapReturnDelta || p.afterSwapReturnDelta || p.afterAddLiquidityReturnDelta
                || p.afterRemoveLiquidityReturnDelta
        );
        assertEq(uint160(address(hook)) & Hooks.ALL_HOOK_MASK, uint160(0x2040), "address flags");
        assertEq(hook.HOOK_FLAGS(), uint160(0x2040));
        PoolKey memory k = hook.poolKey();
        assertEq(Currency.unwrap(k.currency0), Currency.unwrap(currency0));
        assertEq(Currency.unwrap(k.currency1), Currency.unwrap(currency1));
        assertEq(k.fee, FEE);
        assertEq(k.tickSpacing, SPACING);
        assertEq(address(k.hooks), address(hook));
        (uint160 sqrtPriceX96, int24 tick,, uint24 lpFee) = manager.getSlot0(poolId);
        assertEq(sqrtPriceX96, SQRT_PRICE_1_1, "initialized at the given price");
        assertEq(tick, 0);
        assertEq(lpFee, FEE);
        assertEq(hook.baseIsCurrency0(), b0);
        assertEq(hook.curator(), curator);
        assertEq(hook.minLotQuote(), MIN_LOT);
    }

    /// A2: no other pool can use the hook; callbacks reject callers other than the PoolManager.
    function test_I2_otherPools_cannotUseTheHook() public {
        PoolKey memory other = PoolKey(currency0, currency1, 3000, 60, IHooks(address(hook)));
        vm.expectRevert(
            abi.encodeWithSelector(
                CustomRevert.WrappedError.selector,
                address(hook),
                IHooks.beforeInitialize.selector,
                abi.encodeWithSelector(IRangeCall.PoolBound.selector),
                abi.encodeWithSelector(Hooks.HookCallFailed.selector)
            )
        );
        manager.initialize(other, SQRT_PRICE_1_1);

        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.beforeInitialize(address(this), other, SQRT_PRICE_1_1);
        vm.prank(address(manager));
        vm.expectRevert(IRangeCall.PoolBound.selector);
        hook.beforeInitialize(address(this), other, SQRT_PRICE_1_1);

        SwapParams memory sp;
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.afterSwap(address(this), key, sp, BalanceDelta.wrap(0), "");
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.unlockCallback("");
    }

    /// A2: callbacks the hook does not declare revert with `HookNotImplemented`.
    function test_unimplementedCallbacks_revert() public {
        ModifyLiquidityParams memory mp;
        SwapParams memory sp;
        vm.startPrank(address(manager));
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterInitialize(address(this), key, SQRT_PRICE_1_1, 0);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeAddLiquidity(address(this), key, mp, "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterAddLiquidity(address(this), key, mp, BalanceDelta.wrap(0), BalanceDelta.wrap(0), "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeRemoveLiquidity(address(this), key, mp, "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterRemoveLiquidity(address(this), key, mp, BalanceDelta.wrap(0), BalanceDelta.wrap(0), "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeSwap(address(this), key, sp, "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeDonate(address(this), key, 0, 0, "");
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterDonate(address(this), key, 0, 0, "");
        vm.stopPrank();
    }

    /// Ordinary LPs can still use the pool: the hook declares no liquidity callback.
    function test_ordinaryLiquidity_isAllowed() public {
        _addBackground(key, 1e21);
        assertEq(manager.getLiquidity(poolId), 1e21);
    }

    /// `openSeries` writes the whole configuration of §3.2 (two packed slots) and nothing else.
    function test_openSeries_writesTheConfiguration() public {
        Args memory a = _defaults();
        a.reserve = 37;
        a.maxBase = type(uint128).max;
        a.end = a.start + 2 hours;
        uint256 id = _call(a);
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(s.curator, curator, "curator");
        assertEq(s.tickLower, a.lo, "tickLower");
        assertEq(s.tickUpper, a.hi, "tickUpper");
        assertEq(s.auctionStart, a.start, "auctionStart");
        assertEq(s.auctionEnd, a.end, "auctionEnd");
        assertEq(s.expiry, a.expiry, "expiry");
        assertEq(s.reserveBps, 37, "reserveBps");
        assertEq(uint8(s.status), uint8(IRangeCall.Status.PreSale), "status");
        assertFalse(s.claimPaid, "claimPaid");
        assertEq(s.maxBase, type(uint128).max, "maxBase");
        assertEq(s.liquidity + s.base0 + s.notionalQuote + s.premium + s.unpaidBase + s.unpaidQuote, 0, "rest zero");
        // For base = currency1 both ticks are negative, so the sign extension of the packed write is covered.
        if (!b0) assertLt(a.hi, 0, "negative ticks");
    }

    /// Every function of §5.2 rejects a series that does not exist, with the error its first check names.
    function test_unknownSeries_everyFunctionReverts() public {
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(1, 0, 0, 0, "");
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.None));
        hook.bid(1, 0, address(this));
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.None));
        hook.claimPremium(1);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(1);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.None));
        hook.close(1);
        vm.expectRevert(abi.encodeWithSelector(IRangeCall.WrongPhase.selector, IRangeCall.Phase.None));
        hook.redeem(1);
        (uint256 price, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched) = hook.quote(1);
        assertEq(price + claimNow + baseNow + strikeForAll, 0, "nothing for an unknown series");
        assertTrue(untouched);
    }

    // ------------------------------------------------------------------------------------------------
    // A3: constructor
    // ------------------------------------------------------------------------------------------------

    function _construct(Currency c0, Currency c1, uint24 fee_, address cur, uint256 minLot, bytes4 err) internal {
        _construct(c0, c1, fee_, cur, minLot, floorBps(), err);
    }

    function _construct(
        Currency c0,
        Currency c1,
        uint24 fee_,
        address cur,
        uint256 minLot,
        uint16 floor_,
        bytes4 err
    ) internal {
        bytes memory args = abi.encode(manager, c0, c1, fee_, SPACING, SQRT_PRICE_1_1, b0, cur, minLot, floor_);
        address target = address(HOOK_NAMESPACE | (uint160(77) << 16) | HOOK_FLAGS);
        vm.etch(target, abi.encodePacked(vm.getCode("RangeCallHook.sol:RangeCallHook"), args));
        (bool ok, bytes memory ret) = target.call("");
        if (err == bytes4(0)) {
            assertTrue(ok, "constructor accepts");
        } else {
            assertFalse(ok, "constructor rejects");
            assertEq(ret, abi.encodeWithSelector(err), "constructor error");
        }
    }

    /// A3: constructor rejections, run through the creation code so the error selector is visible.
    function test_constructor_checks() public {
        uint256 floor = hook.MIN_LOT_QUOTE_FLOOR();
        _construct(Currency.wrap(address(0)), currency1, FEE, curator, MIN_LOT, IRangeCall.UnsupportedCurrency.selector);
        _construct(currency0, currency1, 0, curator, MIN_LOT, IRangeCall.InvalidFee.selector);
        _construct(currency0, currency1, 0x800000, curator, MIN_LOT, IRangeCall.InvalidFee.selector);
        _construct(currency0, currency1, 1_000_000, curator, MIN_LOT, IRangeCall.InvalidFee.selector);
        _construct(currency0, currency1, FEE, address(0), MIN_LOT, IRangeCall.ZeroAddress.selector);
        _construct(currency0, currency1, FEE, curator, floor - 1, IRangeCall.InvalidMinLot.selector);
        _construct(currency0, currency1, 3000, curator, floor, bytes4(0));
        _construct(currency0, currency1, 3000, curator, floor, 10_001, IRangeCall.InvalidFloor.selector);
        _construct(currency0, currency1, 100, curator, floor, 10_000, bytes4(0)); // another fee, another pool
    }

    // ------------------------------------------------------------------------------------------------
    // S1, S2, A4: openSeries limits
    // ------------------------------------------------------------------------------------------------

    /// The default series opens, emits `SeriesOpened`, takes a watch entry and counts in the record.
    function test_openSeries_defaultsSucceed_andRecord() public {
        Args memory a = _defaults();
        vm.recordLogs();
        vm.expectEmit(true, true, false, true, address(hook));
        emit IRangeCall.SeriesOpened(1, curator, a.lo, a.hi, a.start, a.end, a.expiry, a.reserve, a.maxBase);
        uint256 id = _call(a);
        assertEq(id, 1);
        assertEq(_tally(address(hook), vm.getRecordedLogs()).opened, 1);
        (uint256 e0, uint256 e1) = hook.activeSeries();
        assertEq(e0, 1);
        assertEq(e1, 0);
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.PreSale));
        assertEq(r.curator, curator);
        assertEq(r.expiry, a.expiry);
    }

    /// Only the curator opens series.
    function test_openSeries_onlyCurator() public {
        Args memory a = _defaults();
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.NotCurator.selector);
        hook.openSeries(a.lo, a.hi, a.start, a.end, a.expiry, a.reserve, a.maxBase);
    }

    /// `InvalidTicks`: unordered, off the spacing, beyond the usable tick range.
    function test_openSeries_ticks() public {
        Args memory a = _defaults();
        (a.lo, a.hi) = (a.hi, a.lo);
        _fails(a, IRangeCall.InvalidTicks.selector); // unordered
        a = _defaults();
        a.lo += 5;
        _fails(a, IRangeCall.InvalidTicks.selector); // not a multiple of the spacing
        a = _defaults();
        a.hi += 5;
        _fails(a, IRangeCall.InvalidTicks.selector);
        // Usable-tick bounds: a range touching the bound succeeds, one spacing beyond fails.
        int24 maxT = TickMath.maxUsableTick(SPACING);
        int24 minT = TickMath.minUsableTick(SPACING);
        a = _defaults();
        if (b0) {
            (a.lo, a.hi) = (maxT - 480, maxT);
            _ok(a);
            (a.lo, a.hi) = (maxT - 470, maxT + 10);
        } else {
            (a.lo, a.hi) = (minT, minT + 480);
            _ok(a);
            (a.lo, a.hi) = (minT - 10, minT + 470);
        }
        _fails(a, IRangeCall.InvalidTicks.selector);
    }

    /// `InvalidWidth`: 480 and 960 ticks succeed, one spacing outside fails.
    function test_openSeries_width() public {
        Args memory a = _defaults();
        _ok(_withRange(a, STRIKE, 480));
        _ok(_withRange(a, STRIKE, 960));
        _fails(_withRange(a, STRIKE, 470), IRangeCall.InvalidWidth.selector);
        _fails(_withRange(a, STRIKE, 970), IRangeCall.InvalidWidth.selector);
    }

    /// `TooCloseToPrice`: a distance of 100 ticks succeeds, 99 and 90 fail.
    function test_openSeries_distanceToPrice() public {
        Args memory a = _defaults();
        _ok(_withRange(a, 100, 490)); // exactly 100 ticks
        _fails(_withRange(a, 90, 490), IRangeCall.TooCloseToPrice.selector);
        _fails(_withRange(a, -500, 490), IRangeCall.TooCloseToPrice.selector); // on the wrong side
        // Move the pool one tick towards the range: a distance of 99 fails.
        _addBackground(key, 1e21);
        _swapToDocTick(1);
        assertEq(_tick(), _poolTick(1), "tick moved by one");
        _fails(_withRange(a, 100, 490), IRangeCall.TooCloseToPrice.selector);
        _ok(_withRange(a, 110, 490));
    }

    /// `InvalidSchedule`: every schedule bound at its limit and one second outside.
    function test_openSeries_schedule() public {
        uint40 t = uint40(block.timestamp);
        Args memory a = _defaults();
        // auctionStart: now and now + MAX_LEAD succeed; one second outside fails.
        (a.start, a.end, a.expiry) = (t, t + 1 hours, t + 7 days);
        _ok(a);
        (a.start, a.end, a.expiry) = (t - 1, t + 1 hours, t + 7 days);
        _fails(a, IRangeCall.InvalidSchedule.selector);
        (a.start, a.end, a.expiry) = (t + 1 days, t + 1 days + 1 hours, t + 8 days);
        _ok(a);
        (a.start, a.end, a.expiry) = (t + 1 days + 1, t + 1 days + 1 hours + 1, t + 8 days + 1);
        _fails(a, IRangeCall.InvalidSchedule.selector);
        // Auction length: 10 minutes and 2 hours succeed; one second outside fails.
        a = _defaults();
        a.end = a.start + 10 minutes;
        _ok(a);
        a.end = a.start + 10 minutes - 1;
        _fails(a, IRangeCall.InvalidSchedule.selector);
        a.end = a.start + 2 hours;
        _ok(a);
        a.end = a.start + 2 hours + 1;
        _fails(a, IRangeCall.InvalidSchedule.selector);
        a.end = a.start - 1;
        _fails(a, IRangeCall.InvalidSchedule.selector);
        // Expiry: after auctionEnd, at most MAX_TERM after auctionStart.
        a = _defaults();
        a.expiry = a.end + 1;
        _ok(a);
        a.expiry = a.end;
        _fails(a, IRangeCall.InvalidSchedule.selector);
        a.expiry = a.start + 7 days;
        _ok(a);
        a.expiry = a.start + 7 days + 1;
        _fails(a, IRangeCall.InvalidSchedule.selector);
    }

    /// `InvalidReserve` at 9 and 201 bp; `ZeroAmount` for a zero `maxBase`.
    function test_openSeries_reserve_and_size() public {
        Args memory a = _defaults();
        a.reserve = 10;
        _ok(a);
        a.reserve = 200;
        _ok(a);
        a.reserve = 9;
        _fails(a, IRangeCall.InvalidReserve.selector);
        a.reserve = 201;
        _fails(a, IRangeCall.InvalidReserve.selector);
        a = _defaults();
        a.maxBase = 1;
        _ok(a);
        a.maxBase = 0;
        _fails(a, IRangeCall.ZeroAmount.selector);
    }

    /// S2: a third series reverts with `TooManySeries`.
    function test_I16_openSeries_atMostTwo() public {
        Args memory a = _defaults();
        vm.recordLogs();
        assertEq(_call(a), 1);
        assertEq(_call(_withRange(a, 300, 700)), 2);
        _fails(_withRange(a, 400, 600), IRangeCall.TooManySeries.selector);
        (uint256 e0, uint256 e1) = hook.activeSeries();
        assertEq(e0, 1);
        assertEq(e1, 2);
        assertEq(_tally(address(hook), vm.getRecordedLogs()).opened, 2);
        assertEq(hook.MAX_ACTIVE_SERIES(), 2);
    }

    /// The curator has no other power: it cannot withdraw an LP's shares or deposit for anyone.
    function test_I23_curator_hasNoOtherPower() public {
        uint256 id = _call(_defaults());
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        _deposit(lpA, id, _liquidityFor(lo, hi, 10e18));
        vm.prank(curator);
        vm.expectRevert(IRangeCall.InsufficientShares.selector);
        hook.withdraw(id, 1);
        (uint128 shares,) = hook.sharesOf(id, curator);
        assertEq(shares, 0);
    }
}

contract RangeCallSeriesBase0Test is RangeCallSeriesTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallSeriesBase1Test is RangeCallSeriesTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
