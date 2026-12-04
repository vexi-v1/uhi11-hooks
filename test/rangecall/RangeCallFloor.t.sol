// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {RangeCallMockBuyer, RangeCallMockVenue} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallRecord} from "../../src/rangecall/RangeCallRecord.sol";

import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";
import {ERC20} from "solmate/src/tokens/ERC20.sol";

/// @notice The floor (`floorBps`): a share of the inventory each LP pays on top of its range, held by the hook
///         as ERC-6909 claims where swaps cannot reach it. Before the knock-out the holder buys range and floor
///         at K1; after a knock-out inside a third party's swap the right still buys the floor at K1 (plus the
///         cash claim) until expiry; `claim`, a lapse, `Unsold` and `redeem` after expiry hand the floor to the
///         LPs. Every expected amount is derived from the formulas of the plan with v4-core math, never read
///         back from the hook. Real PoolManager, background option A, both token orders, `floorBps = 2500`.
abstract contract RangeCallFloorTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    uint16 internal constant FLOOR = 2500;
    uint256 internal constant BPS = 10_000;

    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    uint128 internal liq;
    uint128 internal liqA;
    uint128 internal liqB;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;
    uint256 internal premium;
    /// @dev Floor of the hook in use, for the model.
    uint16 internal fl;
    /// @dev Model: the floor each LP paid and their sum.
    uint256 internal escA;
    uint256 internal escB;
    uint256 internal E;

    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");
    address internal stranger = makeAddr("stranger");

    /// @dev Expected amounts of a knock-out (x == 0 at the latch).
    struct KO {
        uint256 base0;
        uint256 notional;
        uint256 y;
        uint256 feeBase;
        uint256 feeQuote;
        uint256 claimFunded;
    }

    /// @dev Expected amounts of an exercise after a knock-out.
    struct LE {
        uint256 bought;
        uint256 strike;
        uint256 lpBase;
        uint256 lpQuote;
    }

    /// @dev Expected amounts of a live exercise.
    struct LX {
        uint256 x;
        uint256 y;
        uint256 feeBase;
        uint256 feeQuote;
        uint256 base0;
        uint256 claim;
        uint256 bought;
        uint256 strike;
        uint256 lpBase;
        uint256 lpQuote;
    }

    /// @dev Escrow and liquidity of the deposit model.
    struct Model {
        uint256 e;
        uint128 l;
    }

    function floorBps() internal view virtual override returns (uint16) {
        return FLOOR;
    }

    /// Background option A and the default series [200, 690], open, with no deposit yet.
    function setUp() public virtual override {
        super.setUp();
        fl = FLOOR;
        (lo, hi) = _range(STRIKE, CAP);
        liq = _liquidityFor(lo, hi, 1000e18);
        liqA = liq * 3 / 4;
        liqB = liq - liqA;
        _addBackground(key, 20 * liq);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Floor paid with a range deposit of `rangeIn`: `ceil(rangeIn * floorBps / 10_000)`.
    function _esc(uint256 rangeIn) internal view returns (uint256) {
        return FullMath.mulDivRoundingUp(rangeIn, fl, BPS);
    }

    function _series() internal view returns (RangeCallHook.Series memory) {
        return hook.harnessSeries(id);
    }

    function _escrow() internal view returns (uint256) {
        return hook.harnessSeries(id).escrow;
    }

    /// @dev lpA deposits 3/4 and lpB 1/4 of `liq`; the model records the floor of each.
    function _depositAB() internal {
        escA = _esc(_baseIn(lo, hi, liqA));
        escB = _esc(_baseIn(lo, hi, liqB));
        E = escA + escB;
        _deposit(lpA, id, liqA);
        _deposit(lpB, id, liqB);
    }

    /// @dev Deposits, sells at half time to `holder`, then one day later; the holder has quote.
    function _sell() internal {
        _depositAB();
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        vm.warp(start + 1 days);
        _fundQuote(holder, 1e30);
    }

    function _deployFloor(uint160 slot, uint16 f, uint256 minLot) internal returns (RangeCallHookHarness) {
        return RangeCallHookHarness(
            _deployHook(
                "RangeCallHookHarness.sol:RangeCallHookHarness",
                abi.encode(manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, minLot, f),
                HOOK_FLAGS,
                slot
            )
        );
    }

    /// @dev Makes `h` (floor `f`) the hook the helpers act on.
    function _use(RangeCallHookHarness h, uint16 f) internal {
        hook = h;
        key = h.poolKey();
        poolId = key.toId();
        fl = f;
    }

    /// @dev A fresh hook with floor `f` and its own pool: same background, the default series open.
    function _freshHook(uint160 slot, uint16 f) internal {
        _use(_deployFloor(slot, f, MIN_LOT), f);
        _addBackground(key, 20 * liq);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
    }

    /// @dev F1 and I3: the hook's base claims equal `escrow + unpaidBase` summed over series, its quote claims
    ///      `unpaidQuote`, and it holds no ERC-20.
    function _assertF1(uint256 lastId) internal view {
        uint256 sumBase;
        uint256 sumQuote;
        for (uint256 i = 1; i <= lastId; ++i) {
            RangeCallHook.Series memory s = hook.harnessSeries(i);
            sumBase += uint256(s.escrow) + s.unpaidBase;
            sumQuote += s.unpaidQuote;
        }
        assertEq(_claims(base), sumBase, "F1 base claims == escrow + unpaidBase");
        assertEq(_claims(quoteC), sumQuote, "I3 quote claims == unpaidQuote");
        assertEq(_erc20(currency0, address(hook)), 0, "I3 no ERC-20 0");
        assertEq(_erc20(currency1, address(hook)), 0, "I3 no ERC-20 1");
    }

    /// @dev Expected knock-out fees: the same swap with the latch disarmed, read from the position; then the
    ///      armed swap to document tick `docTick` latches inside the third party's swap. Asserts the closure.
    function _knockOutTo(int24 docTick) internal returns (KO memory k) {
        uint256 snap = vm.snapshotState();
        hook.harnessSetMode(id, 0);
        _swapToDocTick(docTick);
        (k.feeBase, k.feeQuote) = _pendingFees(id);
        vm.revertToState(snap);
        _swapToDocTick(docTick);
        assertTrue(_filled(_tick(), lo, hi), "the swap crossed the cap");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "latched inside the third party's swap");
        k.base0 = _baseOut(lo, hi, liq);
        k.notional = _strikeQuote(lo, hi, k.base0);
        k.y = _fullY(lo, hi, liq);
        uint256 raw = k.y > k.notional ? k.y - k.notional : 0;
        uint256 cap = _capQuote(lo, hi, k.base0);
        k.claimFunded = raw < cap ? raw : cap;
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "status KnockedOut");
        assertEq(s.claimFunded, k.claimFunded, "claimFunded from the range only");
        assertEq(s.feeBase, k.feeBase, "feeBase");
        assertEq(s.feeQuote, k.feeQuote, "feeQuote");
        assertEq(s.lpBase, k.feeBase, "lpBase: x == 0, the floor not yet settled");
        assertEq(s.unpaidBase, k.feeBase, "unpaidBase");
        assertEq(s.escrow, E, "the floor survives the latch");
        assertEq(s.lpQuote, k.y + k.feeQuote - k.claimFunded, "lpQuote");
        assertEq(s.unpaidQuote, premium + k.y + k.feeQuote, "unpaidQuote");
        assertFalse(s.claimPaid, "claim not paid");
        assertEq(_positionLiquidity(id), 0, "position removed");
        _assertF1(id);
    }

    function _knockOut() internal returns (KO memory) {
        return _knockOutTo(800);
    }

    function _expectLatched(KO memory k, uint256 baseToBuy) internal view returns (LE memory l) {
        l.bought = baseToBuy < E ? baseToBuy : E;
        l.strike = _strikeQuote(lo, hi, l.bought);
        l.lpBase = k.feeBase + E - l.bought;
        l.lpQuote = k.y + k.feeQuote - k.claimFunded + l.strike;
    }

    /// @dev The series after an exercise of the floor on the latched path (status stays `KnockedOut`).
    function _assertLatchedExercised(KO memory k, LE memory l) internal view {
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "status stays KnockedOut");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "phase KnockedOut");
        assertTrue(s.claimPaid, "the claim is paid with the floor");
        assertEq(s.claimFunded, k.claimFunded, "claimFunded unchanged");
        assertEq(s.baseBought, l.bought, "baseBought");
        assertEq(s.strikePaid, l.strike, "strikePaid == strikeQuote(bought)");
        assertEq(s.escrow, 0, "floor settled");
        assertEq(s.lpBase, l.lpBase, "lpBase: fees + unbought floor");
        assertEq(s.unpaidBase, l.lpBase, "unpaidBase");
        assertEq(s.lpQuote, l.lpQuote, "lpQuote: + strike");
        assertEq(s.unpaidQuote, premium + l.lpQuote, "unpaidQuote");
        // F2, F3 and quote conservation.
        assertEq(k.feeBase + E, s.baseBought + s.lpBase, "F2 base");
        assertEq(k.y + k.feeQuote + s.strikePaid, s.claimFunded + s.lpQuote, "quote conserved");
        assertLe(s.baseBought, E, "F3 bought <= floor after a latch");
        _assertF1(id);
    }

    function _exFloor(address who, uint128 baseToBuy, uint128 minBase, uint256 minClaim, uint256 maxStrike)
        internal
        returns (uint256, uint256, uint256)
    {
        vm.prank(who);
        return hook.exerciseWithMinBase(id, baseToBuy, minBase, minClaim, maxStrike, "");
    }

    /// @dev Exercises the floor as `who` with exact guards and checks the payments.
    function _floorExerciseChecked(address who, KO memory k, uint256 baseToBuy) internal returns (LE memory l) {
        l = _expectLatched(k, baseToBuy);
        uint256 hb = _erc20(base, who);
        uint256 hq = _erc20(quoteC, who);
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.FloorSettled(id, l.bought, E - l.bought);
        (uint256 b, uint256 p, uint256 c) =
            _exFloor(who, uint128(baseToBuy), uint128(l.bought), k.claimFunded, l.strike);
        assertEq(b, l.bought, "returns bought");
        assertEq(p, l.strike, "returns strike");
        assertEq(c, k.claimFunded, "returns claim");
        assertEq(_erc20(base, who) - hb, l.bought, "holder receives the floor bought");
        assertEq(
            int256(_erc20(quoteC, who)) - int256(hq),
            int256(k.claimFunded) - int256(l.strike),
            "holder gets the claim and pays the strike"
        );
        assertEq(hook.balanceOf(who, id), 0, "right burned");
        _assertLatchedExercised(k, l);
    }

    function _expectLive(uint256 baseToBuy) internal view returns (LX memory e) {
        (e.x, e.y) = _principal(lo, hi, liq);
        (e.feeBase, e.feeQuote) = _pendingFees(id);
        e.base0 = _baseOut(lo, hi, liq);
        uint256 strikeOfSold = _strikeQuote(lo, hi, e.base0 - e.x);
        uint256 raw = e.y > strikeOfSold ? e.y - strikeOfSold : 0;
        uint256 cap = _capQuote(lo, hi, e.base0);
        e.claim = raw < cap ? raw : cap;
        uint256 avail = e.x + E;
        e.bought = baseToBuy < avail ? baseToBuy : avail;
        e.strike = _strikeQuote(lo, hi, e.bought);
        e.lpBase = avail - e.bought + e.feeBase;
        e.lpQuote = e.y - e.claim + e.strike + e.feeQuote;
    }

    function _assertLive(LX memory e) internal view {
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Exercised), "status Exercised");
        assertTrue(s.claimPaid, "claim paid at once");
        assertEq(s.claimFunded, e.claim, "claim from the range only");
        assertEq(s.baseBought, e.bought, "baseBought == min(baseToBuy, x + e)");
        assertEq(s.strikePaid, e.strike, "strikePaid");
        assertEq(s.feeBase, e.feeBase, "feeBase");
        assertEq(s.feeQuote, e.feeQuote, "feeQuote");
        assertEq(s.lpBase, e.lpBase, "lpBase == x + e - bought + feeBase");
        assertEq(s.unpaidBase, e.lpBase, "unpaidBase");
        assertEq(s.lpQuote, e.lpQuote, "lpQuote");
        assertEq(s.unpaidQuote, premium + e.lpQuote, "unpaidQuote");
        assertEq(s.escrow, 0, "floor taken");
        assertEq(_positionLiquidity(id), 0, "position removed");
        assertEq(e.x + e.feeBase + E, s.baseBought + s.lpBase, "F2 base");
        assertEq(e.y + e.feeQuote + s.strikePaid, s.claimFunded + s.lpQuote, "I9 quote");
        assertLe(s.baseBought, e.x + E, "F3 bought <= x + e");
        _assertF1(id);
    }

    /// @dev A live exercise as `holder` with exact guards.
    function _liveExercise(uint256 baseToBuy) internal returns (LX memory e) {
        e = _expectLive(baseToBuy);
        uint256 hb = _erc20(base, holder);
        uint256 hq = _erc20(quoteC, holder);
        vm.prank(holder);
        (uint256 b, uint256 p, uint256 c) =
            hook.exerciseWithMinBase(id, uint128(baseToBuy), uint128(e.bought), e.claim, e.strike, "");
        assertEq(b, e.bought, "returns bought");
        assertEq(p, e.strike, "returns strike");
        assertEq(c, e.claim, "returns claim");
        assertEq(_erc20(base, holder) - hb, e.bought, "holder base");
        assertEq(int256(_erc20(quoteC, holder)) - int256(hq), int256(e.claim) - int256(e.strike), "holder quote");
        _assertLive(e);
    }

    /// @dev `redeem` by `lp` pays `floor(pot * shares / liq)` of each pot, plus its premium share.
    function _redeemExpect(address lp, uint128 shares, uint256 lpBase, uint256 lpQuote) internal {
        uint256 b0_ = _erc20(base, lp);
        uint256 q0 = _erc20(quoteC, lp);
        uint256 eb = FullMath.mulDiv(lpBase, shares, liq);
        uint256 eq = FullMath.mulDiv(lpQuote, shares, liq) + FullMath.mulDiv(premium, shares, liq);
        vm.prank(lp);
        (uint256 bo, uint256 qo) = hook.redeem(id);
        assertEq(bo, eb, "redeem base");
        assertEq(qo, eq, "redeem quote");
        assertEq(_erc20(base, lp) - b0_, eb, "LP base received");
        assertEq(_erc20(quoteC, lp) - q0, eq, "LP quote received");
    }

    function _floorTerms(uint128 l, uint256 e, uint16 reserveBps) internal view returns (Terms memory t) {
        t.base0 = _baseOut(lo, hi, l);
        t.notional = _strikeQuote(lo, hi, t.base0);
        t.reserve = FullMath.mulDivRoundingUp(t.notional + _strikeQuote(lo, hi, e), reserveBps, BPS);
        t.cap = _capQuote(lo, hi, t.base0 + e);
        uint256 four = 4 * t.reserve;
        t.start = t.cap < four ? t.cap : four;
        if (t.start < t.reserve) t.start = t.reserve;
    }

    function _upLimit(int24 docTick) internal view returns (uint160) {
        return TickMath.getSqrtPriceAtTick(_poolTick(docTick));
    }

    // ------------------------------------------------------------------------------------------------
    // Deposit and withdrawal
    // ------------------------------------------------------------------------------------------------

    function _depositStep(address lp, uint128 l, Model memory m) internal returns (Model memory) {
        _prepareLp(lp);
        uint256 rangeIn = _baseIn(lo, hi, l);
        uint256 esc = _esc(rangeIn);
        uint256 before = _erc20(base, lp);
        vm.prank(lp);
        uint256 paid = hook.deposit(id, l, rangeIn + esc);
        assertEq(paid, rangeIn + esc, "deposit returns range + floor");
        assertEq(before - _erc20(base, lp), rangeIn + esc, "LP paid range + floor");
        m.e += esc;
        m.l += l;
        assertEq(_escrow(), m.e, "escrow == sum of the floors");
        assertEq(_positionLiquidity(id), m.l, "only the range is in the pool");
        assertEq(_claims(base), m.e, "F1: the floor is held as claims");
        return m;
    }

    function _withdrawStep(address lp, uint128 l, Model memory m) internal returns (Model memory) {
        uint256 escOut = FullMath.mulDiv(m.e, l, m.l);
        uint256 rangeOut = _baseOut(lo, hi, l);
        uint256 before = _erc20(base, lp);
        vm.prank(lp);
        uint256 out = hook.withdraw(id, l);
        assertEq(out, rangeOut + escOut, "withdraw returns range + pro-rata floor");
        assertEq(_erc20(base, lp) - before, rangeOut + escOut, "LP received range + floor");
        m.e -= escOut;
        m.l -= l;
        assertEq(_escrow(), m.e, "escrow after withdrawal");
        assertEq(_positionLiquidity(id), m.l, "position liquidity");
        assertEq(_claims(base), m.e, "F1 after withdrawal");
        return m;
    }

    function _runOrder(uint8[3] memory o) internal {
        address[3] memory who = [lpA, lpB, lpC];
        uint128[3] memory l = [liq / 2 + 7, liq / 3, uint128(1_000_003)];
        Model memory m;
        for (uint256 i; i < 3; ++i) {
            m = _depositStep(who[o[i]], l[o[i]], m);
        }
        uint128 half = l[o[0]] / 2;
        m = _withdrawStep(who[o[0]], half, m);
        for (uint256 i; i < 3; ++i) {
            m = _withdrawStep(who[o[i]], i == 0 ? l[o[0]] - half : l[o[i]], m);
        }
        assertEq(m.l, 0, "everyone left");
        assertEq(m.e, 0, "model escrow 0");
        assertEq(_escrow(), 0, "F7: the last LP leaves escrow == 0");
        assertEq(_claims(base), 0, "no base claims left");
    }

    /// Three LPs deposit and withdraw in every order: each deposit pulls `baseIn + ceil(baseIn * 25%)`, each
    /// withdrawal pays `baseOut + floor(escrow * L / liquidity)`, the last LP gets exactly the remainder, and
    /// the floor is held as the hook's base claims throughout.
    function test_F_depositWithdraw_threeLpsInEveryOrder_lastLeavesNoEscrow() public {
        uint8[3][6] memory perms =
            [[uint8(0), 1, 2], [uint8(0), 2, 1], [uint8(1), 0, 2], [uint8(1), 2, 0], [uint8(2), 0, 1], [uint8(2), 1, 0]];
        for (uint256 p; p < 6; ++p) {
            uint256 snap = vm.snapshotState();
            _runOrder(perms[p]);
            vm.revertToState(snap);
        }
    }

    /// `maxBaseIn` one wei below range + floor (and exactly the range alone) reverts with `BaseInAboveMax` and
    /// changes nothing; exactly range + floor succeeds.
    function test_F_deposit_maxBaseInOneWeiShort_stateUnchanged() public {
        _prepareLp(lpA);
        uint256 rangeIn = _baseIn(lo, hi, liqA);
        uint256 esc = _esc(rangeIn);
        assertGt(esc, 0, "a real floor");
        uint256 bal = _erc20(base, lpA);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.BaseInAboveMax.selector);
        hook.deposit(id, liqA, rangeIn + esc - 1);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.BaseInAboveMax.selector);
        hook.deposit(id, liqA, rangeIn);
        assertEq(_erc20(base, lpA), bal, "LP balance unchanged");
        assertEq(_escrow(), 0, "escrow unchanged");
        assertEq(_series().liquidity, 0, "series liquidity unchanged");
        assertEq(_positionLiquidity(id), 0, "position unchanged");
        (uint128 shares,) = hook.sharesOf(id, lpA);
        assertEq(shares, 0, "no shares");
        assertEq(_claims(base), 0, "no claims");
        vm.prank(lpA);
        assertEq(hook.deposit(id, liqA, rangeIn + esc), rangeIn + esc, "exact bound succeeds");
        assertEq(_escrow(), esc, "escrow");
    }

    /// An allowance that covers only the range part (or one wei less than range + floor) makes the whole
    /// deposit revert, with no state change; the exact allowance succeeds and is used up.
    function test_F_deposit_allowanceForTheRangeOnly_revertsWhole() public {
        MockERC20 token = MockERC20(Currency.unwrap(base));
        token.mint(lpC, 1e36);
        uint256 rangeIn = _baseIn(lo, hi, liqA);
        uint256 esc = _esc(rangeIn);
        uint256 bal = _erc20(base, lpC);
        uint256 pm = _erc20(base, address(manager));
        uint256[2] memory allowances = [rangeIn, rangeIn + esc - 1];
        for (uint256 i; i < 2; ++i) {
            vm.prank(lpC);
            token.approve(address(hook), allowances[i]);
            vm.prank(lpC);
            vm.expectRevert(bytes("TRANSFER_FROM_FAILED"));
            hook.deposit(id, liqA, type(uint256).max);
            assertEq(_erc20(base, lpC), bal, "LP balance unchanged");
            assertEq(_erc20(base, address(manager)), pm, "PoolManager balance unchanged");
            assertEq(_escrow(), 0, "escrow unchanged");
            assertEq(_positionLiquidity(id), 0, "position unchanged");
            (uint128 shares,) = hook.sharesOf(id, lpC);
            assertEq(shares, 0, "no shares");
        }
        vm.prank(lpC);
        token.approve(address(hook), rangeIn + esc);
        vm.prank(lpC);
        assertEq(hook.deposit(id, liqA, type(uint256).max), rangeIn + esc, "exact allowance succeeds");
        assertEq(token.allowance(lpC, address(hook)), 0, "allowance used up");
        assertEq(_escrow(), esc, "escrow");
    }

    // ------------------------------------------------------------------------------------------------
    // Auction
    // ------------------------------------------------------------------------------------------------

    /// The auction prices range + floor: `auctionBounds(notional + strikeQuote(e), capQuote(base0 + e))`, at
    /// start, half time and `end - 1`. `base0`, `notionalQuote` and `Sold` stay range-only; the escrow is kept.
    function test_F_auctionPrice_includesTheFloor() public {
        _depositAB();
        Terms memory t = _floorTerms(liq, E, RESERVE_BPS);
        Terms memory t0 = _terms(lo, hi, liq, RESERVE_BPS);
        assertEq(t.notional, t0.notional, "notional is range-only");
        assertGt(t.reserve, t0.reserve, "the floor raises the reserve");
        assertGt(t.start, t0.start, "the floor raises the start price");
        uint40[3] memory at = [start, start + 30 minutes, end - 1];
        for (uint256 i; i < 3; ++i) {
            uint256 snap = vm.snapshotState();
            vm.warp(at[i]);
            uint256 expected = _priceAt(t, start, end, at[i]);
            _prepareBidder(bidder);
            vm.expectEmit(true, true, true, true, address(hook));
            emit IRangeCall.Sold(id, bidder, holder, expected, t.base0, t.notional);
            vm.prank(bidder);
            uint256 p = hook.bid(id, type(uint256).max, holder);
            assertEq(p, expected, "price of the floor formula");
            RangeCallHook.Series memory s = _series();
            assertEq(s.base0, t.base0, "base0 range-only");
            assertEq(s.notionalQuote, t.notional, "notionalQuote range-only");
            assertEq(s.premium, expected, "premium");
            assertEq(s.escrow, E, "escrow kept through the sale");
            _assertF1(id);
            vm.revertToState(snap);
        }
    }

    /// At the largest reserve the start price is the cap `capQuote(base0 + e)`, which includes the floor.
    function test_F_auctionStart_capIncludesTheFloor_atMaxReserve() public {
        vm.prank(curator);
        id = hook.openSeries(lo, hi, start, end, expiry, 200, MAX_BASE);
        _depositAB();
        Terms memory t = _floorTerms(liq, E, 200);
        assertEq(t.start, t.cap, "the cap binds");
        assertGt(t.cap, _capQuote(lo, hi, t.base0), "cap of base0 + e above cap of base0");
        vm.warp(start);
        assertEq(_bid(bidder, id, holder), t.cap, "start price == capQuote(base0 + e)");
    }

    /// With `floorBps = 0` the price is exactly the old formula of §6.6.
    function test_F_auctionPrice_floorZero_isTheOldPrice() public {
        _freshHook(2, 0);
        _depositAB();
        assertEq(E, 0, "no floor");
        Terms memory t0 = _terms(lo, hi, liq, RESERVE_BPS);
        vm.warp(start + 30 minutes);
        assertEq(_bid(bidder, id, holder), _priceAt(t0, start, end, block.timestamp), "old price");
        assertEq(_series().escrow, 0, "no escrow");
    }

    /// The minimum lot is range-only: a range lot just below `minLotQuote` is void and `bid` reverts with
    /// `LotTooSmall`, even though range + floor is worth more than the minimum.
    function test_F_minimumLot_isRangeOnly() public {
        uint256 perToken = _strikeQuote(lo, hi, 1e18);
        uint128 l = _liquidityFor(lo, hi, FullMath.mulDiv(MIN_LOT, 1e18, perToken) * 99 / 100);
        E = _esc(_baseIn(lo, hi, l));
        _deposit(lpA, id, l);
        uint256 notional = _strikeQuote(lo, hi, _baseOut(lo, hi, l));
        assertLt(notional, MIN_LOT, "range lot below the minimum");
        assertGt(notional + _strikeQuote(lo, hi, E), MIN_LOT, "range + floor above it");
        vm.warp(start);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.LotTooSmall.selector);
        hook.bid(id, type(uint256).max, holder);
    }

    // ------------------------------------------------------------------------------------------------
    // Live exercise
    // ------------------------------------------------------------------------------------------------

    /// Untouched range: the holder buys `x + e = base0 + e` at `strikeQuote(base0 + e)`, no claim; the LPs get
    /// the strike and no base.
    function test_F_liveExercise_buysRangeAndFloor() public {
        _sell();
        LX memory e = _liveExercise(type(uint128).max);
        assertEq(e.x, e.base0, "untouched");
        assertEq(e.claim, 0, "no claim below the strike");
        assertEq(e.bought, e.base0 + E, "range + floor");
        assertEq(e.lpBase, 0, "no base left to the LPs");
        _redeemExpect(lpA, liqA, e.lpBase, e.lpQuote);
        _redeemExpect(lpB, liqB, e.lpBase, e.lpQuote);
    }

    /// Inside the range (document tick 400): `baseToBuy` below `x`, between `x` and `x + e`, and above
    /// `x + e` (capped at `x + e`); every amount exact, the claim range-only.
    function test_F_liveExercise_partial_threeCases() public {
        _sell();
        _swapToDocTick(400);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "live inside the range");
        (uint256 x,) = _principal(lo, hi, liq);
        assertGt(x, 0, "some range left");
        uint256[3] memory bb = [x / 2, x + E / 2, x + E + 1e18];
        for (uint256 i; i < 3; ++i) {
            uint256 snap = vm.snapshotState();
            LX memory e = _liveExercise(bb[i]);
            assertGt(e.claim, 0, "a real claim");
            if (i == 2) assertEq(e.bought, x + E, "capped at x + e");
            else assertEq(e.bought, bb[i], "bought what was asked");
            _redeemExpect(lpA, liqA, e.lpBase, e.lpQuote);
            vm.revertToState(snap);
        }
    }

    /// A sweep past the cap with the latch disarmed leaves `x == 0` on a live series: the holder still buys
    /// exactly the floor (`minBaseBought = e`); `e + 1` reverts with `BaseBelowMin`.
    function test_F_fullSweepWithoutALatch_buysExactlyTheFloor() public {
        _sell();
        hook.harnessSetMode(id, 0);
        _swapToDocTick(800);
        assertTrue(_filled(_tick(), lo, hi), "swept");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "not latched");
        LX memory e = _expectLive(type(uint128).max);
        assertEq(e.x, 0, "the range is all quote");
        assertEq(e.bought, E, "the floor");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.BaseBelowMin.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, uint128(E + 1), 0, type(uint256).max, "");
        _liveExercise(type(uint128).max);
    }

    // ------------------------------------------------------------------------------------------------
    // After a knock-out
    // ------------------------------------------------------------------------------------------------

    /// Headline (F4): a third party's swap knocks the series out; the holder then buys exactly `e` at
    /// `strikeQuote(e)` and receives `claimFunded`; status stays `KnockedOut`; the LPs redeem before expiry.
    function test_F4_latchInAThirdPartySwap_thenTheFloorAtTheStrike() public {
        _sell();
        KO memory k = _knockOut();
        assertGt(k.claimFunded, 0, "a real claim");
        LE memory l = _floorExerciseChecked(holder, k, type(uint128).max);
        assertEq(l.bought, E, "exactly the floor");
        assertEq(l.lpBase, k.feeBase, "LPs: fees only");
        _redeemExpect(lpA, liqA, l.lpBase, l.lpQuote);
        _redeemExpect(lpB, liqB, l.lpBase, l.lpQuote);
        _assertF1(id);
    }

    /// A partial floor exercise after the latch: the unbought floor goes to the LPs.
    function test_F_latch_partialFloorExercise_restToTheLps() public {
        _sell();
        KO memory k = _knockOut();
        LE memory l = _floorExerciseChecked(holder, k, E / 3);
        assertEq(l.bought, E / 3, "a third of the floor");
        assertEq(l.lpBase, k.feeBase + E - E / 3, "the rest to the LPs");
        _redeemExpect(lpA, liqA, l.lpBase, l.lpQuote);
        _redeemExpect(lpB, liqB, l.lpBase, l.lpQuote);
        _assertF1(id);
    }

    /// The curator record rebuilt from events (R2, C1) counts a knocked-out series once even when its floor
    /// is exercised later (`KnockedOut`, then `Exercised` and `FloorSettled`): the purchase is added, the
    /// claim and premium are not added twice, and the record equals the lens receipt's `lpVsPlain`.
    function test_F_record_latchedFloorExercise_countsTheSeriesOnce() public {
        vm.recordLogs();
        _sell();
        KO memory k = _knockOut();
        LE memory l = _floorExerciseChecked(holder, k, E / 3);
        Tally memory t = _tally(address(hook), vm.getRecordedLogs());
        assertEq(t.sold, 1, "sold");
        assertEq(t.knockedOut, 1, "counted as knocked out");
        assertEq(t.exercised, 0, "not counted as exercised too");
        assertEq(t.exercised + t.knockedOut + t.lapsed, t.sold, "R2: each sold series counts once");
        assertEq(t.cumClaimFunded, k.claimFunded, "claim counted once");
        assertEq(t.cumBaseBought, l.bought, "floor purchase");
        assertEq(t.cumStrikePaid, l.strike, "strike");
        IRangeCall.Receipt memory r = new RangeCallExerciseLens().receipt(hook, id);
        assertEq(t.cumVsPlain, r.lpVsPlain, "C1: record == sum of receipts");
        assertEq(r.baseBought, l.bought, "receipt baseBought");
        assertEq(uint8(r.status), uint8(IRangeCall.Status.KnockedOut), "receipt status");
    }

    /// `claim` after the latch takes the cash and forfeits the floor to the LPs (`FloorSettled(id, 0, e)`);
    /// the right is gone; the LPs redeem `feeBase + e` pro-rata before expiry.
    function test_F_latchThenClaim_forfeitsTheFloorToTheLps() public {
        _sell();
        KO memory k = _knockOut();
        uint256 hq = _erc20(quoteC, holder);
        uint256 hb = _erc20(base, holder);
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.FloorSettled(id, 0, E);
        vm.prank(holder);
        assertEq(hook.claim(id), k.claimFunded, "claim");
        assertEq(_erc20(quoteC, holder) - hq, k.claimFunded, "cash paid");
        assertEq(_erc20(base, holder), hb, "no base");
        RangeCallHook.Series memory s = _series();
        assertEq(s.escrow, 0, "floor released");
        assertEq(s.lpBase, k.feeBase + E, "lpBase += e");
        assertEq(s.unpaidBase, k.feeBase + E, "unpaidBase += e");
        assertTrue(s.claimPaid, "claim paid");
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "status KnockedOut");
        _assertF1(id);
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        uint256 lpQuote = k.y + k.feeQuote - k.claimFunded;
        _redeemExpect(lpA, liqA, k.feeBase + E, lpQuote);
        _redeemExpect(lpB, liqB, k.feeBase + E, lpQuote);
        _assertF1(id);
    }

    /// F5, I13: after the latch `redeem` reverts with `FloorPending` until expiry (premium can be claimed);
    /// at expiry it releases the floor itself and the LPs get `feeBase + e` pro-rata; the claim still pays the
    /// cash afterwards, and the floor can no longer be exercised.
    function test_F5_I13_latchExpiryRedeem_releasesTheFloor_claimStillPays() public {
        _sell();
        KO memory k = _knockOut();
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.FloorPending.selector);
        hook.redeem(id);
        vm.warp(expiry - 1);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.FloorPending.selector);
        hook.redeem(id);
        vm.warp(expiry);
        uint256 lpQuote = k.y + k.feeQuote - k.claimFunded;
        vm.expectEmit(true, false, false, true, address(hook));
        emit IRangeCall.FloorSettled(id, 0, E);
        _redeemExpect(lpA, liqA, k.feeBase + E, lpQuote);
        assertEq(_escrow(), 0, "released by the first redeem");
        _redeemExpect(lpB, liqB, k.feeBase + E, lpQuote);
        _assertF1(id);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        vm.warp(expiry + 30 days);
        uint256 hq = _erc20(quoteC, holder);
        vm.prank(holder);
        assertEq(hook.claim(id), k.claimFunded, "I13: the claim still pays");
        assertEq(_erc20(quoteC, holder) - hq, k.claimFunded, "paid");
        _assertF1(id);
    }

    /// I21: the right moves after the latch; the new holder exercises the floor; the old holder cannot.
    function test_I21_rightTransferredAfterTheLatch_newHolderTakesTheFloor() public {
        _sell();
        KO memory k = _knockOut();
        vm.prank(holder);
        hook.transfer(stranger, id, 1);
        assertEq(hook.balanceOf(stranger, id), 1, "moved");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        _fundQuote(stranger, 1e30);
        _floorExerciseChecked(stranger, k, type(uint128).max);
    }

    /// I19: a holder contract with zero balances exercises the floor on the latched path, sells the base to a
    /// venue inside `onExercise` and pays the strike from the proceeds.
    function test_I19_cashlessOnExercise_onTheLatchedPath() public {
        _sell();
        KO memory k = _knockOut();
        RangeCallMockBuyer buyer = new RangeCallMockBuyer(IRangeCall(address(hook)), manager, b0);
        vm.prank(holder);
        hook.transfer(address(buyer), id, 1);
        RangeCallMockVenue venue =
            new RangeCallMockVenue(ERC20(Currency.unwrap(base)), ERC20(Currency.unwrap(quoteC)), 1.04e18);
        MockERC20(Currency.unwrap(quoteC)).mint(address(venue), 1e30);
        buyer.setVenue(venue);
        assertEq(_erc20(base, address(buyer)) + _erc20(quoteC, address(buyer)), 0, "zero balances");
        LE memory l = _expectLatched(k, E);
        uint256 owed = l.strike - k.claimFunded;
        assertGt(owed, 0, "a payment is owed");
        (uint256 b, uint256 p, uint256 c) = buyer.exercise(
            id, type(uint128).max, 0, type(uint256).max, abi.encode(RangeCallMockBuyer.Mode.SellVenue, 0)
        );
        assertEq(b, E, "bought the floor");
        assertEq(p, l.strike, "strike");
        assertEq(c, k.claimFunded, "claim");
        assertEq(buyer.calls(), 1, "callback ran once");
        assertEq(buyer.seenBaseBought(), E, "callback: baseBought");
        assertEq(buyer.seenOwed(), owed, "callback: owed");
        assertEq(buyer.seenClaim(), k.claimFunded, "callback: claim");
        assertEq(buyer.baseAtCallback(), E, "base delivered before payment");
        assertEq(buyer.quoteAtCallback(), 0, "no quote before the sale");
        uint256 proceeds = buyer.saleProceeds();
        assertEq(proceeds, E * 1.04e18 / 1e18, "venue paid");
        assertEq(_erc20(quoteC, address(buyer)), proceeds - owed, "profit kept");
        assertEq(_erc20(base, address(buyer)), 0, "all base sold");
        _assertLatchedExercised(k, l);
    }

    /// Lapse: a live series closed at expiry gives the LPs `x + feeBase + e`; the holder gets nothing.
    function test_F_lapse_returnsTheFloorToTheLps() public {
        _sell();
        _swapToDocTick(400);
        vm.warp(expiry);
        (uint256 x, uint256 y) = _principal(lo, hi, liq);
        (uint256 fb, uint256 fq) = _pendingFees(id);
        uint256 hb = _erc20(base, holder);
        hook.close(id);
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Expired), "Expired");
        assertEq(s.lpBase, x + fb + E, "lpBase == x + feeBase + e");
        assertEq(s.unpaidBase, x + fb + E, "unpaidBase");
        assertEq(s.lpQuote, y + fq, "lpQuote");
        assertEq(s.escrow, 0, "floor released");
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
        assertEq(_erc20(base, holder), hb, "holder gets nothing");
        _assertF1(id);
        _redeemExpect(lpA, liqA, x + fb + E, y + fq);
        _redeemExpect(lpB, liqB, x + fb + E, y + fq);
        _assertF1(id);
    }

    /// Unsold at `auctionEnd`: the LPs get `base0 + e`, within rounding of what they paid.
    function test_F_unsold_returnsTheFloor() public {
        _depositAB();
        uint256 paidA = _baseIn(lo, hi, liqA) + escA;
        uint256 paidB = _baseIn(lo, hi, liqB) + escB;
        vm.warp(end);
        hook.close(id);
        uint256 lpBase = _baseOut(lo, hi, liq) + E;
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Unsold), "Unsold");
        assertEq(s.lpBase, lpBase, "lpBase == base0 + e");
        assertEq(s.lpQuote, 0, "no quote");
        assertEq(s.escrow, 0, "floor released");
        _assertF1(id);
        uint256 a0 = _erc20(base, lpA);
        _redeemExpect(lpA, liqA, lpBase, 0);
        assertApproxEqAbs(_erc20(base, lpA) - a0, paidA, 3, "A gets back what it paid");
        uint256 b0_ = _erc20(base, lpB);
        _redeemExpect(lpB, liqB, lpBase, 0);
        assertApproxEqAbs(_erc20(base, lpB) - b0_, paidB, 3, "B gets back what it paid");
        _assertF1(id);
    }

    /// Void (the range was entered before the sale): `close` gives the LPs `x + feeBase + e` and `y + feeQuote`.
    function test_F_void_returnsTheFloor() public {
        _depositAB();
        _swapToDocTick(400);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        (uint256 x, uint256 y) = _principal(lo, hi, liq);
        (uint256 fb, uint256 fq) = _pendingFees(id);
        hook.close(id);
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Unsold), "Unsold");
        assertEq(s.lpBase, x + fb + E, "lpBase == x + feeBase + e");
        assertEq(s.lpQuote, y + fq, "lpQuote");
        assertEq(s.escrow, 0, "floor released");
        _assertF1(id);
        _redeemExpect(lpA, liqA, x + fb + E, y + fq);
        _redeemExpect(lpB, liqB, x + fb + E, y + fq);
        _assertF1(id);
    }

    /// The knock-out swap returns the same `BalanceDelta` and final price as a twin hook with `floorBps = 0`
    /// and the same live liquidity; both knock out with the same claim; the floor stays in escrow.
    function test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin() public {
        _depositAB();
        hook.harnessGoLive(id);
        uint256 floorE = E;
        RangeCallHookHarness floorHook = hook;
        PoolKey memory floorKey = key;
        uint256 floorId = id;
        _freshHook(2, 0);
        _depositAB();
        hook.harnessGoLive(id);
        RangeCallHookHarness twinHook = hook;
        PoolKey memory twinKey = key;
        uint160 limit = b0 ? MAX_PRICE_LIMIT : MIN_PRICE_LIMIT;

        BalanceDelta dTwin = _swap(twinKey, _upIsZeroForOne(), -40_000e18, limit);
        BalanceDelta dFloor = _swap(floorKey, _upIsZeroForOne(), -40_000e18, limit);
        assertEq(BalanceDelta.unwrap(dFloor), BalanceDelta.unwrap(dTwin), "same BalanceDelta");
        (uint160 pT,,,) = manager.getSlot0(twinKey.toId());
        (uint160 pF,,,) = manager.getSlot0(floorKey.toId());
        assertEq(pF, pT, "same final price");
        RangeCallHook.Series memory sT = twinHook.harnessSeries(id);
        RangeCallHook.Series memory sF = floorHook.harnessSeries(floorId);
        assertEq(uint8(sT.status), uint8(IRangeCall.Status.KnockedOut), "twin knocked out");
        assertEq(uint8(sF.status), uint8(IRangeCall.Status.KnockedOut), "floor hook knocked out");
        assertEq(sF.claimFunded, sT.claimFunded, "same claim");
        assertEq(sF.lpQuote, sT.lpQuote, "same lpQuote");
        assertEq(sF.lpBase, sT.lpBase, "same lpBase");
        assertEq(sF.feeQuote, sT.feeQuote, "same feeQuote");
        assertEq(sF.escrow, floorE, "floor kept");
        assertEq(sT.escrow, 0, "twin has no floor");
    }

    // ------------------------------------------------------------------------------------------------
    // Failure states
    // ------------------------------------------------------------------------------------------------

    /// The latched exercise works at `expiry - 1` and reverts with `WrongPhase(KnockedOut)` at `expiry` and
    /// after; the claim still pays.
    function test_F_latchedExercise_atAndAfterExpiry_wrongPhase() public {
        _sell();
        KO memory k = _knockOut();
        uint256 snap = vm.snapshotState();
        vm.warp(expiry - 1);
        _floorExerciseChecked(holder, k, type(uint128).max);
        vm.revertToState(snap);
        uint256 strike = _strikeQuote(lo, hi, E);
        vm.warp(expiry);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, uint128(E), k.claimFunded, strike, "");
        vm.warp(expiry + 1);
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        assertEq(_escrow(), E, "floor still pending");
        vm.prank(holder);
        assertEq(hook.claim(id), k.claimFunded, "claim");
        assertEq(_escrow(), 0, "claim released the floor");
        _assertF1(id);
    }

    /// With `floorBps = 0` an exercise after the knock-out reverts with `WrongPhase(KnockedOut)`, as today.
    function test_F_latchedExercise_floorZero_wrongPhase() public {
        _freshHook(2, 0);
        _sell();
        KO memory k = _knockOut();
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exercise(id, 0, 0, 0, "");
        vm.prank(holder);
        assertEq(hook.claim(id), k.claimFunded, "claim pays");
        // No pending floor: the LPs redeem before expiry.
        _redeemExpect(lpA, liqA, k.feeBase, k.y + k.feeQuote - k.claimFunded);
    }

    /// After a floor exercise a second exercise and a claim revert with `NotHolder`.
    function test_F_afterTheFloorExercise_secondExerciseAndClaim_notHolder() public {
        _sell();
        KO memory k = _knockOut();
        _floorExerciseChecked(holder, k, type(uint128).max);
        vm.startPrank(holder);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, 0, 0, 0, "");
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.stopPrank();
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
    }

    /// Guards on the latched path, each off by one: `minBaseBought = e + 1` (BaseBelowMin), `maxStrike` one
    /// atom low (StrikeAboveMax), `minClaim` one atom high (ClaimBelowMin); a stranger gets NotHolder. Nothing
    /// changes; then the exact guards succeed.
    function test_F_latchedGuards_offByOne() public {
        _sell();
        KO memory k = _knockOut();
        uint256 strike = _strikeQuote(lo, hi, E);
        uint128 max = type(uint128).max;
        vm.prank(holder);
        vm.expectRevert(IRangeCall.BaseBelowMin.selector);
        hook.exerciseWithMinBase(id, max, uint128(E + 1), k.claimFunded, strike, "");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.StrikeAboveMax.selector);
        hook.exerciseWithMinBase(id, max, uint128(E), k.claimFunded, strike - 1, "");
        vm.prank(holder);
        vm.expectRevert(IRangeCall.ClaimBelowMin.selector);
        hook.exerciseWithMinBase(id, max, uint128(E), k.claimFunded + 1, strike, "");
        vm.prank(stranger);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exerciseWithMinBase(id, max, uint128(E), k.claimFunded, strike, "");
        RangeCallHook.Series memory s = _series();
        assertEq(s.escrow, E, "escrow unchanged");
        assertFalse(s.claimPaid, "claim unpaid");
        assertEq(s.baseBought, 0, "nothing bought");
        assertEq(hook.balanceOf(holder, id), 1, "right kept");
        _assertF1(id);
        _floorExerciseChecked(holder, k, max);
    }

    /// Re-entering `redeem` or `claim` from `onExercise` on the latched path reverts with `Reentrancy`; the
    /// floor stays pending and a plain exercise works afterwards.
    function test_F_reentrancyFromOnExercise_onTheLatchedPath() public {
        _sell();
        KO memory k = _knockOut();
        RangeCallMockBuyer buyer = new RangeCallMockBuyer(IRangeCall(address(hook)), manager, b0);
        vm.prank(holder);
        hook.transfer(address(buyer), id, 1);
        MockERC20(Currency.unwrap(quoteC)).mint(address(buyer), 1e30);
        uint256[2] memory targets =
            [uint256(RangeCallMockBuyer.Target.Redeem), uint256(RangeCallMockBuyer.Target.Claim)];
        for (uint256 i; i < 2; ++i) {
            vm.expectRevert(abi.encodeWithSelector(IRangeCall.Reentrancy.selector));
            buyer.exercise(
                id,
                type(uint128).max,
                0,
                type(uint256).max,
                abi.encode(RangeCallMockBuyer.Mode.Reenter, (targets[i] << 128) | id)
            );
            assertEq(_escrow(), E, "floor still pending");
            assertEq(hook.balanceOf(address(buyer), id), 1, "right kept");
            assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "still knocked out");
        }
        buyer.approveQuote(type(uint256).max);
        (uint256 b,,) = buyer.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        assertEq(b, E, "plain exercise takes the floor");
        _assertLatchedExercised(k, _expectLatched(k, E));
    }

    /// The constructor rejects `floorBps` above 10,000 with `InvalidFloor` and accepts 10,000.
    function test_F_constructor_invalidFloor() public {
        bytes memory args = abi.encode(
            manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, MIN_LOT, uint16(10_001)
        );
        address target = address(HOOK_NAMESPACE | (uint160(91) << 16) | HOOK_FLAGS);
        vm.etch(target, abi.encodePacked(vm.getCode("RangeCallHook.sol:RangeCallHook"), args));
        (bool ok, bytes memory ret) = target.call("");
        assertFalse(ok, "10,001 rejected");
        assertEq(ret, abi.encodeWithSelector(IRangeCall.InvalidFloor.selector), "InvalidFloor");
        RangeCallHookHarness full = _deployFloor(4, 10_000, MIN_LOT);
        assertEq(full.floorBps(), 10_000, "10,000 accepted");
        assertEq(RangeCallHook(address(hook)).floorBps(), FLOOR, "fixture hook floor");
    }

    /// Largest floor (10,000), a lot just above the minimum and the widest range (960 ticks): the sale
    /// succeeds, a crossing swap given too little gas for the latch reverts as a whole with nothing changed,
    /// and with enough gas the latch never reverts the swap; the holder then takes the whole floor.
    function test_F_maxFloor_minLot_widestRange_latchNeverRevertsTheSwap() public {
        _use(_deployFloor(3, 10_000, MIN_LOT), 10_000);
        (lo, hi) = _range(200, 1160);
        assertEq(int256(hi) - int256(lo), 960, "widest range");
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
        liq = _minLotLiquidity();
        liqA = liq;
        liqB = 0;
        (start, end, expiry) = _schedule();
        vm.prank(curator);
        id = hook.openSeries(lo, hi, start, end, expiry, RESERVE_BPS, MAX_BASE);
        uint256 rangeIn = _baseIn(lo, hi, liq);
        E = _esc(rangeIn);
        assertEq(E, rangeIn, "the floor equals the range");
        _deposit(lpA, id, liq);
        assertEq(_escrow(), E, "escrow");
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        assertGe(_series().notionalQuote, MIN_LOT, "lot at the minimum");
        vm.warp(start + 1 days);
        _fundQuote(holder, 1e30);
        _latchGasCheck();
    }

    function _minLotLiquidity() internal view returns (uint128 l) {
        uint256 n = FullMath.mulDivRoundingUp(MIN_LOT, 1e18, _strikeQuote(lo, hi, 1e18));
        l = _liquidityFor(lo, hi, n);
        while (_strikeQuote(lo, hi, _baseOut(lo, hi, l)) < MIN_LOT) l += 1 + l / 1e9;
        assertLt(_strikeQuote(lo, hi, _baseOut(lo, hi, l)) - MIN_LOT, MIN_LOT / 1e6, "just above the minimum");
    }

    function _latchGasCheck() internal {
        bytes memory call = abi.encodeCall(
            swapRouter.swap, (key, SwapParams(!b0, -1e30, _upLimit(1300)), PoolSwapTest.TestSettings(false, false), "")
        );
        uint256 snap = vm.snapshotState();
        hook.harnessSetMode(id, 0);
        vm.prank(swapper);
        uint256 g = gasleft();
        (bool ok,) = address(swapRouter).call(call);
        uint256 disarmed = g - gasleft();
        assertTrue(ok, "disarmed swap");
        vm.revertToState(snap);
        snap = vm.snapshotState();
        vm.prank(swapper);
        g = gasleft();
        (ok,) = address(swapRouter).call(call);
        uint256 armed = g - gasleft();
        assertTrue(ok, "armed swap succeeds");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "latched");
        vm.revertToState(snap);
        assertGt(armed, disarmed, "the latch costs gas");

        uint160 priceBefore = _sqrtPrice();
        vm.prank(swapper);
        (ok,) = address(swapRouter).call{gas: disarmed + (armed - disarmed) / 2}(call);
        assertFalse(ok, "too little gas: reverts as a whole");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        assertEq(_positionLiquidity(id), liq, "position intact");
        assertEq(_sqrtPrice(), priceBefore, "price unchanged");
        assertEq(_escrow(), E, "escrow unchanged");

        vm.prank(swapper);
        (ok,) = address(swapRouter).call(call);
        assertTrue(ok, "with enough gas the swap succeeds");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "latched");
        assertEq(_escrow(), E, "the floor survives");
        _assertF1(id);
        uint256 hb = _erc20(base, holder);
        vm.prank(holder);
        (uint256 b,,) = hook.exerciseWithMinBase(id, type(uint128).max, uint128(E), 0, type(uint256).max, "");
        assertEq(b, E, "the whole floor");
        assertEq(_erc20(base, holder) - hb, E, "delivered");
        _assertF1(id);
    }

    // ------------------------------------------------------------------------------------------------
    // A token whose issuer pauses transfers
    // ------------------------------------------------------------------------------------------------
    // The stock tokens on Robinhood Chain have `pause()`; while it is on, every `transfer` and `transferFrom`
    // of that token reverts. The pause is modelled by making those two calls revert for everyone, PoolManager
    // included. The hook has no rule for a pause. These tests record what follows: nothing is lost or stuck
    // and every blocked call works again afterwards, but the clock keeps running, so a pause that lasts past
    // expiry costs the holder the stock side of the right.

    function _pause(Currency c) internal {
        address t = Currency.unwrap(c);
        vm.mockCallRevert(t, abi.encodeWithSelector(ERC20.transfer.selector), "paused");
        vm.mockCallRevert(t, abi.encodeWithSelector(ERC20.transferFrom.selector), "paused");
    }

    function _unpause() internal {
        vm.clearMockedCalls();
    }

    function _stateHash() internal view returns (bytes32) {
        return keccak256(
            abi.encode(
                hook.harnessSeries(id), _claims(base), _claims(quoteC), _erc20(base, holder), _erc20(quoteC, holder)
            )
        );
    }

    function _exerciseAll() internal returns (bool ok) {
        vm.prank(holder);
        (ok,) = address(hook).call(
            abi.encodeCall(hook.exerciseWithMinBase, (id, type(uint128).max, 0, 0, type(uint256).max, ""))
        );
    }

    /// A pause after the knock-out that ends before expiry: the floor exercise reverts while it lasts, changes
    /// nothing, and delivers the whole floor afterwards.
    function test_P_pauseAfterTheLatch_endsBeforeExpiry_theFloorIsDeliveredAfterwards() public {
        _sell();
        KO memory k = _knockOut();
        _pause(base);
        bytes32 before = _stateHash();
        assertFalse(_exerciseAll(), "the stock cannot move: exercise reverts");
        assertEq(_stateHash(), before, "nothing changed");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "still knocked out");
        _assertF1(id);

        vm.warp(expiry - 1);
        _unpause();
        LE memory l = _floorExerciseChecked(holder, k, type(uint128).max);
        assertEq(l.bought, E, "exactly the floor, one second before expiry");
        _redeemExpect(lpA, liqA, l.lpBase, l.lpQuote);
        _redeemExpect(lpB, liqB, l.lpBase, l.lpQuote);
        _assertF1(id);
    }

    /// A pause after the knock-out that lasts past expiry: the holder can no longer buy the floor. The cash
    /// claim is paid in the quote token and works during the pause. The LPs cannot redeem until the pause
    /// ends, then receive the floor.
    function test_P_pauseAfterTheLatch_lastsPastExpiry_theHolderKeepsTheCashAndLosesTheFloor() public {
        _sell();
        KO memory k = _knockOut();
        _pause(base);
        vm.warp(expiry);
        uint256 hb = _erc20(base, holder);
        uint256 hq = _erc20(quoteC, holder);

        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");

        vm.prank(holder);
        assertEq(hook.claim(id), k.claimFunded, "the cash claim pays during the pause");
        assertEq(_erc20(quoteC, holder) - hq, k.claimFunded, "cash received");
        assertEq(_erc20(base, holder), hb, "no stock");
        assertEq(_escrow(), 0, "the floor went to the LPs");

        bytes32 before = _stateHash();
        vm.prank(lpA);
        (bool ok,) = address(hook).call(abi.encodeCall(hook.redeem, (id)));
        assertFalse(ok, "the LPs' stock cannot move either");
        assertEq(_stateHash(), before, "nothing changed");
        _assertF1(id);

        vm.warp(expiry + 30 days);
        _unpause();
        uint256 lpQuote = k.y + k.feeQuote - k.claimFunded;
        _redeemExpect(lpA, liqA, k.feeBase + E, lpQuote);
        _redeemExpect(lpB, liqB, k.feeBase + E, lpQuote);
        _assertF1(id);
        RangeCallHook.Series memory s = _series();
        assertLt(s.unpaidBase, 2, "all stock paid out, less pro-rata rounding (under one unit per LP)");
        assertLt(s.unpaidQuote, 4, "all cash paid out, less pro-rata rounding (two rounded shares per LP)");
    }

    /// A pause while the series is live: nobody can buy the stock from the pool, so the price cannot cross
    /// the cap and there is no knock-out. The holder cannot exercise. If the pause lasts past expiry the
    /// series lapses: `close` needs no token transfer and works during the pause, and the LPs take the range
    /// and the floor back once the pause ends.
    function test_P_pauseWhileLive_lastsPastExpiry_noKnockOut_theSeriesLapses() public {
        _sell();
        _swapToDocTick(400);
        _pause(base);
        bytes32 before = _stateHash();

        vm.prank(swapper);
        (bool ok,) = address(swapRouter).call(
            abi.encodeCall(
                swapRouter.swap,
                (
                    key,
                    SwapParams(_upIsZeroForOne(), -1e36, TickMath.getSqrtPriceAtTick(_poolTick(800))),
                    PoolSwapTest.TestSettings(false, false),
                    ""
                )
            )
        );
        assertFalse(ok, "a swap that buys the stock reverts");
        assertFalse(_exerciseAll(), "the live exercise reverts");
        assertEq(_stateHash(), before, "nothing changed");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");

        vm.warp(expiry);
        (uint256 x, uint256 y) = _principal(lo, hi, liq);
        (uint256 fb, uint256 fq) = _pendingFees(id);
        uint256 hb = _erc20(base, holder);
        hook.close(id);
        assertEq(uint8(_series().status), uint8(IRangeCall.Status.Expired), "lapsed during the pause");
        assertEq(hook.balanceOf(holder, id), 0, "right burned");
        vm.prank(lpA);
        (ok,) = address(hook).call(abi.encodeCall(hook.redeem, (id)));
        assertFalse(ok, "redeem waits for the pause to end");

        _unpause();
        _redeemExpect(lpA, liqA, x + fb + E, y + fq);
        _redeemExpect(lpB, liqB, x + fb + E, y + fq);
        assertEq(_erc20(base, holder), hb, "the holder got no stock");
        _assertF1(id);
    }

    /// The quote token paused after the knock-out (USDG has an issuer too): the exercise and the cash claim
    /// both revert, change nothing, and work once the pause ends.
    function test_P_quotePausedAfterTheLatch_exerciseAndClaimWait() public {
        _sell();
        KO memory k = _knockOut();
        _pause(quoteC);
        bytes32 before = _stateHash();
        assertFalse(_exerciseAll(), "the strike cannot be paid");
        vm.prank(holder);
        (bool ok,) = address(hook).call(abi.encodeCall(hook.claim, (id)));
        assertFalse(ok, "the cash claim cannot be paid");
        assertEq(_stateHash(), before, "nothing changed");
        _unpause();
        LE memory l = _floorExerciseChecked(holder, k, type(uint128).max);
        assertEq(l.bought, E, "exactly the floor");
        _assertF1(id);
    }

    // ------------------------------------------------------------------------------------------------
    // The curator's record on chain (RangeCallRecord)
    // ------------------------------------------------------------------------------------------------
    // The hook stores no record. `RangeCallRecord` reads each finished series from the hook's own storage and
    // adds it up once. These tests check it against `_tally`, which rebuilds the same record from events.

    function _assertRecord(RangeCallRecord.Record memory r, Tally memory t) internal {
        assertEq(r.sold, t.sold, "sold");
        assertEq(r.unsold, t.unsold, "unsold");
        assertEq(r.exercised, t.exercised, "exercised");
        assertEq(r.knockedOut, t.knockedOut, "knockedOut");
        assertEq(r.lapsed, t.lapsed, "lapsed");
        assertEq(r.cumNotionalQuote, t.cumNotionalQuote, "cumNotionalQuote");
        assertEq(r.cumPremium, t.cumPremium, "cumPremium");
        assertEq(r.cumClaimFunded, t.cumClaimFunded, "cumClaimFunded");
        assertEq(r.cumBaseBought, t.cumBaseBought, "cumBaseBought");
        assertEq(r.cumStrikePaid, t.cumStrikePaid, "cumStrikePaid");
        assertEq(r.cumVsPlain, t.cumVsPlain, "cumVsPlain");
    }

    /// A knock-out is not final while the floor is pending. After the holder buys part of the floor it counts
    /// once, as a knock-out, and equals the record rebuilt from events.
    function test_R_knockOutThenPartialFloor_countsOnceAfterTheFloorSettles() public {
        vm.recordLogs();
        RangeCallRecord rec = new RangeCallRecord();
        vm.expectRevert(RangeCallRecord.NotFinal.selector);
        rec.count(hook, id);
        _sell();
        vm.expectRevert(RangeCallRecord.NotFinal.selector);
        rec.count(hook, id);
        KO memory k = _knockOut();
        assertFalse(rec.isFinal(hook, id), "the holder may still buy the floor");
        vm.expectRevert(RangeCallRecord.NotFinal.selector);
        rec.count(hook, id);
        LE memory l = _floorExerciseChecked(holder, k, E / 3);
        vm.prank(stranger);
        rec.count(hook, id);
        RangeCallRecord.Record memory r = rec.record(hook);
        _assertRecord(r, _tally(address(hook), vm.getRecordedLogs()));
        assertEq(r.sold, 1, "one sold");
        assertEq(r.knockedOut, 1, "as a knock-out");
        assertEq(r.cumBaseBought, l.bought, "the floor bought");
        assertEq(r.cumClaimFunded, k.claimFunded, "the claim");
        vm.expectRevert(RangeCallRecord.AlreadyCounted.selector);
        rec.count(hook, id);
    }

    /// A knock-out whose floor is never bought becomes final at expiry, with no base sold.
    function test_R_knockOutFloorNeverBought_finalAtExpiry() public {
        vm.recordLogs();
        RangeCallRecord rec = new RangeCallRecord();
        _sell();
        KO memory k = _knockOut();
        vm.warp(expiry - 1);
        assertFalse(rec.isFinal(hook, id), "one second before expiry");
        vm.warp(expiry);
        assertTrue(rec.isFinal(hook, id), "at expiry");
        rec.count(hook, id);
        RangeCallRecord.Record memory r = rec.record(hook);
        _assertRecord(r, _tally(address(hook), vm.getRecordedLogs()));
        assertEq(r.cumBaseBought, 0, "no base sold");
        assertEq(r.cumVsPlain, int256(premium) - int256(k.claimFunded), "premium less the claim");
        vm.prank(holder);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.KnockedOut));
        hook.exerciseWithMinBase(id, type(uint128).max, 0, 0, type(uint256).max, "");
    }

    /// Two series on one hook, a lapse and then a live exercise: `countMany` adds both, skips an id that does
    /// not exist, and the totals equal the record rebuilt from events.
    function test_R_twoSeriesOnOneHook_lapseThenLiveExercise_addUp() public {
        vm.recordLogs();
        RangeCallRecord rec = new RangeCallRecord();
        _sell();
        uint256 p1 = premium;
        vm.warp(expiry);
        vm.expectRevert(RangeCallRecord.NotFinal.selector);
        rec.count(hook, id);
        hook.close(id);
        uint256 id1 = id;

        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        _sell();
        _liveExercise(type(uint128).max);

        // Counting only the later series leaves a gap, and the record says so.
        uint256 snap = vm.snapshotState();
        rec.count(hook, id);
        (uint256 upTo, bool complete) = rec.completeUpTo(hook);
        assertEq(upTo, id, "highest counted id");
        assertFalse(complete, "the earlier series is missing");
        vm.revertToState(snap);

        uint256[] memory ids = new uint256[](3);
        (ids[0], ids[1], ids[2]) = (id1, id, 999);
        assertEq(rec.countMany(hook, ids), 2, "two added");
        (upTo, complete) = rec.completeUpTo(hook);
        assertEq(upTo, id, "up to the second series");
        assertTrue(complete, "every series up to it is counted");
        assertEq(rec.countMany(hook, ids), 0, "none twice");
        RangeCallRecord.Record memory r = rec.record(hook);
        _assertRecord(r, _tally(address(hook), vm.getRecordedLogs()));
        assertEq(r.sold, 2, "two sold");
        assertEq(r.lapsed, 1, "one lapsed");
        assertEq(r.exercised, 1, "one exercised");
        assertEq(r.cumPremium, p1 + premium, "both premiums");
        assertEq(r.exercised + r.knockedOut + r.lapsed, r.sold, "each sold series counts once");
    }

    /// `cumVsPlain` is an estimate at the closing spot price, and the sender of the closing swap can move it:
    /// the same series, knocked out by a swap that ends farther above the cap, records a lower figure although
    /// the LPs receive exactly the same base and quote. The price-free sums are equal.
    function test_R_vsPlain_isASpotEstimate_aFartherKnockOutSwapLowersIt() public {
        RangeCallRecord rec = new RangeCallRecord();
        _sell();
        uint256 snap = vm.snapshotState();
        KO memory k = _knockOutTo(700);
        _floorExerciseChecked(holder, k, type(uint128).max);
        rec.count(hook, id);
        RangeCallRecord.Record memory near = rec.record(hook);
        RangeCallHook.Series memory sNear = _series();
        vm.revertToState(snap);

        k = _knockOutTo(5000);
        _floorExerciseChecked(holder, k, type(uint128).max);
        rec.count(hook, id);
        RangeCallRecord.Record memory far = rec.record(hook);
        RangeCallHook.Series memory sFar = _series();

        assertLt(far.cumVsPlain, near.cumVsPlain, "a farther overshoot lowers the estimate");
        assertEq(sFar.lpBase, sNear.lpBase, "the LPs' base is the same");
        assertEq(sFar.lpQuote, sNear.lpQuote, "the LPs' quote is the same");
        assertEq(far.cumPremium, near.cumPremium, "premium");
        assertEq(far.cumClaimFunded, near.cumClaimFunded, "claim");
        assertEq(far.cumBaseBought, near.cumBaseBought, "base sold");
        assertEq(far.cumStrikePaid, near.cumStrikePaid, "strike paid");
    }

    /// An unsold series counts as unsold and adds no premium.
    function test_R_unsold_countsWithoutPremium() public {
        vm.recordLogs();
        RangeCallRecord rec = new RangeCallRecord();
        _depositAB();
        vm.warp(end);
        hook.close(id);
        rec.count(hook, id);
        RangeCallRecord.Record memory r = rec.record(hook);
        _assertRecord(r, _tally(address(hook), vm.getRecordedLogs()));
        assertEq(r.unsold, 1, "unsold");
        assertEq(r.sold, 0, "not sold");
        assertEq(r.cumVsPlain, 0, "nothing earned or lost against a plain range");
    }
}

contract RangeCallFloorBase0Test is RangeCallFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallFloorBase1Test is RangeCallFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
