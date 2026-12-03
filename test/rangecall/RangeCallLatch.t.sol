// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId, PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";

/// @notice The latch (knock-out inside a third party's swap), against the real PoolManager and a twin pool
///         without the hook.
abstract contract RangeCallLatchTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    /// @dev Default series: document range [200, 690], 1,000 base tokens from two LPs.
    int24 internal lo;
    int24 internal hi;
    uint128 internal liq;
    /// @dev Second range for the two-series tests: document [300, 1000].
    int24 internal lo2;
    int24 internal hi2;

    struct Expected {
        uint256 x;
        uint256 y;
        uint256 feeBase;
        uint256 feeQuote;
        uint256 base0;
        uint256 notional;
        uint256 claimFunded;
    }

    /// Default ranges and background liquidity option A (20 times the default series).
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        (lo2, hi2) = _range(300, 1000);
        liq = _liquidityFor(lo, hi, 1000e18);
        _addBackground(key, 20 * liq);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Opens a series at document ticks, deposits `liquidity` from two LPs and moves it to `Live`.
    function _liveSeries(int24 strikeDoc, int24 capDoc, uint128 liquidity) internal returns (uint256 id) {
        id = _open(strikeDoc, capDoc);
        if (liquidity > 1) {
            _deposit(lpA, id, liquidity * 3 / 4);
            _deposit(lpB, id, liquidity - liquidity * 3 / 4);
        } else if (liquidity == 1) {
            _deposit(lpA, id, 1);
        }
        hook.harnessGoLive(id);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live), "live");
    }

    /// @dev The twin pool, built with the same operations: background, then one position per series with the
    ///      same ticks, liquidity and salt, owned by the modify-liquidity router.
    function _twin(int24[2] memory los, int24[2] memory his, uint128[2] memory liqs, uint256 n)
        internal
        returns (PoolKey memory twin)
    {
        twin = _twinKey();
        manager.initialize(twin, SQRT_PRICE_1_1);
        _addBackground(twin, 20 * liq);
        for (uint256 i; i < n; ++i) {
            if (liqs[i] == 0) continue;
            modifyLiquidityRouter.modifyLiquidity(
                twin, ModifyLiquidityParams(los[i], his[i], int256(uint256(liqs[i])), bytes32(i + 1)), ""
            );
        }
    }

    function _twin1(uint128 liquidity) internal returns (PoolKey memory) {
        return _twin([lo, int24(0)], [hi, int24(0)], [liquidity, uint128(0)], 1);
    }

    /// @dev Expected knock-out amounts of a series, from v4-core math and the twin pool's fee growth
    ///      (the twin has the same liquidity at every tick, so the same fee growth).
    function _expected(PoolKey memory twin, uint256 salt, int24 l, int24 h, uint128 liquidity)
        internal
        view
        returns (Expected memory e)
    {
        PoolId twinId = twin.toId();
        e.x = 0;
        e.y = _fullY(l, h, liquidity);
        (uint256 g0, uint256 g1) = manager.getFeeGrowthInside(twinId, l, h);
        (, uint256 last0, uint256 last1) =
            manager.getPositionInfo(twinId, address(modifyLiquidityRouter), l, h, bytes32(salt));
        uint256 f0;
        uint256 f1;
        unchecked {
            f0 = FullMath.mulDiv(g0 - last0, liquidity, Q128);
            f1 = FullMath.mulDiv(g1 - last1, liquidity, Q128);
        }
        (e.feeBase, e.feeQuote) = b0 ? (f0, f1) : (f1, f0);
        e.base0 = _baseOut(l, h, liquidity);
        e.notional = _strikeQuote(l, h, e.base0);
        uint256 cap = _capQuote(l, h, e.base0);
        uint256 uncapped = e.y > e.notional ? e.y - e.notional : 0;
        e.claimFunded = uncapped < cap ? uncapped : cap;
    }

    /// @dev Asserts a knocked-out series against the expected amounts (I7, I9).
    function _assertKnockedOut(uint256 id, Expected memory e) internal view {
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "status");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "phase");
        assertEq(_positionLiquidity(id), 0, "position removed");
        assertEq(s.base0, e.base0, "base0");
        assertEq(s.notionalQuote, e.notional, "notional");
        assertEq(s.claimFunded, e.claimFunded, "claimFunded");
        assertEq(s.feeBase, e.feeBase, "feeBase");
        assertEq(s.feeQuote, e.feeQuote, "feeQuote");
        assertEq(s.lpBase, e.x + e.feeBase, "lpBase");
        assertEq(s.lpQuote, e.y + e.feeQuote - e.claimFunded, "lpQuote");
        assertEq(s.unpaidBase, e.x + e.feeBase, "unpaidBase");
        assertEq(s.unpaidQuote, e.y + e.feeQuote, "unpaidQuote");
        // I9: exact conservation at closure.
        assertEq(s.lpQuote + s.claimFunded, e.y + e.feeQuote, "quote conserved");
        assertEq(s.lpBase, e.x + e.feeBase, "base conserved");
        assertEq(s.closeSqrtPriceX96, _sqrtPrice(), "close price");
        assertEq(s.closedAt, block.timestamp, "closedAt");
    }

    function _assertNoErc20() internal view {
        assertEq(_erc20(currency0, address(hook)), 0, "hook erc20 0");
        assertEq(_erc20(currency1, address(hook)), 0, "hook erc20 1");
    }

    function _upLimit(int24 docTick) internal view returns (uint160) {
        return TickMath.getSqrtPriceAtTick(_poolTick(docTick));
    }

    function _priceLimitUp() internal view returns (uint160) {
        return b0 ? MAX_PRICE_LIMIT : MIN_PRICE_LIMIT;
    }

    function _balances(address who) internal view returns (uint256, uint256) {
        return (_erc20(currency0, who), _erc20(currency1, who));
    }

    // ------------------------------------------------------------------------------------------------
    // The crossing swap
    // ------------------------------------------------------------------------------------------------

    /// A third party's exact-input swap crosses the cap tick: the latch runs inside that swap, the swap
    /// succeeds, and the swapper gets exactly what the twin pool without the hook gives for the same swap.
    function test_crossingSwap_latchesAndSwapperGetsTwinAmounts() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        PoolKey memory twin = _twin1(liq);
        assertFalse(_entered(_tick(), lo, hi), "starts below the strike");

        int256 amountIn = -40_000e18;
        (uint256 a0, uint256 a1) = _balances(swapper);
        BalanceDelta dHook = _swap(key, _upIsZeroForOne(), amountIn, _priceLimitUp());
        (uint256 h0, uint256 h1) = _balances(swapper);
        assertTrue(_filled(_tick(), lo, hi), "the swap crossed the cap tick");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "latched inside the swap");

        BalanceDelta dTwin = _swap(twin, _upIsZeroForOne(), amountIn, _priceLimitUp());
        (uint256 t0, uint256 t1) = _balances(swapper);
        assertEq(BalanceDelta.unwrap(dHook), BalanceDelta.unwrap(dTwin), "same BalanceDelta");
        assertEq(int256(h0) - int256(a0), int256(t0) - int256(h0), "same currency0 change");
        assertEq(int256(h1) - int256(a1), int256(t1) - int256(h1), "same currency1 change");
        assertGt(dHook.amount0() > 0 ? dHook.amount0() : dHook.amount1(), 0, "swapper received tokens");
        (uint160 sqrtHook,,,) = manager.getSlot0(poolId);
        (uint160 sqrtTwin,,,) = manager.getSlot0(twin.toId());
        assertEq(sqrtHook, sqrtTwin, "same final price");
    }

    /// Same comparison by snapshot: the identical swap with the latch disarmed returns the same delta.
    function test_I5_crossingSwap_sameDeltaAsWithLatchDisarmed() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        uint256 snap = vm.snapshotState();
        hook.harnessSetMode(id, 0); // disarm
        BalanceDelta dOff = _swapToPrice(key, _upLimit(800));
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live), "not latched when disarmed");
        vm.revertToState(snap);
        BalanceDelta dOn = _swapToPrice(key, _upLimit(800));
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "latched");
        assertEq(BalanceDelta.unwrap(dOn), BalanceDelta.unwrap(dOff), "same BalanceDelta");
    }

    /// Exact conservation: the position's removal amounts (principal and fees, here in both currencies)
    /// equal the hook's claims afterwards and the series' ledger, and match the twin position removed at
    /// the same pool state.
    function test_I7_I9_latch_exactConservation_withFeesInBothCurrencies() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        PoolKey memory twin = _twin1(liq);
        // Trade inside the range both ways on both pools so fees accrue in base and in quote.
        int24[3] memory path = [int24(450), int24(300), int24(800)];
        for (uint256 i; i < 3; ++i) {
            uint256 beforeSwap = gasleft();
            _swapToPrice(key, _upLimit(path[i]));
            uint256 swapGas = beforeSwap - gasleft();
            if (i == 2) console2.log("two-fee cap, gas:", swapGas);
            _swapToPrice(twin, _upLimit(path[i]));
        }
        assertTrue(_filled(_tick(), lo, hi), "crossed");
        Expected memory e = _expected(twin, 1, lo, hi, liq);
        assertGt(e.feeBase, 0, "base fees pending");
        assertGt(e.feeQuote, 0, "quote fees pending");
        assertGt(e.claimFunded, 0, "claim funded");
        _assertKnockedOut(id, e);

        // The hook holds exactly what the removal returned, as claims; no ERC-20.
        assertEq(_claims(base), e.x + e.feeBase, "base claims");
        assertEq(_claims(quoteC), e.y + e.feeQuote, "quote claims");
        _assertNoErc20();

        // The twin position removed now returns the same amounts.
        BalanceDelta removed = modifyLiquidityRouter.modifyLiquidity(
            twin, ModifyLiquidityParams(lo, hi, -int256(uint256(liq)), bytes32(uint256(1))), ""
        );
        assertEq(uint256(int256(removed.amount0())), _claims(currency0), "twin removal currency0");
        assertEq(uint256(int256(removed.amount1())), _claims(currency1), "twin removal currency1");
    }

    // ------------------------------------------------------------------------------------------------
    // Swaps that must not latch
    // ------------------------------------------------------------------------------------------------

    /// Into the range and back out without reaching the cap: no latch, nothing moves.
    function test_enterAndLeave_doesNotLatch() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        _swapToPrice(key, _upLimit(400));
        assertTrue(_entered(_tick(), lo, hi), "inside the range");
        assertFalse(_filled(_tick(), lo, hi), "not filled");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live));
        _swapToPrice(key, _upLimit(0));
        assertFalse(_entered(_tick(), lo, hi), "left the range");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live));
        assertEq(_positionLiquidity(id), liq, "position intact");
        assertEq(_claims(currency0) + _claims(currency1), 0, "no claims");
        assertEq(hook.harnessWatch().mode0, 3, "still armed");
    }

    /// One sqrt-price unit short of the cap tick: not latched.
    function test_oneUnitShortOfCap_doesNotLatch() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        uint160 capPrice = TickMath.getSqrtPriceAtTick(b0 ? hi : lo);
        _swapToPrice(key, b0 ? capPrice - 1 : capPrice + 1);
        assertFalse(_filled(_tick(), lo, hi), "one unit short");
        assertEq(_tick(), b0 ? hi - 1 : lo, "tick next to the cap");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live));
        assertEq(_positionLiquidity(id), liq);
    }

    /// A lapsed series is not latched.
    function test_lapsedSeries_isNotLatched() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        vm.warp(hook.receipt(id).expiry);
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Lapsed));
        _swapToPrice(key, _upLimit(800));
        assertTrue(_filled(_tick(), lo, hi), "crossed");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Lapsed), "not latched");
        assertEq(_positionLiquidity(id), liq);
    }

    // ------------------------------------------------------------------------------------------------
    // Two series
    // ------------------------------------------------------------------------------------------------

    function _twoSeries() internal returns (uint256 idA, uint256 idB, uint128 liqB, PoolKey memory twin) {
        liqB = _liquidityFor(lo2, hi2, 500e18);
        idA = _liveSeries(STRIKE, CAP, liq);
        idB = _liveSeries(300, 1000, liqB);
        twin = _twin([lo, lo2], [hi, hi2], [liq, liqB], 2);
    }

    /// Two live series with different ranges: the swap fills one and stops inside the other.
    function test_twoSeries_oneLatchesOneDoesNot() public {
        (uint256 idA, uint256 idB, uint128 liqB, PoolKey memory twin) = _twoSeries();
        BalanceDelta dHook = _swapToPrice(key, _upLimit(800));
        BalanceDelta dTwin = _swapToPrice(twin, _upLimit(800));
        assertEq(BalanceDelta.unwrap(dHook), BalanceDelta.unwrap(dTwin), "same delta");
        assertTrue(_filled(_tick(), lo, hi), "A filled");
        assertTrue(_entered(_tick(), lo2, hi2) && !_filled(_tick(), lo2, hi2), "inside B");

        Expected memory eA = _expected(twin, 1, lo, hi, liq);
        _assertKnockedOut(idA, eA);
        assertEq(uint8(hook.phase(idB)), uint8(IRangeCall.Phase.Live), "B live");
        assertEq(_positionLiquidity(idB), liqB, "B intact");
        RangeCallHook.Series memory sB = hook.harnessSeries(idB);
        assertEq(sB.unpaidBase + sB.unpaidQuote, 0, "B ledger untouched");
        assertEq(_claims(quoteC), eA.y + eA.feeQuote, "claims are A's only");
        (uint256 e0, uint256 e1) = hook.activeSeries();
        assertEq(e0, 0, "A's entry released");
        assertEq(e1, idB, "B still watched");
    }

    /// One swap crosses both cap ticks: both latched in the same swap, each with its own exact amounts.
    function test_I22_twoSeries_oneSwapCrossesBoth() public {
        (uint256 idA, uint256 idB, uint128 liqB, PoolKey memory twin) = _twoSeries();
        uint256 g = gasleft();
        BalanceDelta dHook = _swapToPrice(key, _upLimit(1100));
        g -= gasleft();
        uint256 gt = gasleft();
        BalanceDelta dTwin = _swapToPrice(twin, _upLimit(1100));
        gt -= gasleft();
        console2.log("gas, swap crossing two cap ticks with two latches:", g);
        console2.log("gas, same swap in the twin pool without the hook:  ", gt);
        assertEq(BalanceDelta.unwrap(dHook), BalanceDelta.unwrap(dTwin), "same delta");
        assertTrue(_filled(_tick(), lo, hi) && _filled(_tick(), lo2, hi2), "both filled");

        Expected memory eA = _expected(twin, 1, lo, hi, liq);
        Expected memory eB = _expected(twin, 2, lo2, hi2, liqB);
        _assertKnockedOut(idA, eA);
        _assertKnockedOut(idB, eB);
        assertEq(_claims(quoteC), eA.y + eA.feeQuote + eB.y + eB.feeQuote, "quote claims = both removals");
        assertEq(_claims(base), eA.feeBase + eB.feeBase, "base claims = both removals");
        (uint256 e0, uint256 e1) = hook.activeSeries();
        assertEq(e0 + e1, 0, "both entries released");
        _assertNoErc20();
    }

    // ------------------------------------------------------------------------------------------------
    // The latch never makes a third party's swap revert
    // ------------------------------------------------------------------------------------------------

    /// The swap ends exactly on the cap tick price: the pool leaves the tick on the filled side and latches.
    function test_I6_swapEndsExactlyOnCapTick_latches() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        PoolKey memory twin = _twin1(liq);
        uint160 capPrice = TickMath.getSqrtPriceAtTick(b0 ? hi : lo);
        BalanceDelta dHook = _swapToPrice(key, capPrice);
        BalanceDelta dTwin = _swapToPrice(twin, capPrice);
        assertEq(_sqrtPrice(), capPrice, "stopped exactly on the cap price");
        assertEq(_tick(), b0 ? hi : lo - 1, "tick left on the filled side");
        assertEq(BalanceDelta.unwrap(dHook), BalanceDelta.unwrap(dTwin), "same delta");
        _assertKnockedOut(id, _expected(twin, 1, lo, hi, liq));
    }

    /// Exact-output swap across the cap.
    function test_exactOutputSwap_latches() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        PoolKey memory twin = _twin1(liq);
        int256 amountOut = 30_000e18; // base bought from the pool
        BalanceDelta dHook = _swap(key, _upIsZeroForOne(), amountOut, _priceLimitUp());
        BalanceDelta dTwin = _swap(twin, _upIsZeroForOne(), amountOut, _priceLimitUp());
        assertTrue(_filled(_tick(), lo, hi), "crossed");
        assertEq(b0 ? dHook.amount0() : dHook.amount1(), int128(amountOut), "exact output delivered");
        assertEq(BalanceDelta.unwrap(dHook), BalanceDelta.unwrap(dTwin), "same delta");
        _assertKnockedOut(id, _expected(twin, 1, lo, hi, liq));
    }

    /// Crossing again after the latch, both ways, never reverts and changes nothing.
    function test_crossingAgainAfterLatch() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        _swapToPrice(key, _upLimit(800));
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut));
        RangeCallHook.Series memory before = hook.harnessSeries(id);
        uint256 c0 = _claims(currency0);
        uint256 c1 = _claims(currency1);
        _swapToPrice(key, _upLimit(-100));
        assertFalse(_entered(_tick(), lo, hi), "back below the strike");
        _swapToPrice(key, _upLimit(900));
        assertTrue(_filled(_tick(), lo, hi), "crossed again");
        _swap(key, !_upIsZeroForOne(), 1e18, b0 ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT); // exact output down
        RangeCallHook.Series memory afterAll = hook.harnessSeries(id);
        assertEq(uint8(afterAll.status), uint8(IRangeCall.Status.KnockedOut));
        assertEq(afterAll.claimFunded, before.claimFunded, "claim unchanged");
        assertEq(afterAll.unpaidQuote, before.unpaidQuote, "ledger unchanged");
        assertEq(_claims(currency0), c0);
        assertEq(_claims(currency1), c1);
    }

    /// Dust liquidity: the saturating claim keeps the latch from reverting.
    function test_dustLiquidity_latches() public {
        uint128 dust = 42;
        uint256 id = _liveSeries(STRIKE, CAP, dust);
        PoolKey memory twin = _twin1(dust);
        Expected memory e = _expected(twin, 1, lo, hi, dust);
        assertLt(e.y, e.notional, "the uncapped claim is negative");
        _swapToPrice(key, _upLimit(800));
        _swapToPrice(twin, _upLimit(800));
        e = _expected(twin, 1, lo, hi, dust);
        assertEq(e.claimFunded, 0, "saturates to zero");
        _assertKnockedOut(id, e);
        assertEq(_claims(quoteC), e.y + e.feeQuote);
    }

    /// One liquidity unit: the removal returns nothing, nothing is minted, the swap succeeds.
    function test_singleLiquidityUnit_latches() public {
        uint256 id = _liveSeries(STRIKE, CAP, 1);
        assertEq(_fullY(lo, hi, 1), 0, "removal returns nothing");
        _swapToPrice(key, _upLimit(800));
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut));
        assertEq(_positionLiquidity(id), 0, "removed");
        assertEq(s.claimFunded, 0);
        assertEq(_claims(currency0) + _claims(currency1), s.unpaidBase + s.unpaidQuote, "claims = ledger");
    }

    /// A live series with zero deposits: nothing to remove, the swap succeeds.
    function test_zeroDepositSeries_latches() public {
        uint256 id = _liveSeries(STRIKE, CAP, 0);
        assertEq(hook.harnessSeries(id).liquidity, 0);
        _swapToPrice(key, _upLimit(800));
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut));
        assertEq(s.claimFunded + s.unpaidBase + s.unpaidQuote, 0);
        assertEq(_claims(currency0) + _claims(currency1), 0);
    }

    /// An unsold series with zero deposits is only flagged `Entered`; it is never latched.
    function test_zeroDepositPreSale_isFlaggedNotLatched() public {
        uint256 id = _open(STRIKE, CAP);
        vm.expectEmit(true, false, false, false, address(hook));
        emit IRangeCall.RangeEntered(id, 0);
        _swapToPrice(key, _upLimit(800));
        assertTrue(_filled(_tick(), lo, hi), "far beyond the cap");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Void));
        assertEq(uint8(hook.harnessSeries(id).status), uint8(IRangeCall.Status.PreSale));
        assertEq(hook.harnessWatch().mode0, 2, "entered");
    }

    // ------------------------------------------------------------------------------------------------
    // Gas
    // ------------------------------------------------------------------------------------------------

    /// Logs the gas of a crossing swap with the latch, of the same swap with the latch disarmed (snapshot),
    /// and of the same swap in the twin pool without a hook. Both pools are warmed first by a small swap in
    /// the other direction, so cold-account costs do not count against either side.
    function test_gas_crossingSwap_withLatch_vsNoHook() public {
        uint256 id = _liveSeries(STRIKE, CAP, liq);
        PoolKey memory twin = _twin1(liq);
        _swap(key, !_upIsZeroForOne(), -1e15, b0 ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT);
        _swap(twin, !_upIsZeroForOne(), -1e15, b0 ? MIN_PRICE_LIMIT : MAX_PRICE_LIMIT);
        uint160 target = _upLimit(800);

        uint256 snap = vm.snapshotState();
        hook.harnessSetMode(id, 0);
        uint256 gOff = gasleft();
        _swapToPrice(key, target);
        gOff -= gasleft();
        vm.revertToState(snap);

        uint256 g = gasleft();
        _swapToPrice(key, target);
        g -= gasleft();
        uint256 gt = gasleft();
        _swapToPrice(twin, target);
        gt -= gasleft();
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "the measured swap latched");
        console2.log(b0 ? "base = currency0" : "base = currency1");
        console2.log("gas, crossing swap with the latch:             ", g);
        console2.log("gas, same swap with the latch disarmed:        ", gOff);
        console2.log("gas, same swap in the twin pool without a hook:", gt);
        console2.log("gas, latch overhead over the hookless pool:    ", g - gt);
        assertGt(g, gt);
    }
}

contract RangeCallLatchBase0Test is RangeCallLatchTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallLatchBase1Test is RangeCallLatchTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
