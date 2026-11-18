// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice E10 (I20, push neutrality): background option B, so the series is the only liquidity inside its
///         range. A holder who first pushes the price inside the range by buying base and then exercises ends
///         with the same base (within 2 wei) and at most `2u + 4` quote wei more than a holder who exercises
///         at once with the purchase leg. Fuzzed on the size of the push from 1 wei.
abstract contract RangeCallPushTest is RangeCallSoldFixture {
    using StateLibrary for IPoolManager;

    /// @dev Background option B: `[-6000, 200]` and `[690, 6000]` in document ticks, each with 20 times the
    ///      series' liquidity; nothing overlaps the series range.
    function _background() internal override {
        (int24 l1, int24 h1) = _range(-6000, 200);
        (int24 l2, int24 h2) = _range(690, 6000);
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(l1, h1, int256(uint256(20 * liq)), 0), "");
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(l2, h2, int256(uint256(20 * liq)), 0), "");
    }

    function setUp() public virtual override {
        super.setUp();
        _toInside(300);
        assertEq(manager.getLiquidity(poolId), liq, "the series is the only liquidity in its range");
        MockERC20 q = MockERC20(Currency.unwrap(quoteC));
        vm.prank(holder);
        q.approve(address(swapRouter), type(uint256).max);
    }

    /// @dev The holder buys base from the pool with `push` quote (exact input), stopping at document tick 680
    ///      at most, then exercises. Returns the holder's quote change (signed) and base change.
    function _run(uint256 push, uint128 baseToBuy) internal returns (int256 dq, uint256 db) {
        int256 q0 = int256(_erc20(quoteC, holder));
        uint256 bal0 = _erc20(base, holder);
        if (push != 0) {
            bool zeroForOne = !b0;
            vm.prank(holder);
            swapRouter.swap(
                key,
                SwapParams(zeroForOne, -int256(push), TickMath.getSqrtPriceAtTick(_poolTick(680))),
                PoolSwapTest.TestSettings(false, false),
                ""
            );
            assertEq(_phaseOf(id), 4, "still live after the push");
        }
        if (baseToBuy != 0 || _expectExercise(id, 0).claim != 0) {
            vm.prank(holder);
            hook.exercise(id, baseToBuy, 0, type(uint256).max, "");
        }
        dq = int256(_erc20(quoteC, holder)) - q0;
        db = _erc20(base, holder) - bal0;
    }

    /// I20, full purchase: push then exercise against exercise now.
    function testFuzz_I20_pushNeutrality_fullPurchase(uint256 push) public {
        push = bound(push, 1, 2000e18);
        uint256 u = _u(lo, hi);
        uint256 snap = vm.snapshotState();
        (int256 qNow, uint256 bNow) = _run(0, type(uint128).max);
        assertGt(bNow, 0, "a purchase now");
        vm.revertToState(snap);
        (int256 qPush, uint256 bPush) = _run(push, type(uint128).max);
        assertApproxEqAbs(bPush, bNow, 2, "same base within 2 wei");
        assertLe(qPush, qNow + int256(2 * u + 4), "push gains at most 2u + 4 quote");
    }

    /// I20, cash-only after a push against buying the same amount at K1 now.
    function testFuzz_I20_pushNeutrality_cashOnlyVsBuyingTheSameAmount(uint256 push) public {
        push = bound(push, 1, 2000e18);
        uint256 u = _u(lo, hi);
        uint256 snap = vm.snapshotState();
        (int256 qPush, uint256 n) = _run(push, 0);
        vm.revertToState(snap);
        (int256 qNow, uint256 bNow) = _run(0, uint128(n));
        assertEq(bNow, n, "same base");
        assertLe(qPush, qNow + int256(2 * u + 4), "push gains at most 2u + 4 quote");
    }

    /// @dev The holder sells up to `push` base into the pool (exact input), stopping at the strike at most, then
    ///      exercises. Returns the holder's signed quote and base changes and the base it sold.
    function _runDown(uint256 push, uint128 baseToBuy) internal returns (int256 dq, int256 db, uint256 sold) {
        int256 q0 = int256(_erc20(quoteC, holder));
        int256 bal0 = int256(_erc20(base, holder));
        if (push != 0) {
            vm.prank(holder);
            BalanceDelta d = swapRouter.swap(
                key,
                SwapParams(b0, -int256(push), TickMath.getSqrtPriceAtTick(_poolTick(STRIKE))),
                PoolSwapTest.TestSettings(false, false),
                ""
            );
            sold = uint256(-int256(b0 ? d.amount0() : d.amount1()));
            assertGt(sold, 0, "base sold");
            assertEq(_phaseOf(id), 4, "still live after the push");
        }
        if (baseToBuy != 0 || _expectExercise(id, 0).claim != 0) {
            vm.prank(holder);
            hook.exercise(id, baseToBuy, 0, type(uint256).max, "");
        }
        dq = int256(_erc20(quoteC, holder)) - q0;
        db = int256(_erc20(base, holder)) - bal0;
    }

    function _fundHolderBase() internal {
        _fund(base, holder, 1e30, address(swapRouter));
    }

    /// I20, pushing down, full purchase: a holder who sells base into the range and then buys the whole
    /// range at K1 ends with no more base (within 2 wei) and at most `2u + 4` quote more than a holder who
    /// exercises at once; the base it sold comes back only net of the swap fee.
    function testFuzz_I20_pushDown_fullPurchase(uint256 push) public {
        push = bound(push, 1, 2000e18);
        _fundHolderBase();
        uint256 u = _u(lo, hi);
        uint256 snap = vm.snapshotState();
        (int256 qNow, int256 bNow,) = _runDown(0, type(uint128).max);
        assertGt(bNow, 0, "a purchase now");
        vm.revertToState(snap);
        (int256 qPush, int256 bPush,) = _runDown(push, type(uint128).max);
        assertLe(bPush, bNow + 2, "no more base (within 2 wei)");
        assertLe(qPush, qNow + int256(2 * u + 4), "push gains at most 2u + 4 quote");
    }

    /// I20, pushing down, cash-only: a holder who sells `n` base into the range and then exercises cash-only
    /// receives at most `strikeQuote(n) + 2u + 4` quote more than a holder who exercises cash-only now and
    /// keeps the `n` base: the range pays at most K1 for every token the holder sold into it.
    function testFuzz_I20_pushDown_cashOnly_atMostK1PerTokenSold(uint256 push) public {
        push = bound(push, 1, 2000e18);
        _fundHolderBase();
        uint256 u = _u(lo, hi);
        uint256 snap = vm.snapshotState();
        (int256 qNow, int256 bNow,) = _runDown(0, 0);
        assertEq(bNow, 0, "cash only now");
        assertGt(qNow, 0, "a claim now");
        vm.revertToState(snap);
        (int256 qPush, int256 bPush, uint256 sold) = _runDown(push, 0);
        assertEq(bPush, -int256(sold), "sold base, bought none");
        assertLe(qPush, qNow + int256(_strikeQuote(lo, hi, sold) + 2 * u + 4), "at most K1 per token sold");
    }

    /// A large push down, so the bounds above are not vacuous: the price moved down, the full purchase after
    /// the push leaves the holder with strictly less base (the swap fee stays with the LPs).
    function test_I20_largePushDown_isStrictlyWorse() public {
        _fundHolderBase();
        uint256 snap = vm.snapshotState();
        (, int256 bNow,) = _runDown(0, type(uint128).max);
        vm.revertToState(snap);
        int24 t0 = _tick();
        (,, uint256 sold) = _runDown(200e18, type(uint128).max);
        assertTrue(b0 ? _tick() < t0 : _tick() > t0, "the push moved the price down");
        assertEq(sold, 200e18, "the whole push was sold");
        vm.revertToState(snap);
        (, int256 bPush,) = _runDown(200e18, type(uint128).max);
        assertLt(bPush, bNow, "strictly less base");
    }

    /// A large push in both forms, so the fuzz bounds above are not vacuous: the push really moved the
    /// price and bought base, and it is strictly worse because of the swap fee.
    function test_I20_largePush_isStrictlyWorse() public {
        uint256 snap = vm.snapshotState();
        (int256 qNow,) = _run(0, type(uint128).max);
        vm.revertToState(snap);
        int24 t0 = _tick();
        (int256 qPush,) = _run(200e18, type(uint128).max);
        assertTrue(b0 ? _tick() > t0 : _tick() < t0, "the push moved the price up");
        assertLt(qPush, qNow, "strictly worse");
    }
}

contract RangeCallPushBase0Test is RangeCallPushTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallPushBase1Test is RangeCallPushTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
