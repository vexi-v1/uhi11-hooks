// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice N1 (I8-I10) and the minimum lot at the floor (I7): a hook deployed with
///         `minLotQuote = MIN_LOT_QUOTE_FLOOR` over its own pair of tokens (an 18-decimal base and a quote of
///         `_quoteDecimals()` decimals) at a pool price that makes one base token worth about one quote token.
///         A full life cycle (deposit, sale, full purchase, redemption) and a lot whose notional is exactly
///         the floor, sold and knocked out; every amount `assertEq` against v4-core math.
abstract contract RangeCallDecimalsTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;

    uint256 internal constant FLOOR = 1e6;
    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");
    /// @dev Document tick of the initial price, a multiple of the tick spacing.
    int24 internal t0;
    uint128 internal liq;
    uint256 internal sid;
    int24 internal lo;
    int24 internal hi;

    /// @dev Decimals of the quote token.
    function _quoteDecimals() internal pure virtual returns (uint8);

    /// Deploys the two tokens at fixed addresses (their order sets the token order of the suite), the hook
    /// with `minLotQuote = MIN_LOT_QUOTE_FLOOR` at the price where one base token is worth about one quote
    /// token, and background option A around that price.
    function setUp() public virtual override {
        super.setUp();
        // Document price in raw units: 10^quoteDecimals / 10^18; tick = log_1.0001 of it, rounded to spacing.
        t0 = _quoteDecimals() == 18 ? int24(0) : int24(-276_320);
        assertEq(_quoteDecimals() == 18 || _quoteDecimals() == 6, true, "6 or 18 decimals");
        address low = address(0x00000000000000000000000000000000000B0001);
        address high = address(0x00000000000000000000000000000000000B0002);
        (address baseAt, address quoteAt) = b0 ? (low, high) : (high, low);
        deployCodeTo("MockERC20.sol:MockERC20", abi.encode("Base", "BASE", uint8(18)), baseAt);
        deployCodeTo("MockERC20.sol:MockERC20", abi.encode("Quote", "QUOTE", _quoteDecimals()), quoteAt);
        currency0 = Currency.wrap(low);
        currency1 = Currency.wrap(high);
        base = Currency.wrap(baseAt);
        quoteC = Currency.wrap(quoteAt);
        assertEq(MockERC20(quoteAt).decimals(), _quoteDecimals(), "quote decimals");
        hook = RangeCallHookHarness(
            _deployHook(
                "RangeCallHookHarness.sol:RangeCallHookHarness",
                abi.encode(
                    manager,
                    currency0,
                    currency1,
                    FEE,
                    SPACING,
                    TickMath.getSqrtPriceAtTick(_poolTick(t0)),
                    b0,
                    curator,
                    hook.MIN_LOT_QUOTE_FLOOR(),
                    floorBps()
                ),
                HOOK_FLAGS,
                7
            )
        );
        key = hook.poolKey();
        poolId = key.toId();
        assertEq(hook.minLotQuote(), FLOOR, "minLotQuote at the floor");
        _fund(currency0, swapper, 1e40, address(swapRouter));
        _fund(currency1, swapper, 1e40, address(swapRouter));
        _fund(currency0, address(this), 1e40, address(modifyLiquidityRouter));
        _fund(currency1, address(this), 1e40, address(modifyLiquidityRouter));
        (int24 l, int24 h) = _range(t0 + STRIKE, t0 + CAP);
        liq = _liquidityFor(l, h, 1000e18);
        (int24 bl, int24 bh) = _range(t0 - 6000, t0 + 6000);
        modifyLiquidityRouter.modifyLiquidity(key, ModifyLiquidityParams(bl, bh, int256(uint256(20 * liq)), 0), "");
        _fundQuote(holder, 1e36);
    }

    /// @dev Opens the default series shape at the suite's price.
    function _openHere() internal {
        sid = _open(t0 + STRIKE, t0 + CAP);
        (lo, hi) = _ticksOf(sid);
    }

    /// N1 (I8, I9, I10): deposits, the sale, a full purchase inside the range and both redemptions, to the wei.
    function test_I8_I9_I10_lifecycle() public {
        _openHere();
        uint128 la = liq * 2 / 3;
        assertEq(_deposit(lpA, sid, la), _baseIn(lo, hi, la), "deposit A");
        assertEq(_deposit(lpB, sid, liq - la), _baseIn(lo, hi, liq - la), "deposit B");
        uint256 premium = _sellAtHalfTime();
        Ex memory e = _fullPurchaseAt400();
        address[2] memory lps = [lpA, lpB];
        uint128[2] memory sh = [la, liq - la];
        for (uint256 i; i < 2; ++i) {
            vm.prank(lps[i]);
            (uint256 bOut, uint256 qOut) = hook.redeem(sid);
            assertEq(bOut, FullMath.mulDiv(e.lpBase, sh[i], liq), "LP base");
            assertEq(qOut, FullMath.mulDiv(e.lpQuote, sh[i], liq) + FullMath.mulDiv(premium, sh[i], liq), "LP quote");
        }
        assertLe(hook.harnessSeries(sid).unpaidQuote, 2, "quote dust");
        assertLe(hook.harnessSeries(sid).unpaidBase, 1, "base dust");
        _assertCustody(sid);
    }

    function _sellAtHalfTime() internal returns (uint256 premium) {
        Terms memory t = _terms(lo, hi, liq, RESERVE_BPS);
        assertGt(t.notional, 1000 * 10 ** _quoteDecimals(), "about a thousand quote tokens");
        assertLt(t.notional, 1100 * 10 ** _quoteDecimals());
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        vm.warp(s.auctionStart + 30 minutes);
        premium = _bid(bidder, sid, holder);
        assertEq(premium, _priceAt(t, s.auctionStart, s.auctionEnd, block.timestamp), "premium of section 6.6");
        assertEq(hook.receipt(sid).notionalQuote, t.notional, "notional");
        assertEq(_claims(quoteC), premium, "premium held as claims");
    }

    function _fullPurchaseAt400() internal returns (Ex memory e) {
        _swapToDocTick(t0 + 400);
        assertTrue(_entered(_tick(), lo, hi) && !_filled(_tick(), lo, hi), "inside");
        if (_quoteDecimals() == 6) assertEq(_u(lo, hi), 1, "u = 1 quote wei");
        e = _expectExercise(sid, type(uint128).max);
        assertGt(e.claim, 0, "a claim");
        assertGt(e.x, 0, "base left");
        uint256 q0 = _erc20(quoteC, holder);
        uint256 bal0 = _erc20(base, holder);
        uint256 notional = hook.receipt(sid).notionalQuote;
        vm.prank(holder);
        (uint256 bought, uint256 paid, uint256 c) = hook.exercise(sid, type(uint128).max, 0, notional, "");
        assertEq(bought, e.x, "baseBought");
        assertEq(paid, e.strikePaid, "strikePaid");
        assertEq(c, e.claim, "claim");
        assertEq(_erc20(base, holder) - bal0, bought, "I10 base");
        assertEq(int256(_erc20(quoteC, holder)) - int256(q0), int256(c) - int256(paid), "I10 quote");
        _assertExercised(sid, e);
        _assertCustody(sid);
    }

    /// @dev Smallest liquidity whose lot reaches the floor: `strikeQuote(baseOf(L)) >= FLOOR`.
    function _floorLiquidity() internal view returns (uint128 l) {
        uint128 a = 1;
        uint128 b = liq;
        while (a < b) {
            uint128 m = a + (b - a) / 2;
            if (_strikeQuote(lo, hi, _baseOut(lo, hi, m)) >= FLOOR) b = m;
            else a = m + 1;
        }
        return a;
    }

    /// I7 at the floor: a lot whose notional is exactly `MIN_LOT_QUOTE_FLOOR` is in `Auction` and sells at the
    /// start price; one liquidity unit less is `Void`. The sold floor lot is knocked out by a crossing swap;
    /// the latch pays `min(capQuote(base0), y - notional)`, which the holder claims; the LP redeems the rest.
    function test_I7_floorLot_soldAndKnockedOut() public {
        _openHere();
        uint128 l = _floorLiquidity();
        Terms memory t = _terms(lo, hi, l, RESERVE_BPS);
        assertEq(t.notional, FLOOR, "the lot is exactly at the floor");
        assertLt(_strikeQuote(lo, hi, _baseOut(lo, hi, l - 1)), FLOOR, "one unit less is below it");
        assertEq(t.reserve, FLOOR * RESERVE_BPS / 10_000, "reserve");

        uint256 snap = vm.snapshotState();
        _deposit(lpA, sid, l - 1);
        vm.warp(hook.harnessSeries(sid).auctionStart);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Void), "one unit below the floor: void");
        _prepareBidder(bidder);
        vm.prank(bidder);
        vm.expectRevert(IRangeCall.LotTooSmall.selector);
        hook.bid(sid, type(uint256).max, holder);
        vm.revertToState(snap);

        _deposit(lpA, sid, l);
        RangeCallHook.Series memory s = hook.harnessSeries(sid);
        vm.warp(s.auctionStart);
        assertEq(_phaseOf(sid), uint8(IRangeCall.Phase.Auction), "at the floor: auction");
        uint256 premium = _bid(bidder, sid, holder);
        assertEq(premium, t.start, "sold at the start price");

        _swapToDocTick(t0 + CAP + 10);
        assertTrue(_filled(_tick(), lo, hi), "beyond the cap");
        s = hook.harnessSeries(sid);
        uint256 y = _fullY(lo, hi, l);
        uint256 raw = y > t.notional ? y - t.notional : 0;
        uint256 claimFunded = raw < t.cap ? raw : t.cap;
        assertEq(uint8(s.status), uint8(IRangeCall.Status.KnockedOut), "knocked out");
        assertEq(s.claimFunded, claimFunded, "I7 claimFunded");
        assertGt(claimFunded, 0, "a real claim at the floor");
        assertEq(s.lpQuote + s.claimFunded, y + s.feeQuote, "I9 quote");
        assertEq(s.lpBase, s.feeBase, "x == 0");
        assertEq(_positionLiquidity(sid), 0, "position removed");
        _assertCustody(sid);

        vm.prank(holder);
        assertEq(hook.claim(sid), claimFunded, "claimed");
        vm.prank(lpA);
        (uint256 bOut, uint256 qOut) = hook.redeem(sid);
        assertEq(bOut, s.lpBase, "single LP: the base pot");
        assertEq(qOut, s.lpQuote + premium, "single LP: the quote pot and the premium");
        assertEq(hook.harnessSeries(sid).unpaidQuote + hook.harnessSeries(sid).unpaidBase, 0, "nothing left");
        _assertCustody(sid);
    }
}

/// @notice N1, base = currency0, 6-decimal quote.
contract RangeCallDecimals6Base0Test is RangeCallDecimalsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function _quoteDecimals() internal pure override returns (uint8) {
        return 6;
    }
}

/// @notice N1, base = currency1, 6-decimal quote.
contract RangeCallDecimals6Base1Test is RangeCallDecimalsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }

    function _quoteDecimals() internal pure override returns (uint8) {
        return 6;
    }
}

/// @notice The floor lot with two 18-decimal tokens, base = currency0.
contract RangeCallDecimals18Base0Test is RangeCallDecimalsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function _quoteDecimals() internal pure override returns (uint8) {
        return 18;
    }
}

/// @notice The floor lot with two 18-decimal tokens, base = currency1.
contract RangeCallDecimals18Base1Test is RangeCallDecimalsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }

    function _quoteDecimals() internal pure override returns (uint8) {
        return 18;
    }
}
