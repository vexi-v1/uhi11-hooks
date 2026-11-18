// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";

/// @notice Z1, the scenario table of SPEC §10.4 (I9, I18). Each path runs on a fresh state (background option
///         A, a single LP, a shadow position with the same ticks and liquidity owned by another address) and
///         prints one table row. Amounts are quote tokens with six decimals; base is valued with `valueQuote`
///         at the final pool price of the path.
abstract contract RangeCallScenarioTest is RangeCallFixture {
    bytes32 internal constant SHADOW = bytes32(uint256(0x5ad0));
    address internal holder = makeAddr("holder");

    /// @dev One row of the table, plus what the assertions need.
    struct Row {
        uint256 n;
        string path;
        uint256 id;
        int24 lo;
        int24 hi;
        uint128 liq;
        uint256 premium;
        uint256 expectedPremium;
        // shadow at closure and at expiry
        uint256 sbClose;
        uint256 sqClose;
        uint256 sbExp;
        uint256 sqExp;
        // holder balances at the start (before the bid)
        uint256 hq0;
        uint256 hb0;
        // results
        int256 lpWithRight;
        int256 plainClose;
        int256 plainExpiry;
        int256 lpMinusPlain;
        int256 receipt;
        int256 holderNet;
        int256 fees;
        IRangeCall.Status status;
    }

    function setUp() public virtual override {
        super.setUp();
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
        _prepareBidder(holder);
    }

    // ------------------------------------------------------------------------------------------------
    // Steps
    // ------------------------------------------------------------------------------------------------

    /// @dev Opens the series, deposits 1,000 base tokens from `lpA`, adds the shadow and sells the right to the
    ///      holder at half time.
    function _begin(Row memory r, int24 strikeDoc, int24 capDoc) internal {
        (r.lo, r.hi) = _range(strikeDoc, capDoc);
        r.liq = _liquidityFor(r.lo, r.hi, 1000e18);
        (uint40 s, uint40 e,) = _schedule();
        r.id = _open(strikeDoc, capDoc);
        _deposit(lpA, r.id, r.liq);
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(r.lo, r.hi, int256(uint256(r.liq)), SHADOW), "");
        vm.warp(s + 30 minutes);
        r.expectedPremium = _priceAt(_terms(r.lo, r.hi, r.liq, RESERVE_BPS), s, e, block.timestamp);
        r.hq0 = _erc20(quoteC, holder);
        r.hb0 = _erc20(base, holder);
        vm.prank(holder);
        r.premium = hook.bid(r.id, type(uint256).max, holder);
    }

    /// @dev What the shadow would return if removed now (the state is restored afterwards).
    function _peekShadow(Row memory r) internal returns (uint256 sb, uint256 sq) {
        uint256 snap = vm.snapshotState();
        BalanceDelta d = modifyLiquidityRouter.modifyLiquidity(
            key, ModifyLiquidityParams(r.lo, r.hi, -int256(uint256(r.liq)), SHADOW), ""
        );
        (uint256 a0, uint256 a1) = (uint256(uint128(d.amount0())), uint256(uint128(d.amount1())));
        (sb, sq) = b0 ? (a0, a1) : (a1, a0);
        vm.revertToState(snap);
    }

    function _closeAtExpiry(Row memory r) internal {
        vm.warp(hook.receipt(r.id).expiry);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        hook.close(r.id);
    }

    function _claim(Row memory r) internal {
        vm.prank(holder);
        hook.claim(r.id);
    }

    /// @dev Ends a path: expiry, the shadow "to expiry", the LP's redemption, every column, the assertions of
    ///      §10.4, and the printed row.
    function _finish(Row memory r) internal {
        uint40 exp = hook.receipt(r.id).expiry;
        if (block.timestamp < exp) vm.warp(exp);
        (r.sbExp, r.sqExp) = _peekShadow(r);
        uint160 fin = _sqrtPrice();
        IRangeCall.Receipt memory rc = hook.receipt(r.id);
        r.status = rc.status;

        vm.prank(lpA);
        (uint256 ob, uint256 oq) = hook.redeem(r.id);
        r.lpWithRight = int256(oq + _valueQuote(fin, ob));
        r.plainClose = int256(r.sqClose + _valueQuote(fin, r.sbClose));
        r.plainExpiry = int256(r.sqExp + _valueQuote(fin, r.sbExp));
        r.lpMinusPlain = r.lpWithRight - r.plainClose;
        r.receipt = hook.lpVsPlain(r.id);
        r.fees = int256(rc.feeQuote + _valueQuote(fin, rc.feeBase));
        int256 dq = int256(_erc20(quoteC, holder)) - int256(r.hq0);
        uint256 db = _erc20(base, holder) - r.hb0;
        r.holderNet = dq + int256(_valueQuote(rc.closeSqrtPriceX96, db));

        // §10.4 assertions.
        assertEq(r.premium, r.expectedPremium, "premium = price(t) of section 6.6");
        assertEq(rc.lpBase, r.sbClose - rc.baseBought, "I18 base vs shadow");
        assertEq(rc.lpQuote + rc.claimFunded, r.sqClose + rc.strikePaid, "I18 quote vs shadow");
        assertEq(r.holderNet, -r.receipt, "holder net == -lpVsPlain");
        assertEq(db, rc.baseBought, "holder base == baseBought");
        if (rc.baseBought == 0) assertEq(r.lpMinusPlain, r.receipt, "LP minus plain == receipt");
        else assertApproxEqAbs(r.lpMinusPlain, r.receipt, 2, "LP minus plain == receipt within 2 wei");
        _print(r);
    }

    // ------------------------------------------------------------------------------------------------
    // The eight paths
    // ------------------------------------------------------------------------------------------------

    function _row1() internal returns (Row memory r) {
        r.n = 1;
        r.path = "never reaches K1: +150, -500, expiry";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(150);
        _swapToDocTick(-500);
        _closeAtExpiry(r);
        _finish(r);
    }

    function _row2() internal returns (Row memory r) {
        r.n = 2;
        r.path = "ends inside: +400; full purchase 30 min before expiry";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(400);
        vm.warp(hook.receipt(r.id).expiry - 30 minutes);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        vm.prank(holder);
        hook.exercise(r.id, type(uint128).max, 0, type(uint256).max, "");
        _finish(r);
    }

    function _row3() internal returns (Row memory r) {
        r.n = 3;
        r.path = "ends inside: +400; lapses in the money";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(400);
        _closeAtExpiry(r);
        _finish(r);
    }

    function _row4() internal returns (Row memory r) {
        r.n = 4;
        r.path = "reaches K2: +700; knocked out, claims";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(700);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        _claim(r);
        _finish(r);
    }

    function _row5() internal returns (Row memory r) {
        r.n = 5;
        r.path = "enters and falls back: +550, -100, expiry";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(550);
        _swapToDocTick(-100);
        _closeAtExpiry(r);
        _finish(r);
    }

    function _row6() internal returns (Row memory r) {
        r.n = 6;
        r.path = "as row 5; cash-only at +550 (minClaim = claimNow)";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(550);
        (, uint256 claimNow,,,) = hook.quote(r.id);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        vm.prank(holder);
        hook.exercise(r.id, 0, claimNow, 0, "");
        _swapToDocTick(-100);
        _finish(r);
    }

    function _row7() internal returns (Row memory r) {
        r.n = 7;
        r.path = "reaches K2 then crashes: +700, -2000; claims after expiry";
        _begin(r, STRIKE, CAP);
        _swapToDocTick(700);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        _swapToDocTick(-2000);
        vm.warp(hook.receipt(r.id).expiry + 1 days);
        _claim(r);
        _finish(r);
    }

    function _row8() internal returns (Row memory r) {
        r.n = 8;
        r.path = "wide series (cap +1150): +1160; knocked out, claims";
        _begin(r, STRIKE, 1150);
        _swapToDocTick(1160);
        (r.sbClose, r.sqClose) = _peekShadow(r);
        _claim(r);
        _finish(r);
    }

    /// Z1: prints the table and checks every row (status, premium, I18, holder net, LP minus plain, signs).
    function test_I18_I9_scenarioTable() public {
        console2.log(b0 ? "Scenario table, base = currency0" : "Scenario table, base = currency1");
        console2.log(
            "| row | path | status | premium | LP with right | plain, same close | plain, to expiry | LP minus plain | receipt | holder net | fees |"
        );
        console2.log("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |");
        IRangeCall.Status[8] memory expected = [
            IRangeCall.Status.Expired,
            IRangeCall.Status.Exercised,
            IRangeCall.Status.Expired,
            IRangeCall.Status.KnockedOut,
            IRangeCall.Status.Expired,
            IRangeCall.Status.Exercised,
            IRangeCall.Status.KnockedOut,
            IRangeCall.Status.KnockedOut
        ];
        for (uint256 i = 1; i <= 8; ++i) {
            uint256 snap = vm.snapshotState();
            Row memory r = _run(i);
            assertEq(uint8(r.status), uint8(expected[i - 1]), "final status");
            if (i == 1 || i == 3 || i == 5) {
                assertEq(r.lpMinusPlain, int256(r.premium), "LP minus plain == +premium");
            } else {
                assertLt(r.lpMinusPlain, 0, "LP minus plain negative");
            }
            vm.revertToState(snap);
        }
    }

    function _run(uint256 i) internal returns (Row memory) {
        if (i == 1) return _row1();
        if (i == 2) return _row2();
        if (i == 3) return _row3();
        if (i == 4) return _row4();
        if (i == 5) return _row5();
        if (i == 6) return _row6();
        if (i == 7) return _row7();
        return _row8();
    }

    // ------------------------------------------------------------------------------------------------
    // Printing
    // ------------------------------------------------------------------------------------------------

    function _statusName(IRangeCall.Status s) internal pure returns (string memory) {
        if (s == IRangeCall.Status.Exercised) return "Exercised";
        if (s == IRangeCall.Status.KnockedOut) return "KnockedOut";
        if (s == IRangeCall.Status.Expired) return "Expired";
        return "other";
    }

    /// @dev An 18-decimal amount as a token amount with six decimals, truncated toward zero.
    function _fmt(int256 v) internal pure returns (string memory) {
        uint256 a = v < 0 ? uint256(-v) : uint256(v);
        uint256 whole = a / 1e18;
        uint256 frac = (a % 1e18) / 1e12;
        string memory f = vm.toString(frac);
        while (bytes(f).length < 6) f = string.concat("0", f);
        return string.concat(v < 0 ? "-" : "", vm.toString(whole), ".", f);
    }

    function _print(Row memory r) internal pure {
        string memory a = string.concat(
            "| ", vm.toString(r.n), " | ", r.path, " | ", _statusName(r.status), " | ", _fmt(int256(r.premium)), " | "
        );
        string memory b = string.concat(
            _fmt(r.lpWithRight), " | ", _fmt(r.plainClose), " | ", _fmt(r.plainExpiry), " | ", _fmt(r.lpMinusPlain), " | "
        );
        string memory c = string.concat(_fmt(r.receipt), " | ", _fmt(r.holderNet), " | ", _fmt(r.fees), " |");
        console2.log(string.concat(a, b, c));
    }
}

contract RangeCallScenarioBase0Test is RangeCallScenarioTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallScenarioBase1Test is RangeCallScenarioTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
