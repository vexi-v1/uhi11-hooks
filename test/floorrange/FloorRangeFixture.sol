// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {HookTest} from "../common/HookTest.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {FixedPoint96} from "v4-core/src/libraries/FixedPoint96.sol";
import {FixedPoint128} from "v4-core/src/libraries/FixedPoint128.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @title FloorRangeFixture
/// @notice Shared fixture for the FloorRange tests: the real PoolManager, the hook, its pool and a twin pool
///         without a hook, funded actors, price helpers and an independent model of the expected amounts.
/// @dev Every test contract is abstract over `_baseIsCurrency0()` and is instantiated for both token
///      orders. Expected amounts use v4-core's libraries only, never the hook's views or FloorMath.
abstract contract FloorRangeFixture is HookTest {
    using StateLibrary for IPoolManager;

    uint160 internal constant FLAGS = uint160(Hooks.BEFORE_INITIALIZE_FLAG | Hooks.AFTER_SWAP_FLAG);
    uint24 internal constant FEE = 3000;
    int24 internal constant SPACING = 60;
    int24 internal constant TL = -840;
    int24 internal constant TU = 840;
    uint24 internal constant MIN_SHARE = 100_000;
    uint24 internal constant MAX_SHARE = 400_000;
    uint128 internal constant MAX_LIQ = 1_000_000e18;
    uint256 internal constant Q96 = FixedPoint96.Q96;
    uint256 internal constant Q128 = FixedPoint128.Q128;
    uint256 internal constant FUNDS = 1e30;
    uint256 internal constant PIPS = 1_000_000;

    FloorRangeHook internal hook;
    PoolId internal poolId;
    PoolKey internal twinKey;
    Currency internal base;
    Currency internal quote;

    address internal curator = makeAddr("curator");
    address internal lpA = makeAddr("lpA");
    address internal lpB = makeAddr("lpB");
    address internal lpC = makeAddr("lpC");
    address internal uw1 = makeAddr("uw1");
    address internal uw2 = makeAddr("uw2");
    address internal stranger = makeAddr("stranger");

    /// @dev Times of the last term opened with `_open`.
    uint40 internal depositEnd;
    uint40 internal auctionEnd;
    uint40 internal expiry;

    /// @dev Independent model of a term (section 6): the LP fee accumulator, the underwriter's fee share,
    ///      the escrow and the settlement, per term.
    struct Ghost {
        uint256 g0;
        uint256 g1;
        uint128 totalShares;
        uint256 collected0;
        uint256 collected1;
        uint256 paid0;
        uint256 paid1;
        uint256 collections;
        // stage 2
        uint256 uw0; // fees credited to the underwriter
        uint256 uw1;
        uint256 earned0; // fees collected after activation
        uint256 earned1;
        uint256 escrowTotal;
        uint256 escrowPaid;
        uint256 released;
        uint256 baseBought;
        uint256 baseClaimedEarly;
        uint128 sharesExercised;
        uint256 settled0;
        uint256 settled1;
        uint128 settledShares;
        uint256 ops; // withdrawals, exercises and claims (dust bound of I3)
    }

    mapping(uint256 => Ghost) internal ghost;
    mapping(uint256 => mapping(address => uint256[2])) internal ghostMark;
    mapping(uint256 => mapping(address => uint128)) internal ghostShares;

    /// @notice True when the base token is currency0.
    function _baseIsCurrency0() internal pure virtual returns (bool);

    /// @notice Deploys the PoolManager, the hook, its pool and a twin pool without a hook, and funds the actors.
    function setUp() public virtual {
        _deployCore();
        bool b0 = _baseIsCurrency0();
        (base, quote) = b0 ? (currency0, currency1) : (currency1, currency0);
        hook = FloorRangeHook(
            _deployHook(
                "FloorRangeHook.sol:FloorRangeHook", abi.encode(manager, base, quote, FEE, SPACING, curator), FLAGS, 1
            )
        );
        key = PoolKey(currency0, currency1, FEE, SPACING, IHooks(address(hook)));
        poolId = key.toId();
        manager.initialize(key, SQRT_PRICE_1_1);
        twinKey = PoolKey(currency0, currency1, FEE, SPACING, IHooks(address(0)));
        manager.initialize(twinKey, SQRT_PRICE_1_1);

        address[6] memory actors = [lpA, lpB, lpC, uw1, uw2, stranger];
        for (uint256 i; i < actors.length; i++) {
            _fund(currency0, actors[i], FUNDS, address(hook));
            _fund(currency1, actors[i], FUNDS, address(hook));
        }
    }

    // ------------------------------------------------------------------------------------------------
    // Terms
    // ------------------------------------------------------------------------------------------------

    function _defaultParams() internal view returns (IFloorRangeHook.TermParams memory p) {
        p = IFloorRangeHook.TermParams({
            tickLower: TL,
            tickUpper: TU,
            depositEnd: uint40(block.timestamp + 1 hours),
            auctionEnd: uint40(block.timestamp + 2 hours),
            expiry: uint40(block.timestamp + 2 hours + 7 days),
            minSharePips: MIN_SHARE,
            maxSharePips: MAX_SHARE,
            maxLiquidity: MAX_LIQ,
            minLiquidity: 0
        });
    }

    function _openWith(IFloorRangeHook.TermParams memory p) internal returns (uint256 termId) {
        vm.prank(curator);
        termId = hook.openTerm(p);
        depositEnd = p.depositEnd;
        auctionEnd = p.auctionEnd;
        expiry = p.expiry;
    }

    function _open() internal returns (uint256) {
        return _openWith(_defaultParams());
    }

    function _deposit(address lp, uint256 termId, uint128 liquidity) internal returns (uint256 a0, uint256 a1) {
        vm.prank(lp);
        (a0, a1) = hook.deposit(termId, liquidity, type(uint256).max, type(uint256).max);
    }

    function _underwrite(address uw, uint256 termId) internal returns (uint256 amount, uint24 share) {
        vm.prank(uw);
        (amount, share) = hook.underwrite(termId, block.timestamp);
    }

    /// @dev Opens a default term, deposits for lpA and lpB, warps to the auction and activates it with uw1.
    function _liveTerm(uint128 la, uint128 lb) internal returns (uint256 termId) {
        termId = _open();
        _deposit(lpA, termId, la);
        if (lb != 0) _deposit(lpB, termId, lb);
        vm.warp(depositEnd);
        _underwrite(uw1, termId);
    }

    function _assertPhase(uint256 termId, IFloorRangeHook.Phase expected) internal view {
        assertEq(uint256(hook.phaseOf(termId)), uint256(expected), "phase");
    }

    // ------------------------------------------------------------------------------------------------
    // Prices
    // ------------------------------------------------------------------------------------------------

    function _sqrt(int24 tick) internal pure returns (uint160) {
        return TickMath.getSqrtPriceAtTick(tick);
    }

    /// @dev Pool tick at which the base price equals 1.0001^baseTick.
    function _poolTick(int24 baseTick) internal pure returns (int24) {
        return _baseIsCurrency0() ? baseTick : -baseTick;
    }

    function _slot0(PoolKey memory k) internal view returns (uint160 sqrtPriceX96, int24 tick) {
        (sqrtPriceX96, tick,,) = manager.getSlot0(k.toId());
    }

    /// @dev Moves the price of pool `k` to `target` with one exact-input swap limited at `target`.
    function _moveTo(PoolKey memory k, uint160 target) internal returns (BalanceDelta d) {
        (uint160 cur,) = _slot0(k);
        if (cur == target) return d;
        d = swapRouter.swap(
            k,
            SwapParams({zeroForOne: target < cur, amountSpecified: -int256(FUNDS), sqrtPriceLimitX96: target}),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ZERO_BYTES
        );
    }

    /// @dev Moves the hooked pool to the base price 1.0001^baseTick.
    function _moveBase(int24 baseTick) internal {
        _moveTo(key, _sqrt(_poolTick(baseTick)));
    }

    /// @dev `rounds` round trips of the base price between +300 and -300 ticks, then back to price 1.
    function _churn(uint256 rounds) internal {
        for (uint256 i; i < rounds; i++) {
            _moveBase(300);
            _moveBase(-300);
        }
        _moveTo(key, SQRT_PRICE_1_1);
    }

    // ------------------------------------------------------------------------------------------------
    // Independent expected amounts (section 6, with v4-core libraries)
    // ------------------------------------------------------------------------------------------------

    function _floorPriceX96(int24 tl, int24 tu) internal pure returns (uint256) {
        uint160 sL = _sqrt(tl);
        uint160 sU = _sqrt(tu);
        if (_baseIsCurrency0()) return FullMath.mulDiv(sL, sL, Q96);
        return FullMath.mulDiv(1 << 192, Q96, sU) / sU;
    }

    function _maxBase(int24 tl, int24 tu, uint128 liquidity, bool roundUp) internal pure returns (uint256) {
        return _baseIsCurrency0()
            ? SqrtPriceMath.getAmount0Delta(_sqrt(tl), _sqrt(tu), liquidity, roundUp)
            : SqrtPriceMath.getAmount1Delta(_sqrt(tl), _sqrt(tu), liquidity, roundUp);
    }

    function _expectedEscrow(int24 tl, int24 tu, uint128 liquidity) internal pure returns (uint256) {
        if (liquidity == 0) return 0;
        return FullMath.mulDivRoundingUp(_maxBase(tl, tu, liquidity, true), _floorPriceX96(tl, tu), Q96);
    }

    /// @dev Principal the PoolManager charges for adding `liquidity` at the current price (inside the range).
    function _expectedAdd(int24 tl, int24 tu, uint128 liquidity) internal view returns (uint256 a0, uint256 a1) {
        (uint160 s,) = _slot0(key);
        a0 = SqrtPriceMath.getAmount0Delta(s, _sqrt(tu), liquidity, true);
        a1 = SqrtPriceMath.getAmount1Delta(_sqrt(tl), s, liquidity, true);
    }

    /// @dev Principal the PoolManager returns for removing `liquidity` at the current price.
    function _expectedRemove(int24 tl, int24 tu, uint128 liquidity) internal view returns (uint256 a0, uint256 a1) {
        (uint160 s, int24 tick) = _slot0(key);
        if (tick < tl) {
            a0 = SqrtPriceMath.getAmount0Delta(_sqrt(tl), _sqrt(tu), liquidity, false);
        } else if (tick < tu) {
            a0 = SqrtPriceMath.getAmount0Delta(s, _sqrt(tu), liquidity, false);
            a1 = SqrtPriceMath.getAmount1Delta(_sqrt(tl), s, liquidity, false);
        } else {
            a1 = SqrtPriceMath.getAmount1Delta(_sqrt(tl), _sqrt(tu), liquidity, false);
        }
    }

    /// @dev Fees the PoolManager would return for the term's position if it were touched now.
    function _positionFees(uint256 termId, int24 tl, int24 tu) internal view returns (uint256 f0, uint256 f1) {
        (uint128 liq, uint256 last0, uint256 last1) =
            manager.getPositionInfo(poolId, address(hook), tl, tu, bytes32(termId));
        if (liq == 0) return (0, 0);
        (uint256 in0, uint256 in1) = manager.getFeeGrowthInside(poolId, tl, tu);
        unchecked {
            f0 = FullMath.mulDiv(in0 - last0, liq, Q128);
            f1 = FullMath.mulDiv(in1 - last1, liq, Q128);
        }
    }

    function _positionLiquidity(uint256 termId, int24 tl, int24 tu) internal view returns (uint128 liq) {
        (liq,,) = manager.getPositionInfo(poolId, address(hook), tl, tu, bytes32(termId));
    }

    // ------------------------------------------------------------------------------------------------
    // Ghost model of LP fees (call before the hook action it models)
    // ------------------------------------------------------------------------------------------------

    /// @dev Models a fee collection of a term (section 6.6). Before activation and in a void term every
    ///      fee goes to the LPs; in an activated term the underwriter is credited `mulDiv(f, sharePips, PIPS)`.
    function _ghostCollect(uint256 termId, int24 tl, int24 tu) internal returns (uint256 f0, uint256 f1) {
        (f0, f1) = _positionFees(termId, tl, tu);
        Ghost storage g = ghost[termId];
        g.collected0 += f0;
        g.collected1 += f1;
        g.collections += 1;
        uint256 u0;
        uint256 u1;
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        if (t.activatedAt != 0) {
            u0 = FullMath.mulDiv(f0, t.sharePips, PIPS);
            u1 = FullMath.mulDiv(f1, t.sharePips, PIPS);
            g.uw0 += u0;
            g.uw1 += u1;
            g.earned0 += f0;
            g.earned1 += f1;
        }
        uint128 shares = g.totalShares;
        if (shares != 0) {
            unchecked {
                g.g0 += FullMath.mulDiv(f0 - u0, Q128, shares);
                g.g1 += FullMath.mulDiv(f1 - u1, Q128, shares);
            }
        } else {
            assertEq(f0 + f1, 0, "fees without shares");
        }
    }

    /// @dev Models paying an LP its pending fees and moving its marks.
    function _ghostSettle(uint256 termId, address lp) internal returns (uint256 o0, uint256 o1) {
        uint128 shares = ghostShares[termId][lp];
        uint256[2] storage mark = ghostMark[termId][lp];
        unchecked {
            o0 = FullMath.mulDiv(shares, ghost[termId].g0 - mark[0], Q128);
            o1 = FullMath.mulDiv(shares, ghost[termId].g1 - mark[1], Q128);
        }
        mark[0] = ghost[termId].g0;
        mark[1] = ghost[termId].g1;
        ghost[termId].paid0 += o0;
        ghost[termId].paid1 += o1;
    }

    /// @dev Expected pending fees of an LP without moving its marks.
    function _ghostPending(uint256 termId, address lp) internal view returns (uint256 o0, uint256 o1) {
        uint128 shares = ghostShares[termId][lp];
        uint256[2] storage mark = ghostMark[termId][lp];
        unchecked {
            o0 = FullMath.mulDiv(shares, ghost[termId].g0 - mark[0], Q128);
            o1 = FullMath.mulDiv(shares, ghost[termId].g1 - mark[1], Q128);
        }
    }

    function _bal(Currency c, address who) internal view returns (uint256) {
        return c.balanceOf(who);
    }

    /// @dev Deposit with exact checks of the balances, the shares and the fees paid against the model.
    function _depositChecked(address lp, uint256 termId, uint128 liquidity) internal {
        (uint256 e0, uint256 e1) = _expectedAddFor(termId, liquidity);
        _ghostCollectFor(termId);
        (uint256 o0, uint256 o1) = _ghostSettle(termId, lp);
        uint256 b0 = _bal(currency0, lp);
        uint256 b1 = _bal(currency1, lp);

        (uint256 a0, uint256 a1) = _deposit(lp, termId, liquidity);

        ghostShares[termId][lp] += liquidity;
        ghost[termId].totalShares += liquidity;
        assertEq(a0, e0, "deposit amount0");
        assertEq(a1, e1, "deposit amount1");
        // balance after = balance before - principal + pending fees paid on the earlier shares
        assertEq(_bal(currency0, lp) + e0, b0 + o0, "lp balance0 change");
        assertEq(_bal(currency1, lp) + e1, b1 + o1, "lp balance1 change");
        _assertShares(termId, lp);
    }

    /// @dev Withdrawal in Deposit or Void with exact checks against the model.
    struct Expected {
        uint256 principal0;
        uint256 principal1;
        uint256 fees0;
        uint256 fees1;
        uint256 balance0;
        uint256 balance1;
    }

    function _withdrawChecked(address lp, uint256 termId) internal returns (uint256 got0, uint256 got1) {
        uint128 shares = ghostShares[termId][lp];
        Expected memory e;
        (int24 tl, int24 tu) = _ticks(termId);
        (e.principal0, e.principal1) = _expectedRemove(tl, tu, shares);
        _ghostCollect(termId, tl, tu);
        (e.fees0, e.fees1) = _ghostSettle(termId, lp);
        e.balance0 = _bal(currency0, lp);
        e.balance1 = _bal(currency1, lp);

        vm.prank(lp);
        (uint256 a0, uint256 a1, uint256 f0, uint256 f1) = hook.withdraw(termId);

        ghostShares[termId][lp] = 0;
        ghost[termId].totalShares -= shares;
        ghost[termId].ops += 1;
        assertEq(a0, e.principal0, "withdraw amount0");
        assertEq(a1, e.principal1, "withdraw amount1");
        assertEq(f0, e.fees0, "withdraw fees0");
        assertEq(f1, e.fees1, "withdraw fees1");
        got0 = _bal(currency0, lp) - e.balance0;
        got1 = _bal(currency1, lp) - e.balance1;
        assertEq(got0, e.principal0 + e.fees0, "lp balance0 change");
        assertEq(got1, e.principal1 + e.fees1, "lp balance1 change");
        _assertShares(termId, lp);
    }

    /// @dev I1: shares, totalShares and the position's liquidity agree with the model.
    function _assertShares(uint256 termId, address lp) internal view {
        (int24 tl, int24 tu) = _ticks(termId);
        assertEq(hook.lpAccount(termId, lp).shares, ghostShares[termId][lp], "lp shares");
        assertEq(hook.getTerm(termId).totalShares, ghost[termId].totalShares, "totalShares");
        assertEq(_positionLiquidity(termId, tl, tu), ghost[termId].totalShares, "position liquidity");
    }

    function _expectedAddFor(uint256 termId, uint128 liquidity) internal view returns (uint256, uint256) {
        (int24 tl, int24 tu) = _ticks(termId);
        return _expectedAdd(tl, tu, liquidity);
    }

    function _ghostCollectFor(uint256 termId) internal returns (uint256, uint256) {
        (int24 tl, int24 tu) = _ticks(termId);
        return _ghostCollect(termId, tl, tu);
    }

    /// @dev The range of a term (configuration input, fixed at `openTerm`).
    function _ticks(uint256 termId) internal view returns (int24 tl, int24 tu) {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        (tl, tu) = (t.tickLower, t.tickUpper);
    }

    // ------------------------------------------------------------------------------------------------
    // Stage 2: checked activation, exercise, release, settlement, withdrawal and claim
    // ------------------------------------------------------------------------------------------------

    /// @dev Base and quote parts of a pair of currency0/currency1 amounts.
    function _baseQuote(uint256 v0, uint256 v1) internal pure returns (uint256 b, uint256 q) {
        (b, q) = _baseIsCurrency0() ? (v0, v1) : (v1, v0);
    }

    /// @dev Expected floor payout of `liquidity` in a term's range: mulDiv(maxBase(l, down), K, 2^96).
    function _expectedFloorPayout(uint256 termId, uint128 liquidity) internal view returns (uint256) {
        (int24 tl, int24 tu) = _ticks(termId);
        return FullMath.mulDiv(_maxBase(tl, tu, liquidity, false), _floorPriceX96(tl, tu), Q96);
    }

    /// @dev Opens a default term, deposits for lpA and lpB with exact checks, and activates it with uw1.
    function _liveTermChecked(uint128 la, uint128 lb) internal returns (uint256 termId) {
        termId = _open();
        _depositChecked(lpA, termId, la);
        if (lb != 0) _depositChecked(lpB, termId, lb);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, termId);
    }

    /// @dev `underwrite` with the activation collection modelled and the escrow pulled checked exactly.
    function _underwriteChecked(address uw, uint256 termId) internal returns (uint256 amount) {
        (int24 tl, int24 tu) = _ticks(termId);
        uint256 expected = _expectedEscrow(tl, tu, ghost[termId].totalShares);
        _ghostCollect(termId, tl, tu); // activatedAt is still 0: LP-only
        uint256 before = _bal(quote, uw);
        (amount,) = _underwrite(uw, termId);
        assertEq(amount, expected, "escrow pulled");
        assertEq(before - _bal(quote, uw), expected, "underwriter paid the escrow");
        ghost[termId].escrowTotal = expected;
    }

    struct ExerciseExp {
        uint256 base;
        uint256 quotePrincipal;
        uint256 fromEscrow;
        uint256 feeBase; // pending LP fees paid to the exercising LP
        uint256 feeQuote;
        uint256 collectedBase; // fees the PoolManager pays the hook in this call
        uint256 collectedQuote;
        uint256 lpBase;
        uint256 lpQuote;
        uint256 hookBase;
        uint256 hookQuote;
        uint128 exercisedBefore;
    }

    /// @dev Exercise with every amount checked against the model (I4): the principal the PoolManager pays
    ///      for removing `liquidity` at the current price, the floor payment for the base, the fee split,
    ///      the LP's and the hook's balances, the record and the shares. `minQuoteOut` is the exact
    ///      expected quote, so the call also shows that the slippage bound is met with equality.
    function _exerciseChecked(address lp, uint256 termId, uint128 liquidity)
        internal
        returns (uint256 baseDelivered, uint256 quoteOut)
    {
        ExerciseExp memory e = _exerciseExpectation(lp, termId, liquidity);
        vm.prank(lp);
        (baseDelivered, quoteOut) = hook.exercise(termId, liquidity, e.quotePrincipal + e.fromEscrow);

        ghostShares[termId][lp] -= liquidity;
        Ghost storage g = ghost[termId];
        g.totalShares -= liquidity;
        g.escrowPaid += e.fromEscrow;
        g.baseBought += e.base;
        g.sharesExercised += liquidity;
        g.ops += 1;
        assertEq(baseDelivered, e.base, "baseDelivered");
        assertEq(quoteOut, e.quotePrincipal + e.fromEscrow, "quoteOut");
        _assertExerciseBalances(lp, e, quoteOut);
        _assertExerciseRecord(termId, e, liquidity);
        _assertShares(termId, lp);
    }

    function _exerciseExpectation(address lp, uint256 termId, uint128 liquidity)
        internal
        returns (ExerciseExp memory e)
    {
        (int24 tl, int24 tu) = _ticks(termId);
        {
            (uint256 a0, uint256 a1) = _expectedRemove(tl, tu, liquidity);
            (e.base, e.quotePrincipal) = _baseQuote(a0, a1);
        }
        e.fromEscrow = FullMath.mulDiv(e.base, _floorPriceX96(tl, tu), Q96);
        {
            (uint256 f0, uint256 f1) = _ghostCollect(termId, tl, tu);
            (e.collectedBase, e.collectedQuote) = _baseQuote(f0, f1);
        }
        {
            (uint256 o0, uint256 o1) = _ghostSettle(termId, lp);
            (e.feeBase, e.feeQuote) = _baseQuote(o0, o1);
        }
        e.lpBase = _bal(base, lp);
        e.lpQuote = _bal(quote, lp);
        e.hookBase = _bal(base, address(hook));
        e.hookQuote = _bal(quote, address(hook));
        e.exercisedBefore = hook.getTerm(termId).sharesExercised;
    }

    function _assertExerciseBalances(address lp, ExerciseExp memory e, uint256 quoteOut) internal view {
        assertEq(_bal(quote, lp) - e.lpQuote, quoteOut + e.feeQuote, "lp quote received");
        assertEq(_bal(base, lp) - e.lpBase, e.feeBase, "lp base received (fees only)");
        // The hook received the principal and the fees from the PoolManager and paid the LP; the base
        // delivered stays in the hook for the underwriter.
        assertEq(_bal(base, address(hook)), e.hookBase + e.base + e.collectedBase - e.feeBase, "hook base");
        assertEq(
            _bal(quote, address(hook)) + e.fromEscrow + e.feeQuote, e.hookQuote + e.collectedQuote, "hook quote"
        );
    }

    function _assertExerciseRecord(uint256 termId, ExerciseExp memory e, uint128 liquidity) internal view {
        Ghost storage g = ghost[termId];
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.escrowPaid, g.escrowPaid, "escrowPaid");
        assertEq(t.baseBought, g.baseBought, "baseBought");
        assertEq(t.sharesExercised, e.exercisedBefore + liquidity, "sharesExercised");
        assertEq(t.sharesExercised, g.sharesExercised, "sharesExercised model");
        assertEq(t.feesPaid0, g.uw0, "feesPaid0");
        assertEq(t.feesPaid1, g.uw1, "feesPaid1");
        assertEq(t.feesEarned0, g.earned0, "feesEarned0");
        assertEq(t.feesEarned1, g.earned1, "feesEarned1");
    }

    /// @dev `releaseEscrow` by a stranger, checked: pays exactly remaining - escrowRequired(totalShares).
    function _releaseChecked(uint256 termId) internal returns (uint256 released) {
        (int24 tl, int24 tu) = _ticks(termId);
        Ghost storage g = ghost[termId];
        uint256 remaining = g.escrowTotal - g.escrowPaid - g.released;
        uint256 required = _expectedEscrow(tl, tu, g.totalShares);
        uint256 expected = remaining > required ? remaining - required : 0;
        assertGt(expected, 0, "something to release");
        address uw = hook.getTerm(termId).underwriter;
        uint256 before = _bal(quote, uw);
        vm.prank(stranger);
        released = hook.releaseEscrow(termId);
        g.released += released;
        assertEq(released, expected, "released");
        assertEq(_bal(quote, uw) - before, expected, "underwriter received the release");
        // I2: right after a release the remaining escrow equals escrowRequired(totalShares).
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.escrowTotal - t.escrowPaid - t.escrowReleased, required, "remaining == required");
    }

    /// @dev `settleTerm` by a stranger, checked against the removal amounts at the current price.
    function _settleChecked(uint256 termId) internal {
        (int24 tl, int24 tu) = _ticks(termId);
        Ghost storage g = ghost[termId];
        uint128 shares = g.totalShares;
        uint256 a0;
        uint256 a1;
        if (shares != 0) {
            (a0, a1) = _expectedRemove(tl, tu, shares);
            _ghostCollect(termId, tl, tu);
        }
        vm.prank(stranger);
        hook.settleTerm(termId);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertTrue(t.settled, "settled");
        assertEq(t.settledShares, shares, "settledShares");
        assertEq(t.settledAmount0, a0, "settledAmount0");
        assertEq(t.settledAmount1, a1, "settledAmount1");
        assertEq(t.totalShares, shares, "totalShares unchanged by settlement");
        assertEq(t.feesPaid0, g.uw0, "feesPaid0");
        assertEq(t.feesPaid1, g.uw1, "feesPaid1");
        assertEq(t.feesEarned0, g.earned0, "feesEarned0");
        assertEq(t.feesEarned1, g.earned1, "feesEarned1");
        assertEq(_positionLiquidity(termId, tl, tu), 0, "position emptied");
        g.settled0 = a0;
        g.settled1 = a1;
        g.settledShares = shares;
        _assertPhase(termId, IFloorRangeHook.Phase.Settled);
    }

    /// @dev `withdraw` in the Settled phase, checked: pro-rata principal (section 6.7) plus pending fees.
    function _withdrawSettledChecked(address lp, uint256 termId) internal returns (uint256 got0, uint256 got1) {
        Ghost storage g = ghost[termId];
        Expected memory e;
        {
            uint128 shares = ghostShares[termId][lp];
            e.principal0 = FullMath.mulDiv(g.settled0, shares, g.settledShares);
            e.principal1 = FullMath.mulDiv(g.settled1, shares, g.settledShares);
        }
        (e.fees0, e.fees1) = _ghostSettle(termId, lp);
        e.balance0 = _bal(currency0, lp);
        e.balance1 = _bal(currency1, lp);
        vm.prank(lp);
        (uint256 a0, uint256 a1, uint256 f0, uint256 f1) = hook.withdraw(termId);
        ghostShares[termId][lp] = 0;
        g.ops += 1;
        assertEq(a0, e.principal0, "settled principal0");
        assertEq(a1, e.principal1, "settled principal1");
        assertEq(f0, e.fees0, "settled fees0");
        assertEq(f1, e.fees1, "settled fees1");
        got0 = _bal(currency0, lp) - e.balance0;
        got1 = _bal(currency1, lp) - e.balance1;
        assertEq(got0, e.principal0 + e.fees0, "lp balance0");
        assertEq(got1, e.principal1 + e.fees1, "lp balance1");
        assertEq(hook.lpAccount(termId, lp).shares, 0);
    }

    /// @dev `claim`, checked: exactly the unused escrow, the base bought and the fee share, in kind.
    function _claimChecked(address uw, uint256 termId)
        internal
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1)
    {
        Ghost storage g = ghost[termId];
        uint256 expReturned = g.escrowTotal - g.escrowPaid - g.released;
        uint256 qb = _bal(quote, uw);
        uint256 bb = _bal(base, uw);
        vm.prank(uw);
        (escrowReturned, baseReceived, fees0, fees1) = hook.claim(termId);
        g.ops += 1;
        assertEq(escrowReturned, expReturned, "escrow returned");
        assertEq(baseReceived, g.baseBought - g.baseClaimedEarly, "base received");
        assertEq(fees0, g.uw0, "uw fees0");
        assertEq(fees1, g.uw1, "uw fees1");
        (uint256 feeBase, uint256 feeQuote) = _baseQuote(g.uw0, g.uw1);
        assertEq(_bal(quote, uw) - qb, expReturned + feeQuote, "uw quote received");
        assertEq(_bal(base, uw) - bb, g.baseBought - g.baseClaimedEarly + feeBase, "uw base received");
        // I11: every unit of escrow is paid, released or returned, exactly.
        assertEq(g.escrowPaid + g.released + escrowReturned, g.escrowTotal, "escrow conservation");
    }

    // ------------------------------------------------------------------------------------------------
    // Invariant checks computed from storage with v4-core libraries (not the hook's views)
    // ------------------------------------------------------------------------------------------------

    /// @dev I3: for each currency the hook's balance covers every liability over every term and actor.
    function _assertSolvent(address[] memory actors) internal view {
        uint256 liab0;
        uint256 liab1;
        uint256 n = hook.currentTermId();
        for (uint256 id = 1; id <= n; id++) {
            (uint256 l0, uint256 l1) = _termLiabilities(id, actors);
            liab0 += l0;
            liab1 += l1;
        }
        assertGe(_bal(currency0, address(hook)), liab0, "I3: solvent in currency0");
        assertGe(_bal(currency1, address(hook)), liab1, "I3: solvent in currency1");
    }

    function _termLiabilities(uint256 termId, address[] memory actors)
        internal
        view
        returns (uint256 l0, uint256 l1)
    {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        for (uint256 i; i < actors.length; i++) {
            IFloorRangeHook.LpAccount memory a = hook.lpAccount(termId, actors[i]);
            if (a.shares == 0) continue;
            unchecked {
                l0 += FullMath.mulDiv(a.shares, t.lpFeeGrowth0X128 - a.feeGrowth0LastX128, Q128);
                l1 += FullMath.mulDiv(a.shares, t.lpFeeGrowth1X128 - a.feeGrowth1LastX128, Q128);
            }
            if (t.settled) {
                l0 += FullMath.mulDiv(t.settledAmount0, a.shares, t.settledShares);
                l1 += FullMath.mulDiv(t.settledAmount1, a.shares, t.settledShares);
            }
        }
        if (t.activatedAt != 0 && !t.underwriterClaimed) {
            l0 += t.feesPaid0;
            l1 += t.feesPaid1;
            uint256 rest = t.escrowTotal - t.escrowPaid - t.escrowReleased;
            if (_baseIsCurrency0()) {
                l0 += t.baseBought - hook.baseClaimedEarly(termId);
                l1 += rest;
            } else {
                l0 += rest;
                l1 += t.baseBought - hook.baseClaimedEarly(termId);
            }
        }
    }

    /// @dev I2: while Live or Expired the remaining escrow covers the floor payout of every share left.
    function _assertFunded(uint256 termId) internal view {
        IFloorRangeHook.Phase ph = hook.phaseOf(termId);
        if (ph != IFloorRangeHook.Phase.Live && ph != IFloorRangeHook.Phase.Expired) return;
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        uint256 remaining = t.escrowTotal - t.escrowPaid - t.escrowReleased;
        assertGe(remaining, _expectedFloorPayout(termId, t.totalShares), "I2: escrow covers every share left");
        assertGe(t.escrowTotal, t.escrowPaid + t.escrowReleased, "I2: never paid more than escrowed");
    }

    /// @dev I1: until settlement totalShares == the position's liquidity == the sum of the actors' shares.
    function _assertSharesAreLiquidity(uint256 termId, address[] memory actors) internal view {
        (int24 tl, int24 tu) = _ticks(termId);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        uint256 sum;
        for (uint256 i; i < actors.length; i++) {
            sum += hook.lpAccount(termId, actors[i]).shares;
        }
        if (t.settled) {
            assertEq(_positionLiquidity(termId, tl, tu), 0, "I1: settled position is empty");
            assertLe(sum, t.settledShares, "I1: claims within settled shares");
        } else {
            assertEq(_positionLiquidity(termId, tl, tu), t.totalShares, "I1: totalShares == liquidity");
            assertEq(sum, t.totalShares, "I1: totalShares == sum of shares");
        }
    }

    function _actors() internal view returns (address[] memory a) {
        a = new address[](7);
        (a[0], a[1], a[2], a[3], a[4], a[5], a[6]) = (lpA, lpB, lpC, uw1, uw2, stranger, curator);
    }

    /// @dev Base price of the current pool price, times 2^96 (for marks and tables, never for amounts).
    function _baseMarkX96(PoolKey memory k) internal view returns (uint256) {
        (uint160 s,) = _slot0(k);
        uint256 p = FullMath.mulDiv(s, s, Q96);
        return _baseIsCurrency0() ? p : FullMath.mulDiv(Q96, Q96, p);
    }

    /// @dev Pool sqrt price at the extreme of base prices: lowest when `low`, highest otherwise.
    function _extremeBaseSqrt(bool low) internal pure returns (uint160) {
        bool down = _baseIsCurrency0() == low; // base0: low base price = low sqrt price
        return down ? TickMath.MIN_SQRT_PRICE + 1 : TickMath.MAX_SQRT_PRICE - 1;
    }
}

/// @notice An LP implemented as a contract: it sets the pool price and deposits in one transaction,
///         which is the recovery the specification gives for the empty-pool price grief (non-goal 15).
contract AtomicLp {
    FloorRangeHook internal immutable hook;
    PoolSwapTest internal immutable router;

    /// @notice Binds the helper to a hook and a swap router.
    constructor(FloorRangeHook hook_, PoolSwapTest router_) {
        hook = hook_;
        router = router_;
    }

    /// @notice Approves `spender` for `token`.
    function approve(Currency token, address spender) external {
        (bool ok,) = Currency.unwrap(token).call(abi.encodeWithSignature("approve(address,uint256)", spender, type(uint256).max));
        require(ok, "approve");
    }

    /// @notice Moves the pool price to `target` with a 1-wei swap, then deposits `liquidity`.
    function moveAndDeposit(PoolKey memory k, bool zeroForOne, uint160 target, uint256 termId, uint128 liquidity)
        external
        returns (uint256 a0, uint256 a1)
    {
        router.swap(
            k,
            SwapParams({zeroForOne: zeroForOne, amountSpecified: -1, sqrtPriceLimitX96: target}),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ""
        );
        (a0, a1) = hook.deposit(termId, liquidity, type(uint256).max, type(uint256).max);
    }
}
