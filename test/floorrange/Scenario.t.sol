// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";

/// @notice Section 10.4: one LP with the floor (pool A, hooked) against the same range without the floor
///         (pool B, no hook), and the underwriter, in four endings. Exact assertions first, then the table.
///         Run with: FOUNDRY_PROFILE=floorrange forge test --match-test test_scenarioTable -vv
abstract contract ScenarioTest is FloorRangeFixture {
    uint128 internal constant L = 1_000e18;
    uint24 internal constant SHARE = 265_000;
    uint160 internal constant SQRT_075_BASE0 = 68613601432514898801242805944; // sqrt(0.75) * 2^96
    uint160 internal constant SQRT_075_BASE1 = 91484801910019865068323741258; // sqrt(4/3) * 2^96

    enum Ending {
        A,
        B,
        C1,
        C2
    }

    struct Row {
        // LP with the floor
        uint256 lpQuote;
        uint256 lpBase;
        uint256 lpValue;
        int256 lpBps;
        // LP, same range, no floor
        uint256 nfQuote;
        uint256 nfBase;
        uint256 nfValue;
        int256 nfBps;
        // underwriter
        uint256 uwEscrowBack;
        uint256 uwBase;
        uint256 uwFeeQuote;
        uint256 uwFeeBase;
        int256 uwResult;
        int256 uwBps;
        // fees and the floor
        uint256 earned0;
        uint256 earned1;
        uint256 paid0;
        uint256 paid1;
        uint256 paidValue;
        bool reached;
        uint256 baseBought;
        uint256 escrowPaid;
    }

    struct Start {
        uint256 termId;
        uint256 depositValue; // LP deposit valued at the start price 1
        uint256 depQuote;
        uint256 depBase;
        uint256 lpQuote; // LP balances after its deposit
        uint256 lpBase;
        uint256 uwQuote; // underwriter balances after its fill
        uint256 uwBase;
        uint256 escrow;
    }

    Start internal st;
    Row[4] internal rows;

    /// @notice Section 10.4: exact assertions for the four endings, then the comparison table.
    function test_scenarioTable() public {
        _setUpScenario();
        uint256 snap = vm.snapshotState();
        Row[4] memory saved; // memory survives the state reverts between endings
        for (uint256 i; i < 4; i++) {
            vm.revertToState(snap);
            _runEnding(Ending(i));
            saved[i] = rows[i];
        }
        vm.revertToState(snap);
        for (uint256 i; i < 4; i++) {
            rows[i] = saved[i];
        }
        _print();
    }

    // ------------------------------------------------------------------------------------------------
    // Setup and endings
    // ------------------------------------------------------------------------------------------------

    function _setUpScenario() internal {
        uint256 termId = _open();
        st.termId = termId;
        (uint256 d0, uint256 d1) = _deposit(lpA, termId, L);
        BalanceDelta addB = modifyLiquidityRouter.modifyLiquidity(
            twinKey, ModifyLiquidityParams({tickLower: TL, tickUpper: TU, liquidityDelta: int256(uint256(L)), salt: 0}), ""
        );
        assertEq(uint256(int256(-addB.amount0())), d0, "same deposit in pool B (0)");
        assertEq(uint256(int256(-addB.amount1())), d1, "same deposit in pool B (1)");
        (st.depBase, st.depQuote) = _baseQuote(d0, d1);
        st.depositValue = d0 + d1; // at price 1
        st.lpQuote = _bal(quote, lpA);
        st.lpBase = _bal(base, lpA);

        vm.warp(depositEnd + 1980);
        uint24 share;
        (st.escrow, share) = _underwrite(uw1, termId);
        assertEq(share, SHARE, "100,000 + mulDiv(300,000, 1,980, 3,600)");
        st.uwQuote = _bal(quote, uw1);
        st.uwBase = _bal(base, uw1);

        // Trading, all of it while the term is Live: ten round trips between +300 and -300, then back to 1.
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        for (uint256 i; i < 10; i++) {
            _moveBoth(_sqrt(_poolTick(300)));
            _moveBoth(_sqrt(_poolTick(-300)));
        }
        _moveBoth(SQRT_PRICE_1_1);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        (uint256 f0, uint256 f1) = _positionFees(termId, TL, TU);
        assertGt(f0, 0, "trading produced fees in currency0");
        assertGt(f1, 0, "trading produced fees in currency1");
        assertFalse(hook.floorReached(termId));
    }

    /// @dev What one ending produced, kept in storage to stay within the stack without via-IR.
    struct Out {
        uint256 quoteOut;
        uint256 baseDelivered;
        uint256 lpPrincipal0;
        uint256 lpPrincipal1;
        uint256 lpFee0;
        uint256 lpFee1;
        uint256 bFee0;
        uint256 bFee1;
        uint256 bPrin0;
        uint256 bPrin1;
        uint256 markX96;
    }

    Out internal out;

    function _runEnding(Ending e) internal {
        delete out;
        uint256 termId = st.termId;
        if (e != Ending.A) _moveBoth(_baseIsCurrency0() ? SQRT_075_BASE0 : SQRT_075_BASE1);
        if (e == Ending.B || e == Ending.C1) {
            _assertPhase(termId, IFloorRangeHook.Phase.Live);
            vm.prank(lpA);
            (out.baseDelivered, out.quoteOut) = hook.exercise(termId, L, 0);
        }
        if (e == Ending.C1 || e == Ending.C2) _moveBoth(SQRT_PRICE_1_1);
        out.markX96 = _baseMarkX96(key);

        vm.warp(expiry + 1);
        hook.settleTerm(termId);
        if (e == Ending.A || e == Ending.C2) {
            vm.prank(lpA);
            (out.lpPrincipal0, out.lpPrincipal1, out.lpFee0, out.lpFee1) = hook.withdraw(termId);
        }
        vm.prank(uw1);
        hook.claim(termId);
        (out.bFee0, out.bFee1, out.bPrin0, out.bPrin1) = _closePoolB();

        IFloorRangeHook.TermRecord memory r = hook.termRecord(termId);
        // Exactly one fee collection after activation (at the exercise or at settlement).
        assertGt(r.feesEarned0, 0);
        assertGt(r.feesEarned1, 0);
        assertEq(r.feesPaid0, FullMath.mulDiv(r.feesEarned0, SHARE, PIPS), "feesPaid0 == 26.5% exactly");
        assertEq(r.feesPaid1, FullMath.mulDiv(r.feesEarned1, SHARE, PIPS), "feesPaid1 == 26.5% exactly");
        if (e == Ending.A || e == Ending.C2) _assertNotExercised(e, r);
        else _assertExercised(e, r);
        _fillRow(e, r, out.markX96, out.bFee0 + out.bPrin0, out.bFee1 + out.bPrin1);
    }

    /// @dev Endings A and C2: the LP with the floor ends exactly like pool B's position, minus the fee share.
    function _assertNotExercised(Ending e, IFloorRangeHook.TermRecord memory r) internal view {
        assertEq(out.lpPrincipal0, out.bPrin0, "LP principal == pool B principal (0)");
        assertEq(out.lpPrincipal1, out.bPrin1, "LP principal == pool B principal (1)");
        assertEq(r.feesEarned0, out.bFee0, "feesEarned == pool B fees (0)");
        assertEq(r.feesEarned1, out.bFee1, "feesEarned == pool B fees (1)");
        assertApproxEqAbs(out.lpFee0, r.feesEarned0 - r.feesPaid0, 1);
        assertApproxEqAbs(out.lpFee1, r.feesEarned1 - r.feesPaid1, 1);
        assertEq(r.escrowPaid, 0);
        assertEq(r.baseBought, 0);
        assertEq(_bal(quote, uw1) - st.uwQuote, st.escrow + _quoteOf(r.feesPaid0, r.feesPaid1), "uw: escrow + fees");
        assertEq(_bal(base, uw1) - st.uwBase, _baseOf(r.feesPaid0, r.feesPaid1), "uw: no base, fees only");
        assertEq(r.floorReached, e == Ending.C2, "floorReached false in A, true in C2");
    }

    /// @dev Endings B and C1: the LP sold every base token at the floor price, from the escrow.
    function _assertExercised(Ending e, IFloorRangeHook.TermRecord memory r) internal view {
        uint256 maxB = _maxBase(TL, TU, L, false);
        assertEq(out.baseDelivered, maxB, "delivered maxBase(L, down)");
        assertEq(out.quoteOut, FullMath.mulDiv(maxB, _floorPriceX96(TL, TU), Q96), "paid floorPayout(L)");
        assertEq(r.escrowPaid, out.quoteOut, "no principal in quote: all of it came from the escrow");
        assertEq(r.baseBought, maxB);
        assertEq(_bal(base, uw1) - st.uwBase, r.baseBought + _baseOf(r.feesPaid0, r.feesPaid1), "uw: base bought");
        assertEq(
            _bal(quote, uw1) - st.uwQuote, st.escrow - r.escrowPaid + _quoteOf(r.feesPaid0, r.feesPaid1), "uw: escrow - paid"
        );
        assertTrue(r.floorReached);
        if (e == Ending.B) {
            (uint256 bb, uint256 bq) = _baseQuote(out.bPrin0, out.bPrin1);
            assertEq(bb, maxB, "pool B removed as maxBase base");
            assertEq(bq, 0, "and no quote");
        }
    }

    /// @dev Pool B: collect fees with a zero-liquidity change, then remove the liquidity.
    function _closePoolB() internal returns (uint256 fee0, uint256 fee1, uint256 prin0, uint256 prin1) {
        BalanceDelta f = modifyLiquidityRouter.modifyLiquidity(
            twinKey, ModifyLiquidityParams({tickLower: TL, tickUpper: TU, liquidityDelta: 0, salt: 0}), ""
        );
        BalanceDelta p = modifyLiquidityRouter.modifyLiquidity(
            twinKey, ModifyLiquidityParams({tickLower: TL, tickUpper: TU, liquidityDelta: -int256(uint256(L)), salt: 0}), ""
        );
        fee0 = uint256(int256(f.amount0()));
        fee1 = uint256(int256(f.amount1()));
        prin0 = uint256(int256(p.amount0()));
        prin1 = uint256(int256(p.amount1()));
    }

    function _fillRow(Ending e, IFloorRangeHook.TermRecord memory r, uint256 markX96, uint256 nf0, uint256 nf1) internal {
        Row storage row = rows[uint256(e)];
        row.lpQuote = _bal(quote, lpA) - st.lpQuote;
        row.lpBase = _bal(base, lpA) - st.lpBase;
        row.lpValue = row.lpQuote + FullMath.mulDiv(row.lpBase, markX96, Q96);
        row.lpBps = _bps(int256(row.lpValue) - int256(st.depositValue), st.depositValue);
        (row.nfBase, row.nfQuote) = _baseQuote(nf0, nf1);
        row.nfValue = row.nfQuote + FullMath.mulDiv(row.nfBase, markX96, Q96);
        row.nfBps = _bps(int256(row.nfValue) - int256(st.depositValue), st.depositValue);
        row.uwEscrowBack = r.escrowTotal - r.escrowPaid; // released (none in the scenario) plus claimed
        row.uwBase = r.baseBought;
        (row.uwFeeBase, row.uwFeeQuote) = _baseQuote(r.feesPaid0, r.feesPaid1);
        uint256 received = row.uwEscrowBack + row.uwFeeQuote + FullMath.mulDiv(row.uwBase + row.uwFeeBase, markX96, Q96);
        row.uwResult = int256(received) - int256(r.escrowTotal);
        row.uwBps = _bps(row.uwResult, r.escrowTotal);
        row.earned0 = r.feesEarned0;
        row.earned1 = r.feesEarned1;
        row.paid0 = r.feesPaid0;
        row.paid1 = r.feesPaid1;
        row.paidValue = row.uwFeeQuote + FullMath.mulDiv(row.uwFeeBase, markX96, Q96);
        row.reached = r.floorReached;
        row.baseBought = r.baseBought;
        row.escrowPaid = r.escrowPaid;
    }

    function _moveBoth(uint160 target) internal {
        _moveTo(key, target);
        _moveTo(twinKey, target);
        (uint160 a,) = _slot0(key);
        (uint160 b,) = _slot0(twinKey);
        assertEq(a, b, "both pools follow the same price path");
    }

    function _quoteOf(uint256 v0, uint256 v1) internal pure returns (uint256 q) {
        (, q) = _baseQuote(v0, v1);
    }

    function _baseOf(uint256 v0, uint256 v1) internal pure returns (uint256 b) {
        (b,) = _baseQuote(v0, v1);
    }

    // ------------------------------------------------------------------------------------------------
    // Printing
    // ------------------------------------------------------------------------------------------------

    function _print() internal {
        string[4] memory names = ["A  (stays at 1)", "B  (falls to 0.75)", "C1 (0.75 then 1, exercised)", "C2 (0.75 then 1, not exercised)"];
        emit log_string("");
        emit log_string(
            string.concat(
                "FloorRange scenario, base is ",
                _baseIsCurrency0() ? "currency0" : "currency1",
                ". Liquidity 1,000e18 in [-840, 840], fill at 26.5%. Value = quote + base x final price."
            )
        );
        emit log_string(string.concat("Value deposited by the LP (at price 1): ", _fmt(st.depositValue), "; escrow placed: ", _fmt(st.escrow)));
        emit log_string("");
        emit log_string("| Ending | LP+floor quote | LP+floor base | LP+floor value | vs deposit (bps) | No-floor quote | No-floor base | No-floor value | vs deposit (bps) |");
        emit log_string("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |");
        for (uint256 i; i < 4; i++) {
            Row storage r = rows[i];
            emit log_string(
                string.concat(
                    "| ", names[i], " | ", _fmt(r.lpQuote), " | ", _fmt(r.lpBase), " | ", _fmt(r.lpValue), " | ",
                    _sbps(r.lpBps), " | ", _fmt(r.nfQuote), " | ", _fmt(r.nfBase), " | ", _fmt(r.nfValue), " | ",
                    _sbps(r.nfBps), " |"
                )
            );
        }
        emit log_string("");
        emit log_string("| Ending | UW escrow back | UW base bought | UW fees quote | UW fees base | UW result at mark | UW result / escrow (bps) |");
        emit log_string("| --- | ---: | ---: | ---: | ---: | ---: | ---: |");
        for (uint256 i; i < 4; i++) {
            Row storage r = rows[i];
            emit log_string(
                string.concat(
                    "| ", names[i], " | ", _fmt(r.uwEscrowBack), " | ", _fmt(r.uwBase), " | ", _fmt(r.uwFeeQuote), " | ",
                    _fmt(r.uwFeeBase), " | ", _sfmt(r.uwResult), " | ", _sbps(r.uwBps), " |"
                )
            );
        }
        emit log_string("");
        emit log_string("| Ending | feesEarned0 | feesEarned1 | feesPaid0 | feesPaid1 | Fees paid, value at mark | floorReached | baseBought | escrowPaid |");
        emit log_string("| --- | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: |");
        for (uint256 i; i < 4; i++) {
            Row storage r = rows[i];
            emit log_string(
                string.concat(
                    "| ", names[i], " | ", _fmt(r.earned0), " | ", _fmt(r.earned1), " | ", _fmt(r.paid0), " | ",
                    _fmt(r.paid1), " | ", _fmt(r.paidValue), " | ", r.reached ? "yes" : "no", " | ", _fmt(r.baseBought),
                    " | ", _fmt(r.escrowPaid), " |"
                )
            );
        }
    }

    function _bps(int256 num, uint256 den) internal pure returns (int256) {
        return num * 10_000 / int256(den);
    }

    /// @dev A wad amount with four decimals, rounded down.
    function _fmt(uint256 x) internal pure returns (string memory) {
        uint256 whole = x / 1e18;
        uint256 frac = (x % 1e18) / 1e14;
        string memory f = vm.toString(frac);
        if (frac < 10) f = string.concat("000", f);
        else if (frac < 100) f = string.concat("00", f);
        else if (frac < 1000) f = string.concat("0", f);
        return string.concat(vm.toString(whole), ".", f);
    }

    function _sfmt(int256 x) internal pure returns (string memory) {
        return x < 0 ? string.concat("-", _fmt(uint256(-x))) : string.concat("+", _fmt(uint256(x)));
    }

    function _sbps(int256 x) internal pure returns (string memory) {
        return x < 0 ? string.concat("-", vm.toString(uint256(-x))) : string.concat("+", vm.toString(uint256(x)));
    }
}

contract ScenarioTest_Base0 is ScenarioTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract ScenarioTest_Base1 is ScenarioTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
