// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Test} from "forge-std/Test.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";
import {RangeCallMockBuyer, RangeCallDonor} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {LiquidityAmounts} from "v4-core/test/utils/LiquidityAmounts.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @title RangeCallHandler
/// @notice Test-only handler of the stateful run V1 (SPEC §10.3): the curator, two LPs, a bidder, a holder
///         contract (which receives every right and can exercise through `onExercise` with a swap inside it),
///         a swapper and a donor act on the hook in any order. Every call that must succeed is made in `try`;
///         a failure sets `ghostFailed` (rule 3 of §10.2). Each action counts its successes. After every action
///         the handler updates a per-series ghost ledger: premiums from the bidder's balance change, closure
///         amounts when a series' status changes (wherever that happened: its own exercise, a swap's latch,
///         a latch inside another series' exercise, `close`), payouts from the recipients' balance changes.
///         It also snapshots the write-once fields of §3.2 when they are fixed.
///         The floor: the handler reads the hook's `floorBps` (0, 2500 or 10000 in the runs). Deposits and
///         withdrawals must move exactly the range amount (nothing is escrowed before the sale). At each sale
///         it computes, with its own v4 math, the liquidity the sale must move out of the range and the base
///         that removal returns, checks the hook's claims and the pool position against them, and keeps that
///         base as the ghost of the escrow. Two actions reach the floor after a knock-out: `exerciseAfterKnockOut`
///         and `redeemAfterExpiry`. A floor that settles on a knocked-out series (latched exercise, `claim`,
///         `redeem` after expiry) is the one closure update I25 allows; `_sync` checks it field by field.
contract RangeCallHandler is Test {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    /// @notice Success counters, by action.
    enum Action {
        Open,
        Deposit,
        Withdraw,
        Warp,
        Bid,
        SwapUp,
        SwapDown,
        ExerciseCash,
        ExercisePartial,
        ExerciseFull,
        ExerciseNestedSwap,
        ExerciseSellIntoPool,
        NestedLatch,
        Claim,
        Close,
        Redeem,
        ClaimPremium,
        Donate
    }

    /// @notice Number of actions in `Action`.
    uint256 public constant ACTIONS = 18;

    RangeCallHookHarness internal immutable hook;
    IPoolManager internal immutable manager;
    PoolSwapTest internal immutable router;
    /// @notice The holder contract that receives every right.
    RangeCallMockBuyer public immutable buyer;
    /// @notice The donor of claims and tokens.
    RangeCallDonor public immutable donor;
    bool internal immutable b0;
    Currency internal immutable base;
    Currency internal immutable quote;
    address internal immutable curator;
    address internal immutable bidder;
    address internal immutable swapper;
    PoolKey internal key;
    address[2] internal lps;

    /// @notice Highest series id opened so far.
    uint256 public lastId;
    /// @notice Ghost ledger: base claims the handler saw enter the hook for a series minus base paid out for it.
    mapping(uint256 id => uint256) public ghostBase;
    /// @notice Ghost ledger: quote claims the handler saw enter the hook for a series minus quote paid out for it.
    mapping(uint256 id => uint256) public ghostQuote;
    /// @notice Number of LPs that ever held shares of a series.
    mapping(uint256 id => uint256) public lpCount;
    /// @notice Liquidity of a series as first seen at or after its `auctionStart`.
    mapping(uint256 id => uint128) public frozenLiquidity;
    /// @notice Whether `frozenLiquidity` is set.
    mapping(uint256 id => bool) public liquidityFrozen;
    /// @notice Hash of `base0`, `notionalQuote`, `premium` when the series was sold.
    mapping(uint256 id => bytes32) public saleHash;
    /// @notice Hash of the closure fields when the series closed.
    mapping(uint256 id => bytes32) public closureHash;
    /// @notice Claims donated to the hook, base and quote.
    uint256 public donatedClaimsBase;
    /// @notice Claims donated to the hook, quote.
    uint256 public donatedClaimsQuote;
    /// @notice ERC-20 sent to the hook, base.
    uint256 public donatedErc20Base;
    /// @notice ERC-20 sent to the hook, quote.
    uint256 public donatedErc20Quote;
    /// @notice Set when a call that had to succeed failed.
    bool public ghostFailed;
    /// @notice The first failure: action name and revert data.
    string public failure;
    /// @notice Successes per action.
    uint256[18] public counts;

    /// @notice Floor of the hook, in basis points of the base the sale leaves in the range.
    uint16 public immutable floorBps;
    /// @notice Ghost of `escrow`: the base the sale's removal must return by the handler's own v4 math, 0
    ///         before the sale and zeroed where the floor settles.
    mapping(uint256 id => uint256) public ghostEscrow;
    /// @notice The ghost escrow when the series was sold (or closed unsold).
    mapping(uint256 id => uint256) public escrowAtSale;
    /// @notice Base principal `x` of the removal that closed the series, by the handler's own v4 math (0 for
    ///         a knock-out, which only happens at or beyond the cap).
    mapping(uint256 id => uint256) public ghostX;
    /// @notice Whether a knocked-out series still holds its floor.
    mapping(uint256 id => bool) public floorPending;
    /// @notice Floor settlements seen on a knocked-out series (at most one).
    mapping(uint256 id => uint256) public floorSettles;
    /// @notice Successful latched exercises.
    uint256 public floorExercises;
    /// @notice Successful claims that forfeited a pending floor.
    uint256 public floorClaims;
    /// @notice Successful redemptions that released a pending floor.
    uint256 public floorRedeems;

    mapping(uint256 id => IRangeCall.Status) internal known;
    mapping(uint256 id => mapping(address lp => bool)) internal everLp;
    mapping(uint256 id => RangeCallHook.Series) internal latchSnap;

    /// @notice Creates the handler and funds every actor.
    /// @param hook_ The hook (test harness).
    /// @param manager_ The PoolManager.
    /// @param router_ The swap router.
    /// @param curator_ The curator.
    /// @param swapper_ A swapper already funded and approved for the router.
    /// @param lpA First LP.
    /// @param lpB Second LP.
    constructor(
        RangeCallHookHarness hook_,
        IPoolManager manager_,
        PoolSwapTest router_,
        address curator_,
        address swapper_,
        address lpA,
        address lpB
    ) {
        hook = hook_;
        manager = manager_;
        router = router_;
        curator = curator_;
        swapper = swapper_;
        key = hook_.poolKey();
        b0 = hook_.baseIsCurrency0();
        floorBps = hook_.floorBps();
        (base, quote) = b0 ? (key.currency0, key.currency1) : (key.currency1, key.currency0);
        lps = [lpA, lpB];
        bidder = makeAddr("handler bidder");
        buyer = new RangeCallMockBuyer(IRangeCall(address(hook_)), manager_, b0);
        donor = new RangeCallDonor(manager_);
        for (uint256 i; i < 2; ++i) {
            MockERC20(Currency.unwrap(base)).mint(lps[i], 1e36);
            vm.prank(lps[i]);
            MockERC20(Currency.unwrap(base)).approve(address(hook_), type(uint256).max);
        }
        MockERC20(Currency.unwrap(quote)).mint(bidder, 1e36);
        vm.prank(bidder);
        MockERC20(Currency.unwrap(quote)).approve(address(hook_), type(uint256).max);
        MockERC20(Currency.unwrap(quote)).mint(address(buyer), 1e36);
        MockERC20(Currency.unwrap(base)).mint(address(donor), 1e36);
        MockERC20(Currency.unwrap(quote)).mint(address(donor), 1e36);
    }

    /// @dev Runs the action, then updates the ghost ledger and the write-once snapshots.
    modifier synced() {
        _;
        _sync();
    }

    // ------------------------------------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------------------------------------

    /// @notice The curator opens a series near the price when a watch entry is free.
    /// @param seed 32-bit fields: strike offset (100-599 ticks above the price), width (480-960), lead (31-60
    ///        minutes), auction length (30-119 minutes), term after the auction (1 hour to 2 days), reserve.
    function open(uint256 seed) external synced {
        (uint256 a0, uint256 a1) = hook.activeSeries();
        if (a0 != 0 && a1 != 0) return;
        int256 strike = _ceil10(_docTick() + 100 + int256(uint256(uint32(seed)) % 500));
        // The handler's deposits leave at least 1,200 base tokens in the range after the sale, so at these
        // prices every untouched lot with one deposit reaches the 1,000-token minimum. `maxBase` caps the
        // whole deposit, so it grows with the floor's share.
        int256 width = 480 + int256(uint256(uint32(seed >> 32)) % 49) * 10;
        (int24 lo, int24 hi) = b0 ? (int24(strike), int24(strike + width)) : (int24(-strike - width), int24(-strike));
        uint40 start = uint40(block.timestamp + 31 minutes + uint32(seed >> 64) % 30 minutes);
        uint40 end = start + uint40(30 minutes + uint32(seed >> 96) % 90 minutes);
        uint40 expiry = end + uint40(1 hours + uint32(seed >> 128) % 2 days);
        uint16 reserve = uint16(10 + uint32(seed >> 160) % 191);
        vm.prank(curator);
        try hook.openSeries(lo, hi, start, end, expiry, reserve, uint128(_withFloor(5000e18))) returns (uint256 id) {
            lastId = id;
            known[id] = IRangeCall.Status.PreSale;
            counts[uint256(Action.Open)]++;
        } catch (bytes memory err) {
            _fail("openSeries", err);
        }
    }

    /// @notice An LP deposits into an open series, within the room under `maxBase`.
    /// @param lpSeed Picks the LP.
    /// @param idSeed Picks the watch entry.
    /// @param amountSeed Base tokens the sale leaves in the range, 1,200 to 3,700; the deposit is that plus
    ///        the floor's share.
    function deposit(uint256 lpSeed, uint256 idSeed, uint256 amountSeed) external synced {
        _deposit(lpSeed, _active(idSeed), amountSeed);
    }

    function _deposit(uint256 lpSeed, uint256 id, uint256 amountSeed) internal {
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Open) return;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        (uint160 sL, uint160 sU) = _sqrt(s);
        uint256 tokens = _withFloor(1200e18 + amountSeed % 2500e18);
        uint128 l = b0 ? LiquidityAmounts.getLiquidityForAmount0(sL, sU, tokens) : LiquidityAmounts.getLiquidityForAmount1(sL, sU, tokens);
        if (l == 0 || _baseOf(s.liquidity + l, sL, sU) > s.maxBase) return;
        address lp = lps[lpSeed % 2];
        uint256 before = _bal(base, lp);
        vm.prank(lp);
        try hook.deposit(id, l, type(uint256).max) {
            if (!everLp[id][lp]) {
                everLp[id][lp] = true;
                lpCount[id]++;
            }
            // The LP paid exactly the range amount (rounded up, below the range): no floor is taken here.
            uint256 paid = before - _bal(base, lp);
            uint256 rangeIn = b0 ? SqrtPriceMath.getAmount0Delta(sL, sU, l, true) : SqrtPriceMath.getAmount1Delta(sL, sU, l, true);
            if (paid != rangeIn) _fail("F deposit amount", abi.encode(paid, rangeIn));
            counts[uint256(Action.Deposit)]++;
        } catch (bytes memory err) {
            _fail("deposit", err);
        }
    }

    /// @notice An LP withdraws part of its shares before the cut-off.
    /// @param lpSeed Picks the LP.
    /// @param idSeed Picks the watch entry.
    /// @param amountSeed Picks the amount.
    function withdraw(uint256 lpSeed, uint256 idSeed, uint256 amountSeed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Open) return;
        if (block.timestamp + hook.WITHDRAW_CUTOFF() >= hook.harnessSeries(id).auctionStart) return;
        address lp = lps[lpSeed % 2];
        (uint128 shares,) = hook.sharesOf(id, lp);
        if (shares == 0) return;
        uint128 amount = uint128(1 + amountSeed % shares);
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        uint256 before = _bal(base, lp);
        vm.prank(lp);
        try hook.withdraw(id, amount) {
            // The LP got exactly the range amount (rounded down): there is no escrow to share before the sale.
            uint256 got = _bal(base, lp) - before;
            (uint160 sL, uint160 sU) = _sqrt(s);
            uint256 rangeOut = _baseOf(amount, sL, sU);
            if (got != rangeOut) _fail("F withdraw amount", abi.encode(got, rangeOut, s.escrow));
            counts[uint256(Action.Withdraw)]++;
        } catch (bytes memory err) {
            _fail("withdraw", err);
        }
    }

    /// @notice Time passes: one call in two jumps into the auction of an open series whose lot can be sold
    ///         (up to 20 minutes after its start), one in eight up to a day (to reach expiries), the others one to 21 minutes.
    /// @param seed Picks the kind and the duration.
    function warp(uint256 seed) external synced {
        uint256 id = _active(seed >> 200);
        bool sellable;
        if (seed % 2 == 0 && id != 0 && hook.phase(id) == IRangeCall.Phase.Open) {
            // The minimum lot is on the range the sale would leave.
            RangeCallHook.Series memory s = hook.harnessSeries(id);
            (uint160 sL, uint160 sU) = _sqrt(s);
            sellable = strikeQuoteOf(s, _baseOf(s.liquidity - _floorLiquidity(s.liquidity), sL, sU)) >= hook.minLotQuote();
        }
        if (sellable) {
            vm.warp(hook.harnessSeries(id).auctionStart + (seed >> 8) % 20 minutes);
        } else {
            vm.warp(block.timestamp + 60 + (seed >> 8) % (seed % 8 == 0 ? 1 days : 20 minutes));
        }
        counts[uint256(Action.Warp)]++;
    }

    /// @notice The bidder buys a series in auction for the holder contract, when the distance rule allows it.
    /// @param idSeed Picks the watch entry tried first; the other one is tried when the first is not in auction.
    function bid(uint256 idSeed) external synced {
        _bid(idSeed);
    }

    /// @notice Time jumps into the auction of an open series (up to 20 minutes after its start) and the
    ///         bidder bids at once, before any swap can make it stale. Used by the floor runs so that sales,
    ///         and with them knock-outs with a pending floor, are common.
    /// @param idSeed Picks the watch entry.
    /// @param seed Picks the time inside the auction.
    function warpAndBid(uint256 idSeed, uint256 seed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Open) return;
        // An empty lot gets one ordinary deposit first (at least 1,200 base left in the range, above the
        // minimum lot).
        if (hook.harnessSeries(id).liquidity == 0) _deposit(seed >> 128, id, seed >> 64);
        vm.warp(hook.harnessSeries(id).auctionStart + seed % 20 minutes);
        _bid(idSeed);
    }

    function _bid(uint256 idSeed) internal {
        uint256 id = _active(idSeed);
        if (id != 0 && hook.phase(id) != IRangeCall.Phase.Auction) id = _otherActive(id);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Auction) return;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        int24 tick = _tick();
        int256 d = b0 ? int256(s.tickLower) - tick : int256(tick) - s.tickUpper;
        if (d < 50) return;
        uint256 q0 = _bal(quote, bidder);
        uint256 claims0 = manager.balanceOf(address(hook), base.toId());
        vm.prank(bidder);
        try hook.bid(id, type(uint256).max, address(buyer)) {
            ghostQuote[id] += q0 - _bal(quote, bidder);
            // The sale moved the floor out of the range: `floor(liquidity * floorBps / (1e4 + floorBps))` of
            // the position, whose base (a removal below the range, rounded down) is now the hook's claims.
            // The LP shares are untouched.
            uint128 floorLiquidity = _floorLiquidity(s.liquidity);
            (uint160 sL, uint160 sU) = _sqrt(s);
            uint256 floorBase = _baseOf(floorLiquidity, sL, sU);
            RangeCallHook.Series memory t = hook.harnessSeries(id);
            if (
                manager.balanceOf(address(hook), base.toId()) - claims0 != floorBase
                    || _positionLiquidity(id, s) != s.liquidity - floorLiquidity || t.floorLiquidity != floorLiquidity
                    || t.liquidity != s.liquidity
            ) {
                _fail("F sale floor", abi.encode(floorBase, floorLiquidity, t.escrow, t.floorLiquidity));
            }
            ghostEscrow[id] = floorBase;
            counts[uint256(Action.Bid)]++;
        } catch (bytes memory err) {
            _fail("bid", err);
        }
    }

    /// @notice A third party swaps, exact input or exact output, to a document tick within 100 ticks of the
    ///         price (five calls in eight), into or past the range of an active series (two in eight), or
    ///         anywhere between -1,500 and +2,500 (one in eight); always inside that band.
    /// @param seed Picks the target and the kind.
    function swap(uint256 seed) external synced {
        uint256 kind = (seed >> 64) % 8;
        int256 doc = kind == 0 ? -1500 + int256(seed % 4000) : _docTick() - 100 + int256(seed % 201);
        uint256 target = _active(seed >> 200);
        if (target != 0 && hook.harnessSeries(target).status != IRangeCall.Status.Live) target = _otherActive(target);
        if ((kind == 1 || kind == 2) && target != 0) {
            // Into or past the range of an active series, a live one first: strike to 150 ticks beyond its cap.
            RangeCallHook.Series memory s = hook.harnessSeries(target);
            int256 strikeDoc = b0 ? int256(s.tickLower) : -int256(s.tickUpper);
            doc = strikeDoc + int256(seed % (uint256(int256(s.tickUpper) - s.tickLower) + 150));
        }
        if (doc < -1500) doc = -1500;
        if (doc > 2500) doc = 2500;
        uint160 limit = TickMath.getSqrtPriceAtTick(int24(b0 ? doc : -doc));
        (uint160 now_,,,) = manager.getSlot0(key.toId());
        if (limit == now_) return;
        bool zeroForOne = limit < now_;
        int256 amount = (seed >> 128) & 1 == 1 ? int256(1e30) : -1e30;
        vm.prank(swapper);
        try router.swap(key, SwapParams(zeroForOne, amount, limit), PoolSwapTest.TestSettings(false, false), "") {
            counts[uint256((b0 ? !zeroForOne : zeroForOne) ? Action.SwapUp : Action.SwapDown)]++;
        } catch (bytes memory err) {
            _fail("swap", err);
        }
    }

    /// @notice The holder exercises a live series: cash-only, a third of `x`, the full purchase paid from its
    ///         balance, the full purchase with a swap up inside `onExercise` (which can latch the other series),
    ///         or the full purchase selling the base into the pool inside `onExercise`.
    /// @param modeSeed Picks the mode.
    /// @param idSeed Picks the watch entry.
    /// @param targetSeed Picks the target of the nested swap.
    function exercise(uint256 modeSeed, uint256 idSeed, uint256 targetSeed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Live) return;
        (, uint256 claimNow, uint256 baseNow,,) = hook.quote(id);
        uint256 mode = modeSeed % 5;
        uint128 baseToBuy = type(uint128).max;
        bytes memory data;
        if (mode == 0) {
            if (claimNow == 0) return;
            baseToBuy = 0;
        } else if (mode == 1) {
            baseToBuy = uint128(baseNow / 3);
            if (baseToBuy == 0 && claimNow == 0) return;
        } else if (mode == 2) {
            if (baseNow == 0 && claimNow == 0) return;
        } else if (mode == 3) {
            int256 target = _docTick() + 50 + int256(targetSeed % 1500);
            if (target > 2500) target = 2500;
            if (target <= _docTick() + 1) return;
            data = abi.encode(RangeCallMockBuyer.Mode.BuyUp, uint256(TickMath.getSqrtPriceAtTick(int24(b0 ? target : -target))));
        } else {
            if (baseNow == 0) return;
            data = abi.encode(RangeCallMockBuyer.Mode.SellPool, uint256(0));
        }
        if (data.length == 0) buyer.approveQuote(type(uint256).max);
        uint256 other = _otherActive(id);
        bool otherLive = other != 0 && hook.harnessSeries(other).status == IRangeCall.Status.Live;
        uint256 x = _xNow(hook.harnessSeries(id));
        uint256 b = _bal(base, address(buyer));
        try buyer.exercise(id, baseToBuy, 0, type(uint256).max, data) returns (uint256 bought, uint256, uint256) {
            ghostX[id] = x;
            if (data.length == 0 && _bal(base, address(buyer)) - b != bought) _fail("F3 base delivered", "");
            counts[uint256(Action.ExerciseCash) + mode]++;
            if (otherLive && hook.harnessSeries(other).status == IRangeCall.Status.KnockedOut) {
                counts[uint256(Action.NestedLatch)]++;
            }
        } catch (bytes memory err) {
            _fail("exercise", err);
        }
    }

    /// @notice The holder claims a knocked-out right.
    /// @param idSeed Picks the series among all ids.
    function claim(uint256 idSeed) external synced {
        if (lastId == 0) return;
        uint256 id = idSeed % lastId + 1;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        if (s.status != IRangeCall.Status.KnockedOut || s.claimPaid) return;
        uint256 q0 = _bal(quote, address(buyer));
        try buyer.claim(id) {
            ghostQuote[id] -= _bal(quote, address(buyer)) - q0;
            if (s.escrow != 0) {
                // Taking the cash forfeits the floor to the LPs.
                ghostBase[id] += ghostEscrow[id];
                ghostEscrow[id] = 0;
                floorClaims++;
            }
            counts[uint256(Action.Claim)]++;
        } catch (bytes memory err) {
            _fail("claim", err);
        }
    }

    /// @notice The holder exercises a knocked-out right for its floor before expiry: the whole floor, a third
    ///         of it, none of it (cash only), or the whole floor sold into the pool inside `onExercise`. The
    ///         guards are set to the exact terms (`minBaseBought` = the floor bought, `minClaim` = the funded
    ///         claim, `maxStrike` = the strike of the floor bought), except in the callback mode.
    /// @param modeSeed Picks the mode.
    /// @param idSeed Picks the series tried first among all ids.
    function exerciseAfterKnockOut(uint256 modeSeed, uint256 idSeed) external synced {
        uint256 id = _pendingFloor(idSeed, true);
        if (id == 0) return;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        uint256 mode = modeSeed % 4;
        uint128 toBuy = mode == 1 ? uint128(s.escrow / 3) : mode == 2 ? 0 : type(uint128).max;
        if (toBuy == 0 && s.claimFunded == 0) return;
        uint256 want = toBuy < s.escrow ? toBuy : s.escrow;
        uint256 strike = strikeQuoteOf(s, want);
        (uint256 b, uint256 q) = (_bal(base, address(buyer)), _bal(quote, address(buyer)));
        uint256 bb;
        uint256 sp;
        uint256 cl;
        if (mode == 3) {
            try buyer.exercise(id, toBuy, s.claimFunded, strike, abi.encode(RangeCallMockBuyer.Mode.SellPool, uint256(0)))
            returns (uint256 bb_, uint256 sp_, uint256 cl_) {
                (bb, sp, cl) = (bb_, sp_, cl_);
            } catch (bytes memory err) {
                _fail("exerciseAfterKnockOut", err);
                return;
            }
        } else {
            buyer.approveQuote(type(uint256).max);
            vm.prank(address(buyer));
            try hook.exerciseWithMinBase(id, toBuy, uint128(want), s.claimFunded, strike, "") returns (
                uint256 bb_, uint256 sp_, uint256 cl_
            ) {
                (bb, sp, cl) = (bb_, sp_, cl_);
            } catch (bytes memory err) {
                _fail("exerciseAfterKnockOut", err);
                return;
            }
            if (_bal(base, address(buyer)) - b != bb || _bal(quote, address(buyer)) + sp != q + cl) {
                _fail("F3 latched exercise balances", abi.encode(bb, sp, cl));
            }
        }
        if (bb != want || sp != strike || cl != s.claimFunded || bb > ghostEscrow[id]) {
            _fail("F3 latched exercise terms", abi.encode(bb, sp, cl, want, strike));
            return;
        }
        ghostBase[id] += ghostEscrow[id] - bb;
        ghostEscrow[id] = 0;
        if (sp >= cl) ghostQuote[id] += sp - cl;
        else ghostQuote[id] -= cl - sp;
        floorExercises++;
    }

    /// @notice An LP redeems a knocked-out series whose floor is still pending, after its expiry (warping to
    ///         the expiry first when needed): the redemption releases the floor to the LPs and pays.
    /// @param lpSeed Picks the LP tried first.
    /// @param idSeed Picks the series tried first among all ids.
    function redeemAfterExpiry(uint256 lpSeed, uint256 idSeed) external synced {
        uint256 id = _pendingFloor(idSeed, false);
        if (id == 0) return;
        uint40 expiry = hook.harnessSeries(id).expiry;
        if (block.timestamp < expiry) vm.warp(expiry);
        address lp = lps[lpSeed % 2];
        (uint128 shares,) = hook.sharesOf(id, lp);
        if (shares == 0) lp = lps[(lpSeed % 2) ^ 1];
        (shares,) = hook.sharesOf(id, lp);
        if (shares == 0) return;
        _redeem(lp, id);
    }

    /// @notice Anyone closes a void or lapsed series.
    /// @param idSeed Picks the watch entry.
    function close(uint256 idSeed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0) return;
        IRangeCall.Phase p = hook.phase(id);
        if (p != IRangeCall.Phase.Void && p != IRangeCall.Phase.Lapsed) return;
        uint256 x = _xNow(hook.harnessSeries(id));
        try hook.close(id) {
            ghostX[id] = x;
            counts[uint256(Action.Close)]++;
        } catch (bytes memory err) {
            _fail("close", err);
        }
    }

    /// @notice An LP with shares redeems a closed series.
    /// @param lpSeed Picks the LP.
    /// @param idSeed Picks the series among all ids.
    function redeem(uint256 lpSeed, uint256 idSeed) external synced {
        if (lastId == 0) return;
        uint256 id = idSeed % lastId + 1;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        if (s.status < IRangeCall.Status.Exercised) return;
        // A pending floor before expiry: `redeem` must revert (F5, checked by the invariant), so no call here.
        if (s.escrow != 0 && block.timestamp < s.expiry) return;
        address lp = lps[lpSeed % 2];
        (uint128 shares,) = hook.sharesOf(id, lp);
        if (shares == 0) return;
        _redeem(lp, id);
    }

    /// @dev `redeem` by `lp`, which holds shares; a pending floor is released to the LPs first.
    function _redeem(address lp, uint256 id) internal {
        bool pending = hook.harnessSeries(id).escrow != 0;
        (uint256 b, uint256 q) = (_bal(base, lp), _bal(quote, lp));
        vm.prank(lp);
        try hook.redeem(id) {
            if (pending) {
                ghostBase[id] += ghostEscrow[id];
                ghostEscrow[id] = 0;
                floorRedeems++;
            }
            ghostBase[id] -= _bal(base, lp) - b;
            ghostQuote[id] -= _bal(quote, lp) - q;
            counts[uint256(Action.Redeem)]++;
        } catch (bytes memory err) {
            _fail("redeem", err);
        }
    }

    /// @notice An LP with shares claims its premium of a sold series.
    /// @param lpSeed Picks the LP.
    /// @param idSeed Picks the series among all ids.
    function claimPremium(uint256 lpSeed, uint256 idSeed) external synced {
        if (lastId == 0) return;
        uint256 id = idSeed % lastId + 1;
        IRangeCall.Status st = hook.harnessSeries(id).status;
        if (st < IRangeCall.Status.Live || st == IRangeCall.Status.Unsold) return;
        address lp = lps[lpSeed % 2];
        (uint128 shares, bool claimed) = hook.sharesOf(id, lp);
        if (shares == 0 || claimed) return;
        uint256 q = _bal(quote, lp);
        vm.prank(lp);
        try hook.claimPremium(id) {
            ghostQuote[id] -= _bal(quote, lp) - q;
            counts[uint256(Action.ClaimPremium)]++;
        } catch (bytes memory err) {
            _fail("claimPremium", err);
        }
    }

    /// @notice The donor gives the hook claims (minted and transferred) or plain ERC-20, in either currency.
    /// @param seed Picks the kind and the amount.
    function donate(uint256 seed) external synced {
        uint256 amount = 1 + (seed >> 8) % 1e18;
        uint256 kind = seed % 4;
        if (kind < 2) {
            Currency c = kind == 0 ? base : quote;
            try donor.donate(c, address(hook), amount, amount / 2) {
                if (kind == 0) donatedClaimsBase += amount + amount / 2;
                else donatedClaimsQuote += amount + amount / 2;
            } catch (bytes memory err) {
                _fail("donate claims", err);
                return;
            }
        } else {
            Currency c = kind == 2 ? base : quote;
            vm.prank(address(donor));
            MockERC20(Currency.unwrap(c)).transfer(address(hook), amount);
            if (kind == 2) donatedErc20Base += amount;
            else donatedErc20Quote += amount;
        }
        counts[uint256(Action.Donate)]++;
    }

    // ------------------------------------------------------------------------------------------------
    // Ghost bookkeeping
    // ------------------------------------------------------------------------------------------------

    /// @dev Records closures and sales wherever they happened, and the write-once snapshots.
    function _sync() internal {
        for (uint256 id = 1; id <= lastId; ++id) {
            RangeCallHook.Series memory s = hook.harnessSeries(id);
            if (s.status != known[id]) {
                if (s.status == IRangeCall.Status.Live) {
                    saleHash[id] = keccak256(abi.encode(s.base0, s.notionalQuote, s.premium));
                    escrowAtSale[id] = ghostEscrow[id];
                } else if (s.status >= IRangeCall.Status.Exercised) {
                    if (known[id] == IRangeCall.Status.PreSale) escrowAtSale[id] = ghostEscrow[id];
                    ghostBase[id] += s.lpBase;
                    ghostQuote[id] += s.lpQuote + (s.status == IRangeCall.Status.KnockedOut ? s.claimFunded : 0);
                    if (s.status != IRangeCall.Status.KnockedOut) {
                        // A live exercise delivers the floor or adds it to the LP pot; a closure adds it to the pot.
                        ghostEscrow[id] = 0;
                    } else if (s.escrow != 0) {
                        floorPending[id] = true;
                        latchSnap[id] = s;
                    }
                    closureHash[id] = closureOf(s);
                }
                known[id] = s.status;
            } else if (floorPending[id] && s.escrow == 0) {
                // I25 restated: the one closure update allowed, by the floor's settlement.
                floorPending[id] = false;
                floorSettles[id]++;
                _checkFloorSettle(s, latchSnap[id]);
                closureHash[id] = closureOf(s);
            }
            if (!liquidityFrozen[id] && block.timestamp >= s.auctionStart) {
                liquidityFrozen[id] = true;
                frozenLiquidity[id] = s.liquidity;
            }
        }
    }

    /// @notice Hash of the write-once closure fields of a series.
    /// @param s The series.
    /// @return The hash.
    function closureOf(RangeCallHook.Series memory s) public pure returns (bytes32) {
        return keccak256(
            abi.encode(
                s.claimFunded,
                s.baseBought,
                s.strikePaid,
                s.lpBase,
                s.lpQuote,
                s.feeBase,
                s.feeQuote,
                s.closeSqrtPriceX96,
                s.closedAt,
                s.escrow
            )
        );
    }

    /// @dev The floor's settlement on a knocked-out series may change only `lpBase` (by the floor not bought),
    ///      `lpQuote` (by the strike), `baseBought`, `strikePaid` and `escrow` (to 0); everything else of the
    ///      latch's closure stays.
    function _checkFloorSettle(RangeCallHook.Series memory s, RangeCallHook.Series storage o) internal {
        bool kept = s.status == IRangeCall.Status.KnockedOut && s.claimFunded == o.claimFunded && s.feeBase == o.feeBase
            && s.feeQuote == o.feeQuote && s.closeSqrtPriceX96 == o.closeSqrtPriceX96 && s.closedAt == o.closedAt
            && o.baseBought == 0 && o.strikePaid == 0;
        bool moved = s.baseBought <= o.escrow && uint256(s.lpBase) + s.baseBought == uint256(o.lpBase) + o.escrow
            && s.lpQuote == o.lpQuote + s.strikePaid && (s.baseBought == 0 || s.claimPaid);
        if (!kept || !moved) _fail("I25 floor settlement", abi.encode(kept, moved));
    }

    /// @notice Runs the holder's `exerciseWithMinBase(id, max, minBase, minClaim, maxStrike, "")` and reverts
    ///         with its outcome, so nothing it did persists: `abi.encode(ok, revertData, baseBought, strikePaid,
    ///         claimAmount, base the holder received)`. Not a target of the run.
    /// @param id Series id.
    /// @param minBase Smallest base to buy.
    /// @param minClaim Smallest claim.
    /// @param maxStrike Largest strike payment.
    function probeExercise(uint256 id, uint128 minBase, uint256 minClaim, uint256 maxStrike) external {
        buyer.approveQuote(type(uint256).max);
        uint256 b = _bal(base, address(buyer));
        bytes memory out;
        vm.prank(address(buyer));
        try hook.exerciseWithMinBase(id, type(uint128).max, minBase, minClaim, maxStrike, "") returns (
            uint256 bb, uint256 sp, uint256 cl
        ) {
            out = abi.encode(true, bytes(""), bb, sp, cl, _bal(base, address(buyer)) - b);
        } catch (bytes memory err) {
            out = abi.encode(false, err, uint256(0), uint256(0), uint256(0), uint256(0));
        }
        assembly ("memory-safe") {
            revert(add(out, 0x20), mload(out))
        }
    }

    /// @notice §6.3 `strikeQuote(n)` of a series, recomputed with FullMath.
    /// @param s The series.
    /// @param n Base amount.
    /// @return Quote at the strike.
    function strikeQuoteOf(RangeCallHook.Series memory s, uint256 n) public view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrt(s);
        if (b0) return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, sL, 1 << 96), sL, 1 << 96);
        return FullMath.mulDivRoundingUp(FullMath.mulDivRoundingUp(n, 1 << 96, sU), 1 << 96, sU);
    }

    /// @notice The LPs of the run.
    /// @return The two LP addresses.
    function lpList() external view returns (address[2] memory) {
        return lps;
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _fail(string memory action, bytes memory err) internal {
        if (!ghostFailed) {
            ghostFailed = true;
            failure = string(abi.encodePacked(action, " failed: ", vm.toString(err)));
        }
    }

    function _active(uint256 seed) internal view returns (uint256) {
        (uint256 a0, uint256 a1) = hook.activeSeries();
        if (seed & 1 == 0) return a0 != 0 ? a0 : a1;
        return a1 != 0 ? a1 : a0;
    }

    /// @dev The first series from `seed` on (cyclically) that is knocked out with its floor pending; with
    ///      `exercisable`, also unclaimed and before expiry. 0 when there is none.
    function _pendingFloor(uint256 seed, bool exercisable) internal view returns (uint256) {
        uint256 n = lastId;
        for (uint256 k; k < n; ++k) {
            uint256 id = (seed % n + k) % n + 1;
            RangeCallHook.Series memory s = hook.harnessSeries(id);
            if (s.status != IRangeCall.Status.KnockedOut || s.escrow == 0) continue;
            if (exercisable && (s.claimPaid || block.timestamp >= s.expiry)) continue;
            return id;
        }
        return 0;
    }

    /// @dev Base principal a removal of the whole position of `s` returns now, branching like `Pool.modifyLiquidity`.
    ///      The position holds the LP shares less the liquidity the sale moved out as the floor.
    function _xNow(RangeCallHook.Series memory s) internal view returns (uint256) {
        uint128 l = s.liquidity - s.floorLiquidity;
        if (l == 0) return 0;
        (uint160 sP, int24 t,,) = manager.getSlot0(key.toId());
        (uint160 sL, uint160 sU) = _sqrt(s);
        if (b0) {
            if (t < s.tickLower) return SqrtPriceMath.getAmount0Delta(sL, sU, l, false);
            if (t < s.tickUpper) return SqrtPriceMath.getAmount0Delta(sP, sU, l, false);
            return 0;
        }
        if (t < s.tickLower) return 0;
        if (t < s.tickUpper) return SqrtPriceMath.getAmount1Delta(sL, sP, l, false);
        return SqrtPriceMath.getAmount1Delta(sL, sU, l, false);
    }

    /// @dev `amount` base in the range plus the floor's share on top: what an LP deposits for the sale to
    ///      leave `amount` in the range.
    function _withFloor(uint256 amount) internal view returns (uint256) {
        return amount * (10_000 + uint256(floorBps)) / 10_000;
    }

    /// @dev Liquidity a sale moves out of a series of `liquidity` shares.
    function _floorLiquidity(uint128 liquidity) internal view returns (uint128) {
        return uint128(uint256(liquidity) * floorBps / (10_000 + uint256(floorBps)));
    }

    /// @dev Liquidity of the series' position in the pool.
    function _positionLiquidity(uint256 id, RangeCallHook.Series memory s) internal view returns (uint128 l) {
        (l,,) = manager.getPositionInfo(key.toId(), address(hook), s.tickLower, s.tickUpper, bytes32(id));
    }

    function _otherActive(uint256 id) internal view returns (uint256) {
        (uint256 a0, uint256 a1) = hook.activeSeries();
        return a0 == id ? a1 : a0;
    }

    function _tick() internal view returns (int24 tick) {
        (, tick,,) = manager.getSlot0(key.toId());
    }

    /// @dev The pool tick in the document's orientation (base = currency0).
    function _docTick() internal view returns (int256) {
        int24 t = _tick();
        return b0 ? int256(t) : -int256(t);
    }

    function _ceil10(int256 v) internal pure returns (int256) {
        int256 r = v % 10;
        if (r == 0) return v;
        return v > 0 ? v - r + 10 : v - r;
    }

    function _sqrt(RangeCallHook.Series memory s) internal pure returns (uint160, uint160) {
        return (TickMath.getSqrtPriceAtTick(s.tickLower), TickMath.getSqrtPriceAtTick(s.tickUpper));
    }

    function _baseOf(uint128 l, uint160 sL, uint160 sU) internal view returns (uint256) {
        return b0 ? SqrtPriceMath.getAmount0Delta(sL, sU, l, false) : SqrtPriceMath.getAmount1Delta(sL, sU, l, false);
    }

    function _bal(Currency c, address who) internal view returns (uint256) {
        return MockERC20(Currency.unwrap(c)).balanceOf(who);
    }
}
