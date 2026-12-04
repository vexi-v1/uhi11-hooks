// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Vm} from "forge-std/Vm.sol";
import {HookTest} from "../common/HookTest.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId, PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {LiquidityAmounts} from "v4-core/test/utils/LiquidityAmounts.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @title RangeCallFixture
/// @notice Shared fixture for the RangeCall tests: the real PoolManager, the hook (through its test harness)
///         and helpers that work in the document's orientation, so every suite runs in both token orders.
/// @dev "Document ticks" are the ticks of the specification for base = currency0 (strike +200, cap +690).
///      For base = currency1 the pool ticks are the negated document ticks.
abstract contract RangeCallFixture is HookTest {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    uint24 internal constant FEE = 500;
    int24 internal constant SPACING = 10;
    uint256 internal constant MIN_LOT = 1000e18;
    uint128 internal constant MAX_BASE = 25_000e18;
    uint16 internal constant RESERVE_BPS = 20;
    int24 internal constant STRIKE = 200;
    int24 internal constant CAP = 690;
    uint256 internal constant Q128 = 1 << 128;
    uint256 internal constant Q96 = 1 << 96;
    uint160 internal constant HOOK_FLAGS = 0x2040;

    RangeCallHookHarness internal hook;
    PoolId internal poolId;
    bool internal b0;
    Currency internal base;
    Currency internal quoteC;

    address internal curator = makeAddr("curator");
    address internal swapper = makeAddr("swapper");
    address internal lpA = makeAddr("lpA");
    address internal lpB = makeAddr("lpB");
    address internal lpC = makeAddr("lpC");
    address internal lpD = makeAddr("lpD");

    /// @dev Selects the token order of the suite.
    function _baseIsCurrency0() internal pure virtual returns (bool);

    /// @dev Floor of the hooks the fixture deploys, in basis points of the range base; 0 is the hook without
    ///      a floor.
    function floorBps() internal view virtual returns (uint16) {
        return 0;
    }

    /// Deploys the PoolManager, the routers, two tokens and the hook (which creates its pool); funds the swapper.
    function setUp() public virtual {
        vm.warp(1_750_000_000);
        _deployCore();
        b0 = _baseIsCurrency0();
        hook = _deployRangeCall(1);
        key = hook.poolKey();
        poolId = key.toId();
        (base, quoteC) = b0 ? (currency0, currency1) : (currency1, currency0);
        _fund(currency0, swapper, 1e40, address(swapRouter));
        _fund(currency1, swapper, 1e40, address(swapRouter));
    }

    function _deployRangeCall(uint160 slot) internal returns (RangeCallHookHarness) {
        return RangeCallHookHarness(
            _deployHook(
                "RangeCallHookHarness.sol:RangeCallHookHarness",
                abi.encode(manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, MIN_LOT, floorBps()),
                HOOK_FLAGS,
                slot
            )
        );
    }

    // ------------------------------------------------------------------------------------------------
    // Orientation helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Pool ticks of a range given by its document strike and cap ticks.
    function _range(int24 strikeDoc, int24 capDoc) internal view returns (int24 lo, int24 hi) {
        return b0 ? (strikeDoc, capDoc) : (-capDoc, -strikeDoc);
    }

    /// @dev Pool tick for a document tick.
    function _poolTick(int24 docTick) internal view returns (int24) {
        return b0 ? docTick : -docTick;
    }

    function _tick() internal view returns (int24 tick) {
        (, tick,,) = manager.getSlot0(poolId);
    }

    function _sqrtPrice() internal view returns (uint160 sqrtPriceX96) {
        (sqrtPriceX96,,,) = manager.getSlot0(poolId);
    }

    /// @dev Whether the pool tick is at or beyond the cap tick of the range [lo, hi] (§4.1 "completely filled").
    function _filled(int24 tick, int24 lo, int24 hi) internal view returns (bool) {
        return b0 ? tick >= hi : tick < lo;
    }

    /// @dev Whether the pool tick is inside or beyond the strike tick (§4.1 "entered").
    function _entered(int24 tick, int24 lo, int24 hi) internal view returns (bool) {
        return b0 ? tick >= lo : tick < hi;
    }

    // ------------------------------------------------------------------------------------------------
    // Independent formulas (v4-core libraries only, never RangeCallMath)
    // ------------------------------------------------------------------------------------------------

    function _sqrt(int24 lo, int24 hi) internal pure returns (uint160 sL, uint160 sU) {
        return (TickMath.getSqrtPriceAtTick(lo), TickMath.getSqrtPriceAtTick(hi));
    }

    /// @dev Base the pool takes for adding `liquidity` below the range (rounded up).
    function _baseIn(int24 lo, int24 hi, uint128 liquidity) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        return b0
            ? SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, true)
            : SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, true);
    }

    /// @dev Base the pool returns for removing `liquidity` below the range (rounded down): `baseOf`.
    function _baseOut(int24 lo, int24 hi, uint128 liquidity) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        return b0
            ? SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, false)
            : SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, false);
    }

    /// @dev Quote the pool returns for removing `liquidity` above the range (full-range `y`, rounded down).
    function _fullY(int24 lo, int24 hi, uint128 liquidity) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        return b0
            ? SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, false)
            : SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, false);
    }

    /// @dev §6.3, recomputed with FullMath.
    function _strikeQuote(int24 lo, int24 hi, uint256 n) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        if (b0) return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, sL, Q96), sL, Q96);
        return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, Q96, sU), Q96, sU);
    }

    /// @dev §6.5, recomputed with FullMath.
    function _capQuote(int24 lo, int24 hi, uint256 b) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        if (b0) return FullMath.mulDiv(FullMath.mulDiv(b, sL, Q96), sU - sL, Q96);
        return FullMath.mulDiv(FullMath.mulDiv(FullMath.mulDiv(b, Q96, sU), Q96, sL), sU - sL, sU);
    }

    /// @dev Liquidity holding `amount` base over the range.
    function _liquidityFor(int24 lo, int24 hi, uint256 amount) internal view returns (uint128) {
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        return b0
            ? LiquidityAmounts.getLiquidityForAmount0(sL, sU, amount)
            : LiquidityAmounts.getLiquidityForAmount1(sL, sU, amount);
    }

    // ------------------------------------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------------------------------------

    function _schedule() internal view returns (uint40 start, uint40 end, uint40 expiry) {
        start = uint40(block.timestamp + 1 hours);
        end = start + 1 hours;
        expiry = start + 7 days;
    }

    /// @dev Opens the default series shape at the given document ticks.
    function _open(int24 strikeDoc, int24 capDoc) internal returns (uint256 id) {
        (int24 lo, int24 hi) = _range(strikeDoc, capDoc);
        (uint40 start, uint40 end, uint40 expiry) = _schedule();
        vm.prank(curator);
        id = hook.openSeries(lo, hi, start, end, expiry, RESERVE_BPS, MAX_BASE);
    }

    function _ticksOf(uint256 id) internal view returns (int24 lo, int24 hi) {
        IRangeCall.Receipt memory r = hook.receipt(id);
        return (r.tickLower, r.tickUpper);
    }

    /// @dev Gives `lp` a large base balance and approves the hook, once.
    function _prepareLp(address lp) internal {
        MockERC20 token = MockERC20(Currency.unwrap(base));
        if (token.allowance(lp, address(hook)) != 0) return;
        token.mint(lp, 1e36);
        vm.prank(lp);
        token.approve(address(hook), type(uint256).max);
    }

    /// @dev Funds `lp` with base, approves the hook and deposits `liquidity`.
    function _deposit(address lp, uint256 id, uint128 liquidity) internal returns (uint256 baseIn) {
        _prepareLp(lp);
        vm.prank(lp);
        baseIn = hook.deposit(id, liquidity, type(uint256).max);
    }

    /// @dev Background option A: one wide position [-6000, 6000] owned by the modify-liquidity router.
    function _addBackground(PoolKey memory k, uint128 liquidity) internal {
        modifyLiquidityRouter.modifyLiquidity(k, ModifyLiquidityParams(-6000, 6000, int256(uint256(liquidity)), 0), "");
    }

    /// @dev A swap by the third-party `swapper`.
    function _swap(PoolKey memory k, bool zeroForOne, int256 amountSpecified, uint160 limit)
        internal
        returns (BalanceDelta delta)
    {
        vm.prank(swapper);
        delta = swapRouter.swap(
            k, SwapParams(zeroForOne, amountSpecified, limit), PoolSwapTest.TestSettings(false, false), ""
        );
    }

    /// @dev Exact-input swap by `swapper` that stops at pool sqrt price `target`.
    function _swapToPrice(PoolKey memory k, uint160 target) internal returns (BalanceDelta) {
        (uint160 now_,,,) = manager.getSlot0(k.toId());
        return _swap(k, target < now_, -1e36, target);
    }

    /// @dev Exact-input swap of `key` that stops at the price of document tick `docTick`.
    function _swapToDocTick(int24 docTick) internal returns (BalanceDelta) {
        return _swapToPrice(key, TickMath.getSqrtPriceAtTick(_poolTick(docTick)));
    }

    /// @dev Whether a swap moving the document price up is `zeroForOne`.
    function _upIsZeroForOne() internal view returns (bool) {
        return !b0;
    }

    /// @dev The twin pool: same currencies, fee, spacing and price, no hook.
    function _twinKey() internal view returns (PoolKey memory) {
        return PoolKey(currency0, currency1, FEE, SPACING, IHooks(address(0)));
    }

    function _claims(Currency c) internal view returns (uint256) {
        return manager.balanceOf(address(hook), c.toId());
    }

    function _positionLiquidity(uint256 id) internal view returns (uint128 liquidity) {
        (int24 lo, int24 hi) = _ticksOf(id);
        (liquidity,,) = manager.getPositionInfo(poolId, address(hook), lo, hi, bytes32(id));
    }

    function _erc20(Currency c, address who) internal view returns (uint256) {
        return MockERC20(Currency.unwrap(c)).balanceOf(who);
    }

    // ------------------------------------------------------------------------------------------------
    // Auction helpers (stage 2)
    // ------------------------------------------------------------------------------------------------

    /// @dev Auction terms of §6.6, recomputed with v4-core math: reserve `R`, start `S`, cap `C`, notional `N`.
    struct Terms {
        uint256 base0;
        uint256 notional;
        uint256 reserve;
        uint256 start;
        uint256 cap;
    }

    function _terms(int24 lo, int24 hi, uint128 liquidity, uint16 reserveBps) internal view returns (Terms memory t) {
        t.base0 = _baseOut(lo, hi, liquidity);
        t.notional = _strikeQuote(lo, hi, t.base0);
        t.reserve = FullMath.mulDivRoundingUp(t.notional, reserveBps, 10_000);
        t.cap = _capQuote(lo, hi, t.base0);
        uint256 four = 4 * t.reserve;
        t.start = t.cap < four ? t.cap : four;
        if (t.start < t.reserve) t.start = t.reserve;
    }

    /// @dev `price(t) = S - floor((S - R) * (t - start) / (end - start))`.
    function _priceAt(Terms memory t, uint256 auctionStart, uint256 auctionEnd, uint256 at)
        internal
        pure
        returns (uint256)
    {
        return t.start - FullMath.mulDiv(t.start - t.reserve, at - auctionStart, auctionEnd - auctionStart);
    }

    /// @dev Gives `who` a large quote balance and approves the hook for it.
    function _prepareBidder(address who) internal {
        MockERC20 token = MockERC20(Currency.unwrap(quoteC));
        token.mint(who, 1e36);
        vm.prank(who);
        token.approve(address(hook), type(uint256).max);
    }

    /// @dev Bids as `who` (funded and approved first) and returns the price paid.
    function _bid(address who, uint256 id, address to) internal returns (uint256 price) {
        _prepareBidder(who);
        vm.prank(who);
        price = hook.bid(id, type(uint256).max, to);
    }

    /// @dev Fees the series' position would collect if removed now: `floor((inside - last) * L / 2^128)` per
    ///      currency, from `StateLibrary` reads of the PoolManager. Returned as (base fees, quote fees).
    function _pendingFees(uint256 id) internal view returns (uint256 feeBase, uint256 feeQuote) {
        (int24 lo, int24 hi) = _ticksOf(id);
        (uint128 l, uint256 last0, uint256 last1) = manager.getPositionInfo(poolId, address(hook), lo, hi, bytes32(id));
        (uint256 g0, uint256 g1) = manager.getFeeGrowthInside(poolId, lo, hi);
        uint256 f0;
        uint256 f1;
        unchecked {
            f0 = FullMath.mulDiv(g0 - last0, l, Q128);
            f1 = FullMath.mulDiv(g1 - last1, l, Q128);
        }
        (feeBase, feeQuote) = b0 ? (f0, f1) : (f1, f0);
    }

    /// @dev Deploys a second hook (its own pool) with another `minLotQuote` and makes it the fixture's hook.
    function _useHookWithMinLot(uint160 slot, uint256 minLot) internal {
        hook = RangeCallHookHarness(
            _deployHook(
                "RangeCallHookHarness.sol:RangeCallHookHarness",
                abi.encode(
                    manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, minLot, floorBps()
                ),
                HOOK_FLAGS,
                slot
            )
        );
        key = hook.poolKey();
        poolId = key.toId();
    }

    function _status(uint256 id) internal view returns (IRangeCall.Status) {
        return hook.receipt(id).status;
    }

    function _phaseOf(uint256 id) internal view returns (uint8) {
        return uint8(hook.phase(id));
    }

    function _wrongPhase(IRangeCall.Phase p) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(IRangeCall.WrongPhase.selector, p);
    }

    // ------------------------------------------------------------------------------------------------
    // Exercise helpers (stage 3), v4-core math only
    // ------------------------------------------------------------------------------------------------

    /// @dev Principal `(x, y)` that removing `liquidity` from [lo, hi] returns at the current pool state, by
    ///      role (§6.2), branching on the pool tick exactly like `Pool.modifyLiquidity`.
    function _principal(int24 lo, int24 hi, uint128 liquidity) internal view returns (uint256 x, uint256 y) {
        (uint160 sP, int24 t,,) = manager.getSlot0(poolId);
        (uint160 sL, uint160 sU) = _sqrt(lo, hi);
        uint256 a0;
        uint256 a1;
        if (t < lo) {
            a0 = SqrtPriceMath.getAmount0Delta(sL, sU, liquidity, false);
        } else if (t < hi) {
            a0 = SqrtPriceMath.getAmount0Delta(sP, sU, liquidity, false);
            a1 = SqrtPriceMath.getAmount1Delta(sL, sP, liquidity, false);
        } else {
            a1 = SqrtPriceMath.getAmount1Delta(sL, sU, liquidity, false);
        }
        (x, y) = b0 ? (a0, a1) : (a1, a0);
    }

    /// @dev §6.7 `valueQuote`, recomputed with FullMath.
    function _valueQuote(uint160 sP, uint256 n) internal view returns (uint256) {
        if (b0) return FullMath.mulDiv(FullMath.mulDiv(n, sP, Q96), sP, Q96);
        return FullMath.mulDiv(FullMath.mulDiv(n, Q96, sP), Q96, sP);
    }

    /// @dev A curator's record (§6.7), which the hook no longer stores: counts and sums over its series.
    struct Tally {
        uint32 opened;
        uint32 sold;
        uint32 unsold;
        uint32 exercised;
        uint32 knockedOut;
        uint32 lapsed;
        uint256 cumNotionalQuote;
        uint256 cumPremium;
        uint256 cumClaimFunded;
        uint256 cumBaseBought;
        uint256 cumStrikePaid;
        int256 cumVsPlain;
    }

    /// @dev Rebuilds the record of hook `h` from its events in `logs`, with the update rules the hook used
    ///      to apply on chain: `SeriesOpened` counts an open; `Sold` a sale with its notional and premium;
    ///      `Exercised` adds the claim, the purchase and `lpVsPlain`; `KnockedOut` adds the claim and
    ///      `premium - claimFunded`; `Closed` counts `Expired` as a lapse (`+premium`) and `Unsold` as unsold.
    ///      The premium of a series is read from its storage slot (s4).
    ///      With a floor, an `Exercised` on a series whose status is still `KnockedOut` is the exercise of the
    ///      floor after the knock-out: the series already counts as knocked out and its claim and premium are
    ///      already in, so it adds only the purchase and its value term, priced at the closure price (s12),
    ///      as the receipt's `lpVsPlain` does. Each sold series then counts exactly once.
    function _tally(address h, Vm.Log[] memory logs) internal view returns (Tally memory t) {
        for (uint256 i; i < logs.length; ++i) {
            Vm.Log memory l = logs[i];
            if (l.emitter != h || l.topics.length == 0) continue;
            bytes32 sig = l.topics[0];
            if (sig == IRangeCall.SeriesOpened.selector) {
                ++t.opened;
                continue;
            }
            if (sig == IRangeCall.Sold.selector) {
                (uint256 price,, uint256 notional) = abi.decode(l.data, (uint256, uint256, uint256));
                ++t.sold;
                t.cumNotionalQuote += notional;
                t.cumPremium += price;
                continue;
            }
            if (
                sig != IRangeCall.Exercised.selector && sig != IRangeCall.KnockedOut.selector
                    && sig != IRangeCall.Closed.selector
            ) continue;
            bytes32[14] memory w = IRangeCall(h).seriesSlots(uint256(l.topics[1]));
            int256 premium_ = int256(uint256(w[4]));
            if (sig == IRangeCall.Exercised.selector) {
                (uint256 bought, uint256 paid, uint256 c, uint160 sP) =
                    abi.decode(l.data, (uint256, uint256, uint256, uint160));
                t.cumBaseBought += bought;
                t.cumStrikePaid += paid;
                if (uint8(uint256(w[1]) >> 96) == uint8(IRangeCall.Status.KnockedOut)) {
                    // The floor bought after a knock-out: counted, claimed and premium-credited by `KnockedOut`.
                    uint256 floorValue = bought == 0 ? 0 : _valueQuote(uint160(uint256(w[12])), bought);
                    t.cumVsPlain -= int256(floorValue) - int256(paid);
                    continue;
                }
                ++t.exercised;
                t.cumClaimFunded += c;
                uint256 value = bought == 0 ? 0 : _valueQuote(sP, bought);
                t.cumVsPlain += premium_ - int256(c) - (int256(value) - int256(paid));
            } else if (sig == IRangeCall.KnockedOut.selector) {
                (uint256 c,) = abi.decode(l.data, (uint256, uint160));
                ++t.knockedOut;
                t.cumClaimFunded += c;
                t.cumVsPlain += premium_ - int256(c);
            } else {
                (uint8 st,,,) = abi.decode(l.data, (uint8, uint256, uint256, uint160));
                if (st == uint8(IRangeCall.Status.Expired)) {
                    ++t.lapsed;
                    t.cumVsPlain += premium_;
                } else {
                    ++t.unsold;
                }
            }
        }
    }

    /// @dev The rounding unit `u = strikeQuote(1)`.
    function _u(int24 lo, int24 hi) internal view returns (uint256) {
        return _strikeQuote(lo, hi, 1);
    }

    /// @dev Expected amounts of an exercise in the current block (§5.2 steps 2-5).
    struct Ex {
        uint256 x;
        uint256 y;
        uint256 feeBase;
        uint256 feeQuote;
        uint256 base0;
        uint256 sold;
        uint256 claim;
        uint256 baseBought;
        uint256 strikePaid;
        uint256 lpBase;
        uint256 lpQuote;
        uint160 sP;
    }

    function _expectExercise(uint256 id, uint256 baseToBuy) internal view returns (Ex memory e) {
        IRangeCall.Receipt memory r = hook.receipt(id);
        (int24 lo, int24 hi) = (r.tickLower, r.tickUpper);
        // The position in the pool: the shares less the liquidity the sale moved out as the floor.
        (e.x, e.y) = _principal(lo, hi, r.liquidity - hook.harnessSeries(id).floorLiquidity);
        (e.feeBase, e.feeQuote) = _pendingFees(id);
        e.base0 = r.base0;
        e.sold = e.base0 - e.x;
        uint256 strikeOfSold = _strikeQuote(lo, hi, e.sold);
        uint256 raw = e.y > strikeOfSold ? e.y - strikeOfSold : 0;
        uint256 cap = _capQuote(lo, hi, e.base0);
        e.claim = raw < cap ? raw : cap;
        e.baseBought = baseToBuy < e.x ? baseToBuy : e.x;
        e.strikePaid = _strikeQuote(lo, hi, e.baseBought);
        e.lpBase = e.x - e.baseBought + e.feeBase;
        e.lpQuote = e.y - e.claim + e.strikePaid + e.feeQuote;
        e.sP = _sqrtPrice();
    }

    /// @dev Asserts the stored result of an exercise against `e` and the identities of §6.9 (I8, I9, I10).
    function _assertExercised(uint256 id, Ex memory e) internal view {
        IRangeCall.Receipt memory r = hook.receipt(id);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.Exercised), "status Exercised");
        assertEq(r.claimFunded, e.claim, "claimFunded");
        assertTrue(r.claimPaid, "claimPaid at once");
        assertEq(r.baseBought, e.baseBought, "baseBought");
        assertEq(r.strikePaid, e.strikePaid, "strikePaid");
        assertEq(r.feeBase, e.feeBase, "feeBase");
        assertEq(r.feeQuote, e.feeQuote, "feeQuote");
        assertEq(r.lpBase, e.lpBase, "lpBase");
        assertEq(r.lpQuote, e.lpQuote, "lpQuote");
        assertEq(r.closeSqrtPriceX96, e.sP, "close price");
        assertEq(r.closedAt, block.timestamp, "closedAt");
        assertEq(_positionLiquidity(id), 0, "position removed");
        // I9 exact conservation.
        assertEq(e.y + e.feeQuote + r.strikePaid, r.claimFunded + r.lpQuote, "I9 quote");
        assertEq(e.x + e.feeBase, r.baseBought + r.lpBase, "I9 base");
        // I10 strike.
        (int24 lo, int24 hi) = (r.tickLower, r.tickUpper);
        assertEq(r.strikePaid, _strikeQuote(lo, hi, r.baseBought), "I10 strike");
        assertLe(r.baseBought, e.x, "I10 baseBought <= x");
        // I8 solvency.
        uint256 strikeOfSold = _strikeQuote(lo, hi, e.sold);
        assertLe(r.claimFunded, e.y > strikeOfSold ? e.y - strikeOfSold : 0, "I8 claim <= y - strike(sold)");
        assertLe(r.claimFunded, _capQuote(lo, hi, e.base0), "I8 claim <= cap");
        assertGe(r.lpQuote - r.feeQuote, (e.y < strikeOfSold ? e.y : strikeOfSold) + r.strikePaid, "I8 LP floor");
    }

    /// @dev Gives `who` quote tokens and approves the hook for them.
    function _fundQuote(address who, uint256 amount) internal {
        MockERC20 token = MockERC20(Currency.unwrap(quoteC));
        token.mint(who, amount);
        vm.prank(who);
        token.approve(address(hook), type(uint256).max);
    }

    /// @dev I3 without donations: the hook's claims equal the sum of the series ledgers, and it holds no ERC-20.
    ///      This is not an I4 check: the PoolManager reverts every unlock that leaves a delta open, so a delta
    ///      read here, after the entry point returned, is always zero. I4 is checked inside an unlock, by the
    ///      probe router and by the mock buyer during `onExercise`.
    ///      With a floor (F1) the base claims also hold each series' pending escrow; at `floorBps = 0` it is 0.
    function _assertCustody(uint256 lastId) internal view {
        uint256 sumBase;
        uint256 sumQuote;
        for (uint256 i = 1; i <= lastId; ++i) {
            RangeCallHookHarness.Series memory s = hook.harnessSeries(i);
            sumBase += uint256(s.unpaidBase) + s.escrow;
            sumQuote += s.unpaidQuote;
        }
        assertEq(_claims(base), sumBase, "I3/F1 base claims == escrow + ledgers");
        assertEq(_claims(quoteC), sumQuote, "I3 quote claims == ledgers");
        assertEq(_erc20(currency0, address(hook)), 0, "I3 no ERC-20 0");
        assertEq(_erc20(currency1, address(hook)), 0, "I3 no ERC-20 1");
    }
}
