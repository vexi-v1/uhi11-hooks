// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {RangeCallMockBuyer, RangeCallMockVenue} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";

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

/// @notice The floor (`floorBps`): a share of the inventory that the sale moves out of the range and the hook
///         then holds as ERC-6909 claims where swaps cannot reach it. Until the right is sold every deposited
///         token is in the range and there is no floor. Before the knock-out the holder buys range and floor
///         at K1; after a knock-out inside a third party's swap the right still buys the floor at K1 (plus the
///         cash claim) until expiry; `claim`, a lapse and `redeem` after expiry hand the floor to the LPs.
///         Every expected amount is derived from the formulas of the plan with v4-core math, never read
///         back from the hook. Real PoolManager, background option A, both token orders, `floorBps = 2500`.
abstract contract RangeCallFloorTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    uint16 internal constant FLOOR = 2500;
    uint256 internal constant BPS = 10_000;

    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    /// @dev Model: all LP shares (`tot`), the liquidity the sale moves out of the range (`flLiq`) and the
    ///      liquidity it leaves there (`liq = tot - flLiq`). lpA holds `liqA` shares and lpB `liqB`.
    uint128 internal tot;
    uint128 internal flLiq;
    uint128 internal liq;
    uint128 internal liqA;
    uint128 internal liqB;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;
    uint256 internal premium;
    /// @dev Floor of the hook in use, for the model.
    uint16 internal fl;
    /// @dev Model: the floor the sale takes out of the range, `baseOf(flLiq)`. The escrow is 0 before it.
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


    function floorBps() internal view virtual override returns (uint16) {
        return FLOOR;
    }

    /// Background option A and the default series [200, 690], open, with no deposit yet.
    function setUp() public virtual override {
        super.setUp();
        fl = FLOOR;
        (lo, hi) = _range(STRIKE, CAP);
        // Deposits of 1,250 base: the sale leaves 1,000 in the range and moves 250 out as the floor.
        uint128 l0 = _liquidityFor(lo, hi, 1000e18);
        _setTotal(uint128(uint256(l0) * (BPS + FLOOR) / BPS));
        _addBackground(key, 20 * l0);
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Liquidity a sale moves out of a series of `total` shares: `floor(total * floorBps / (10_000 +
    ///      floorBps))`, so the floor is `floorBps` of what stays in the range.
    function _floorLiquidity(uint128 total) internal view returns (uint128) {
        return uint128(uint256(total) * fl / (BPS + fl));
    }

    /// @dev Sets the model for `total` shares under the floor in use: 3/4 to lpA, 1/4 to lpB.
    function _setTotal(uint128 total) internal {
        tot = total;
        flLiq = _floorLiquidity(total);
        liq = total - flLiq;
        liqA = total / 4 * 3;
        liqB = total - liqA;
        E = _baseOut(lo, hi, flLiq);
    }

    function _series() internal view returns (RangeCallHook.Series memory) {
        return hook.harnessSeries(id);
    }

    function _escrow() internal view returns (uint256) {
        return hook.harnessSeries(id).escrow;
    }

    /// @dev lpA deposits 3/4 and lpB 1/4 of `tot`. All of it goes into the range; nothing is escrowed.
    function _depositAB() internal {
        _deposit(lpA, id, liqA);
        _deposit(lpB, id, liqB);
        assertEq(_escrow(), 0, "no floor before the sale");
        assertEq(_positionLiquidity(id), tot, "every deposited token is in the range");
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

    /// @dev Makes `h` (floor `f`) the hook the helpers act on; the model keeps its total under the new floor.
    function _use(RangeCallHookHarness h, uint16 f) internal {
        hook = h;
        key = h.poolKey();
        poolId = key.toId();
        fl = f;
        _setTotal(tot);
    }

    /// @dev A fresh hook with floor `f` and its own pool: same background, the default series open.
    function _freshHook(uint160 slot, uint16 f) internal {
        _use(_deployFloor(slot, f, MIN_LOT), f);
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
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

    /// @dev `redeem` by `lp` pays `floor(pot * shares / tot)` of each pot, plus its premium share. The
    ///      denominator is every share, including the liquidity the sale moved out as the floor.
    function _redeemExpect(address lp, uint128 shares, uint256 lpBase, uint256 lpQuote) internal {
        uint256 b0_ = _erc20(base, lp);
        uint256 q0 = _erc20(quoteC, lp);
        uint256 eb = FullMath.mulDiv(lpBase, shares, tot);
        uint256 eq = FullMath.mulDiv(lpQuote, shares, tot) + FullMath.mulDiv(premium, shares, tot);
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

    function _depositStep(address lp, uint128 l, uint128 total) internal returns (uint128) {
        _prepareLp(lp);
        uint256 rangeIn = _baseIn(lo, hi, l);
        uint256 before = _erc20(base, lp);
        vm.prank(lp);
        uint256 paid = hook.deposit(id, l, rangeIn);
        assertEq(paid, rangeIn, "deposit returns the range amount");
        assertEq(before - _erc20(base, lp), rangeIn, "LP paid the range amount and nothing on top");
        total += l;
        assertEq(_escrow(), 0, "no escrow before the sale");
        assertEq(_series().floorLiquidity, 0, "no floor liquidity before the sale");
        assertEq(_positionLiquidity(id), total, "all of it is in the pool");
        assertEq(_claims(base), 0, "the hook holds no base claims");
        return total;
    }

    function _withdrawStep(address lp, uint128 l, uint128 total) internal returns (uint128) {
        uint256 rangeOut = _baseOut(lo, hi, l);
        uint256 before = _erc20(base, lp);
        vm.prank(lp);
        uint256 out = hook.withdraw(id, l);
        assertEq(out, rangeOut, "withdraw returns the range amount");
        assertEq(_erc20(base, lp) - before, rangeOut, "LP received the range amount");
        total -= l;
        assertEq(_escrow(), 0, "no escrow before the sale");
        assertEq(_positionLiquidity(id), total, "position liquidity");
        assertEq(_claims(base), 0, "the hook holds no base claims");
        return total;
    }

    function _runOrder(uint8[3] memory o) internal {
        address[3] memory who = [lpA, lpB, lpC];
        uint128[3] memory l = [liq / 2 + 7, liq / 3, uint128(1_000_003)];
        uint128 total;
        for (uint256 i; i < 3; ++i) {
            total = _depositStep(who[o[i]], l[o[i]], total);
        }
        uint128 half = l[o[0]] / 2;
        total = _withdrawStep(who[o[0]], half, total);
        for (uint256 i; i < 3; ++i) {
            total = _withdrawStep(who[o[i]], i == 0 ? l[o[0]] - half : l[o[i]], total);
        }
        assertEq(total, 0, "everyone left");
        assertEq(_series().liquidity, 0, "series empty");
        assertEq(_claims(base), 0, "no base claims left");
    }

    /// Three LPs deposit and withdraw in every order on a hook with a floor: each deposit pulls exactly the
    /// range amount, each withdrawal pays exactly the range amount, everything deposited is in the pool, and
    /// the hook escrows nothing and holds no base claims before the sale.
    function test_F_depositWithdraw_threeLpsInEveryOrder_nothingEscrowedBeforeTheSale() public {
        uint8[3][6] memory perms =
            [[uint8(0), 1, 2], [uint8(0), 2, 1], [uint8(1), 0, 2], [uint8(1), 2, 0], [uint8(2), 0, 1], [uint8(2), 1, 0]];
        for (uint256 p; p < 6; ++p) {
            uint256 snap = vm.snapshotState();
            _runOrder(perms[p]);
            vm.revertToState(snap);
        }
    }

    /// `maxBaseIn` one wei below the range amount reverts with `BaseInAboveMax` and changes nothing; exactly
    /// the range amount succeeds: a hook with a floor asks the LP for nothing on top.
    function test_F_deposit_maxBaseInIsTheRangeAmount_oneWeiShortReverts() public {
        _prepareLp(lpA);
        uint256 rangeIn = _baseIn(lo, hi, liqA);
        uint256 bal = _erc20(base, lpA);
        vm.prank(lpA);
        vm.expectRevert(IRangeCall.BaseInAboveMax.selector);
        hook.deposit(id, liqA, rangeIn - 1);
        assertEq(_erc20(base, lpA), bal, "LP balance unchanged");
        assertEq(_series().liquidity, 0, "series liquidity unchanged");
        assertEq(_positionLiquidity(id), 0, "position unchanged");
        (uint128 shares,) = hook.sharesOf(id, lpA);
        assertEq(shares, 0, "no shares");
        vm.prank(lpA);
        assertEq(hook.deposit(id, liqA, rangeIn), rangeIn, "exact bound succeeds");
        assertEq(bal - _erc20(base, lpA), rangeIn, "LP paid the range amount");
        assertEq(_escrow(), 0, "nothing escrowed");
        assertEq(_claims(base), 0, "no claims");
        assertEq(_positionLiquidity(id), liqA, "all of it in the pool");
    }

    /// An allowance one wei below the range amount makes the deposit revert with no state change; exactly
    /// the range amount succeeds and is used up.
    function test_F_deposit_allowanceIsTheRangeAmount() public {
        MockERC20 token = MockERC20(Currency.unwrap(base));
        token.mint(lpC, 1e36);
        uint256 rangeIn = _baseIn(lo, hi, liqA);
        uint256 bal = _erc20(base, lpC);
        uint256 pm = _erc20(base, address(manager));
        vm.prank(lpC);
        token.approve(address(hook), rangeIn - 1);
        vm.prank(lpC);
        vm.expectRevert(bytes("TRANSFER_FROM_FAILED"));
        hook.deposit(id, liqA, type(uint256).max);
        assertEq(_erc20(base, lpC), bal, "LP balance unchanged");
        assertEq(_erc20(base, address(manager)), pm, "PoolManager balance unchanged");
        assertEq(_positionLiquidity(id), 0, "position unchanged");
        (uint128 shares,) = hook.sharesOf(id, lpC);
        assertEq(shares, 0, "no shares");
        vm.prank(lpC);
        token.approve(address(hook), rangeIn);
        vm.prank(lpC);
        assertEq(hook.deposit(id, liqA, type(uint256).max), rangeIn, "exact allowance succeeds");
        assertEq(token.allowance(lpC, address(hook)), 0, "allowance used up");
        assertEq(_escrow(), 0, "nothing escrowed");
    }

    // ------------------------------------------------------------------------------------------------
    // The sale moves the floor out of the range
    // ------------------------------------------------------------------------------------------------

    /// The sale itself takes the floor out of the range. Before `bid` all 1,250 base are in the pool and the
    /// hook escrows nothing. After it the position holds `tot - flLiq`, the hook holds exactly
    /// `baseOf(flLiq)` as claims for the holder, the LP shares are unchanged, and the bidder paid the premium
    /// and no base. The base never leaves the PoolManager.
    function test_F_sale_movesTheFloorOutOfTheRange() public {
        _depositAB();
        assertGt(flLiq, 0, "a real floor");
        assertEq(_claims(base), 0, "no base claims before the sale");
        uint256 pmBase = _erc20(base, address(manager));
        uint256 lpABase = _erc20(base, lpA);
        vm.warp(start + 30 minutes);
        assertEq(_positionLiquidity(id), tot, "untouched until the bid");
        _prepareBidder(bidder);
        uint256 bidderBase = _erc20(base, bidder);
        uint256 bidderQuote = _erc20(quoteC, bidder);
        vm.prank(bidder);
        premium = hook.bid(id, type(uint256).max, holder);

        RangeCallHook.Series memory s = _series();
        assertEq(_positionLiquidity(id), liq, "the floor's liquidity left the range");
        assertEq(s.floorLiquidity, flLiq, "floorLiquidity");
        assertEq(s.liquidity, tot, "the LP shares are unchanged");
        assertEq(s.escrow, E, "escrow == baseOf(floorLiquidity)");
        assertEq(s.base0, _baseOut(lo, hi, liq), "base0 is what stays in the range");
        assertEq(s.notionalQuote, _strikeQuote(lo, hi, s.base0), "notional of the range lot");
        // The split never creates base: range lot + floor is the deposit, less at most one wei of rounding.
        uint256 whole = _baseOut(lo, hi, tot);
        assertLe(s.base0 + E, whole, "the split creates no base");
        assertLe(whole - (s.base0 + E), 1, "and loses at most one wei");
        // 2,500 bps: the floor is a quarter of what stays, a fifth of what was deposited.
        assertApproxEqAbs(E, s.base0 / 4, 1e6, "floor == 25% of the range lot");
        assertApproxEqAbs(E, whole / 5, 1e6, "floor == 20% of the deposit");
        assertEq(_claims(base), E, "F1: the floor is held as claims");
        assertEq(_erc20(base, address(manager)), pmBase, "the base stays in the PoolManager");
        assertEq(_erc20(base, bidder), bidderBase, "the bidder moved no base");
        assertEq(bidderQuote - _erc20(quoteC, bidder), premium, "the bidder paid the premium");
        assertEq(_erc20(base, lpA), lpABase, "the LPs paid nothing more");
        assertEq(hook.balanceOf(holder, id), 1, "right minted");
        _assertF1(id);
    }

    /// A bidder who cannot pay gets nothing and moves nothing: the bid reverts as a whole, the floor stays in
    /// the range and the series can still be sold.
    function test_F_sale_unpaidPremium_leavesTheFloorInTheRange() public {
        _depositAB();
        vm.warp(start + 30 minutes);
        vm.prank(stranger);
        vm.expectRevert(bytes("TRANSFER_FROM_FAILED"));
        hook.bid(id, type(uint256).max, stranger);
        assertEq(_positionLiquidity(id), tot, "position whole");
        assertEq(_escrow(), 0, "no escrow");
        assertEq(_series().floorLiquidity, 0, "no floor liquidity");
        assertEq(hook.balanceOf(stranger, id), 0, "no right");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Auction), "still in auction");
        premium = _bid(bidder, id, holder);
        assertEq(_escrow(), E, "a paying bidder moves the floor");
    }

    /// A swap that enters the range before the sale ends the auction: every deposited token was on offer to
    /// it, no floor is ever taken out, and `bid` reverts.
    function test_F_sale_rangeEnteredFirst_noFloorIsTakenOut() public {
        _depositAB();
        vm.warp(start + 30 minutes);
        _swapToDocTick(400);
        (uint256 x,) = _principal(lo, hi, tot);
        assertLt(x, _baseOut(lo, hi, tot), "the swap bought from the whole deposit");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.AuctionVoid.selector);
        hook.bid(id, type(uint256).max, holder);
        assertEq(_positionLiquidity(id), tot, "position whole");
        assertEq(_escrow(), 0, "no escrow");
        assertEq(_series().floorLiquidity, 0, "no floor liquidity");
    }

    /// The removal must return exactly the floor's base and nothing else. With the pool price inside the
    /// range a removal returns quote too, and the sale's unlock reverts with `UnexpectedDelta`, premium
    /// included; `bid` cannot reach that state (stale rule), so the harness forces it with a funded bidder.
    function test_F_sale_removalThatIsNotAllBase_revertsWhole() public {
        _depositAB();
        _swapToDocTick(400);
        _prepareBidder(bidder);
        uint256 quoteBefore = quoteC.balanceOf(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.UnexpectedDelta.selector);
        hook.harnessSale(id, 5e18);
        assertEq(quoteC.balanceOf(bidder), quoteBefore, "no premium taken");
        assertEq(_claims(quoteC), 0, "no premium held");
        assertEq(_positionLiquidity(id), tot, "position whole");
        assertEq(_escrow(), 0, "no escrow");
    }

    /// Fees on the position stop the sale too. After a swap into the range and back out the position is
    /// all base again but has fees to collect, so the sale's unlock reverts with `UnexpectedDelta`; `bid`
    /// voids that auction before it gets there (stale rule).
    function test_F_sale_feesOnThePosition_revertsWhole() public {
        _depositAB();
        vm.warp(start + 30 minutes);
        _swapToDocTick(400);
        _swapToDocTick(0);
        (uint256 x, uint256 y) = _principal(lo, hi, tot);
        assertEq(x, _baseOut(lo, hi, tot), "all base again");
        assertEq(y, 0, "no quote in the range");
        (uint256 feeBase, uint256 feeQuote) = _pendingFees(id);
        assertGt(feeBase + feeQuote, 0, "fees to collect");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.UnexpectedDelta.selector);
        hook.harnessSale(id, 5e18);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.AuctionVoid.selector);
        hook.bid(id, type(uint256).max, holder);
        assertEq(_positionLiquidity(id), tot, "position whole");
        assertEq(_escrow(), 0, "no escrow");
    }

    /// `maxBase` caps the whole deposit, the floor share included: a series holding the largest liquidity
    /// whose base fits takes not one unit more, although the range the sale would leave is well under it.
    function test_F_maxBase_capsTheWholeDeposit() public {
        uint128 room = _liquidityFor(lo, hi, MAX_BASE);
        while (_baseOut(lo, hi, room + 1) <= MAX_BASE) ++room;
        assertLt(_baseOut(lo, hi, room + 1 - _floorLiquidity(room + 1)), MAX_BASE, "the range alone would fit");
        _deposit(lpA, id, room);
        _prepareLp(lpB);
        vm.prank(lpB);
        vm.expectRevert(IRangeCall.LotTooLarge.selector);
        hook.deposit(id, 1, type(uint256).max);
        assertEq(_positionLiquidity(id), room, "position unchanged");
    }

    /// `quote` in the auction prices the floor in: its price is what a bid in the same block pays, and the
    /// base the holder can buy and the strike for all of it are the same before and after the sale.
    function test_F_quote_auctionPriceAndAmounts_matchTheSale() public {
        _depositAB();
        vm.warp(start + 30 minutes);
        (uint256 price,, uint256 baseBefore, uint256 strikeBefore,) = hook.quote(id);
        premium = _bid(bidder, id, holder);
        assertEq(price, premium, "the quoted price is the price paid");
        assertEq(baseBefore, _baseOut(lo, hi, liq) + E, "range the sale leaves plus the floor");
        (,, uint256 baseAfter, uint256 strikeAfter,) = hook.quote(id);
        assertEq(baseAfter, baseBefore, "base for the holder, unchanged by the sale");
        assertEq(strikeAfter, strikeBefore, "strike for all of it, unchanged by the sale");
    }

    /// With `floorBps = 0` the sale makes no liquidity call: the position, the claims and the shares are
    /// what they were before it.
    function test_F_sale_floorZero_leavesThePositionAlone() public {
        _freshHook(2, 0);
        _depositAB();
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        RangeCallHook.Series memory s = _series();
        assertEq(_positionLiquidity(id), tot, "position whole");
        assertEq(s.floorLiquidity, 0, "no floor liquidity");
        assertEq(s.escrow, 0, "no escrow");
        assertEq(s.base0, _baseOut(lo, hi, tot), "the lot is the whole deposit");
        assertEq(_claims(base), 0, "no base claims");
    }

    // ------------------------------------------------------------------------------------------------
    // Auction
    // ------------------------------------------------------------------------------------------------

    /// The auction prices range + floor: `auctionBounds(notional + strikeQuote(e), capQuote(base0 + e))`, at
    /// start, half time and `end - 1`, where `e` is the floor the sale is about to move out. `base0`,
    /// `notionalQuote` and `Sold` are the range the sale leaves; the escrow is the floor from then on.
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
            assertEq(s.escrow, E, "the sale escrowed the floor it priced");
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

    /// The minimum lot is the range the sale would leave: a deposit worth more than `minLotQuote` whose
    /// range part is just below it is void, and `bid` reverts with `LotTooSmall`.
    function test_F_minimumLot_isTheRangeTheSaleLeaves() public {
        uint256 perToken = _strikeQuote(lo, hi, 1e18);
        uint128 l = _liquidityFor(lo, hi, FullMath.mulDiv(MIN_LOT, 1e18, perToken) * 99 / 100);
        _setTotal(uint128(uint256(l) * (BPS + FLOOR) / BPS));
        _deposit(lpA, id, tot);
        uint256 notional = _strikeQuote(lo, hi, _baseOut(lo, hi, liq));
        assertLt(notional, MIN_LOT, "range lot below the minimum");
        assertGt(_strikeQuote(lo, hi, _baseOut(lo, hi, tot)), MIN_LOT, "the whole deposit is above it");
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

    /// Unsold at `auctionEnd`: no floor was ever taken out, so the LPs get the whole position back, within
    /// rounding of what they paid.
    function test_F_unsold_everyTokenComesBackFromTheRange() public {
        _depositAB();
        uint256 paidA = _baseIn(lo, hi, liqA);
        uint256 paidB = _baseIn(lo, hi, liqB);
        vm.warp(end);
        hook.close(id);
        uint256 lpBase = _baseOut(lo, hi, tot);
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Unsold), "Unsold");
        assertEq(s.lpBase, lpBase, "lpBase == baseOf(all shares)");
        assertEq(s.lpQuote, 0, "no quote");
        assertEq(s.escrow, 0, "no floor");
        assertEq(s.floorLiquidity, 0, "no floor liquidity");
        assertEq(_positionLiquidity(id), 0, "position removed");
        _assertF1(id);
        uint256 a0 = _erc20(base, lpA);
        _redeemExpect(lpA, liqA, lpBase, 0);
        assertApproxEqAbs(_erc20(base, lpA) - a0, paidA, 3, "A gets back what it paid");
        uint256 b0_ = _erc20(base, lpB);
        _redeemExpect(lpB, liqB, lpBase, 0);
        assertApproxEqAbs(_erc20(base, lpB) - b0_, paidB, 3, "B gets back what it paid");
        _assertF1(id);
    }

    /// Void (the range was entered before the sale): every deposited token was in the range, so the swap
    /// traded against all of it; `close` gives the LPs `x + feeBase` and `y + feeQuote` of the whole position.
    function test_F_void_theWholeDepositTraded() public {
        _depositAB();
        _swapToDocTick(400);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Void), "void");
        (uint256 x, uint256 y) = _principal(lo, hi, tot);
        (uint256 fb, uint256 fq) = _pendingFees(id);
        hook.close(id);
        RangeCallHook.Series memory s = _series();
        assertEq(uint8(s.status), uint8(IRangeCall.Status.Unsold), "Unsold");
        assertEq(s.lpBase, x + fb, "lpBase == x + feeBase of the whole position");
        assertEq(s.lpQuote, y + fq, "lpQuote");
        assertEq(s.escrow, 0, "no floor");
        assertEq(s.floorLiquidity, 0, "no floor liquidity");
        _assertF1(id);
        _redeemExpect(lpA, liqA, x + fb, y + fq);
        _redeemExpect(lpB, liqB, x + fb, y + fq);
        _assertF1(id);
    }

    /// The knock-out swap returns the same `BalanceDelta` and final price as a twin hook with `floorBps = 0`
    /// and the same live liquidity; both knock out with the same claim; the floor stays in escrow.
    function test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin() public {
        _depositAB();
        hook.harnessGoLive(id);
        uint256 floorE = E;
        assertEq(_positionLiquidity(id), liq, "the floor hook's live liquidity");
        RangeCallHookHarness floorHook = hook;
        PoolKey memory floorKey = key;
        uint256 floorId = id;
        // The twin's whole deposit is what the floor hook left in the range.
        uint128 live = liq;
        _freshHook(2, 0);
        _setTotal(live);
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
        bytes memory args =
            abi.encode(manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, MIN_LOT, uint16(10_001));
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
        // The sale halves the deposit: a range lot just above the minimum and a floor of the same size.
        _setTotal(2 * _minLotLiquidity());
        liqA = tot;
        liqB = 0;
        (start, end, expiry) = _schedule();
        vm.prank(curator);
        id = hook.openSeries(lo, hi, start, end, expiry, RESERVE_BPS, MAX_BASE);
        assertEq(flLiq, liq, "half of the liquidity is the floor");
        assertEq(E, _baseOut(lo, hi, liq), "the floor equals the range");
        _deposit(lpA, id, tot);
        assertEq(_escrow(), 0, "no escrow before the sale");
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        assertEq(_escrow(), E, "escrow");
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
            swapRouter.swap,
            (key, SwapParams(!b0, -1e30, _upLimit(1300)), PoolSwapTest.TestSettings(false, false), "")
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
