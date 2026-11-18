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

    mapping(uint256 id => IRangeCall.Status) internal known;
    mapping(uint256 id => mapping(address lp => bool)) internal everLp;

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
        // The handler's deposits are at least 1,200 base tokens, so at these prices every untouched lot
        // with one deposit reaches the 1,000-token minimum.
        int256 width = 480 + int256(uint256(uint32(seed >> 32)) % 49) * 10;
        (int24 lo, int24 hi) = b0 ? (int24(strike), int24(strike + width)) : (int24(-strike - width), int24(-strike));
        uint40 start = uint40(block.timestamp + 31 minutes + uint32(seed >> 64) % 30 minutes);
        uint40 end = start + uint40(30 minutes + uint32(seed >> 96) % 90 minutes);
        uint40 expiry = end + uint40(1 hours + uint32(seed >> 128) % 2 days);
        uint16 reserve = uint16(10 + uint32(seed >> 160) % 191);
        vm.prank(curator);
        try hook.openSeries(lo, hi, start, end, expiry, reserve, 5000e18) returns (uint256 id) {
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
    /// @param amountSeed Base tokens, 1,200 to 3,700.
    function deposit(uint256 lpSeed, uint256 idSeed, uint256 amountSeed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Open) return;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        (uint160 sL, uint160 sU) = _sqrt(s);
        uint256 tokens = 1200e18 + amountSeed % 2500e18;
        uint128 l = b0 ? LiquidityAmounts.getLiquidityForAmount0(sL, sU, tokens) : LiquidityAmounts.getLiquidityForAmount1(sL, sU, tokens);
        if (l == 0 || _baseOf(s.liquidity + l, sL, sU) > s.maxBase) return;
        address lp = lps[lpSeed % 2];
        vm.prank(lp);
        try hook.deposit(id, l, type(uint256).max) {
            if (!everLp[id][lp]) {
                everLp[id][lp] = true;
                lpCount[id]++;
            }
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
        vm.prank(lp);
        try hook.withdraw(id, amount) {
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
            (,,, uint256 strikeForAll,) = hook.quote(id);
            sellable = strikeForAll >= hook.minLotQuote();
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
        uint256 id = _active(idSeed);
        if (id != 0 && hook.phase(id) != IRangeCall.Phase.Auction) id = _otherActive(id);
        if (id == 0 || hook.phase(id) != IRangeCall.Phase.Auction) return;
        RangeCallHook.Series memory s = hook.harnessSeries(id);
        int24 tick = _tick();
        int256 d = b0 ? int256(s.tickLower) - tick : int256(tick) - s.tickUpper;
        if (d < 50) return;
        uint256 q0 = _bal(quote, bidder);
        vm.prank(bidder);
        try hook.bid(id, type(uint256).max, address(buyer)) {
            ghostQuote[id] += q0 - _bal(quote, bidder);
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
        try buyer.exercise(id, baseToBuy, 0, type(uint256).max, data) {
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
            counts[uint256(Action.Claim)]++;
        } catch (bytes memory err) {
            _fail("claim", err);
        }
    }

    /// @notice Anyone closes a void or lapsed series.
    /// @param idSeed Picks the watch entry.
    function close(uint256 idSeed) external synced {
        uint256 id = _active(idSeed);
        if (id == 0) return;
        IRangeCall.Phase p = hook.phase(id);
        if (p != IRangeCall.Phase.Void && p != IRangeCall.Phase.Lapsed) return;
        try hook.close(id) {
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
        if (hook.harnessSeries(id).status < IRangeCall.Status.Exercised) return;
        address lp = lps[lpSeed % 2];
        (uint128 shares,) = hook.sharesOf(id, lp);
        if (shares == 0) return;
        (uint256 b, uint256 q) = (_bal(base, lp), _bal(quote, lp));
        vm.prank(lp);
        try hook.redeem(id) {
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
                } else if (s.status >= IRangeCall.Status.Exercised) {
                    ghostBase[id] += s.lpBase;
                    ghostQuote[id] += s.lpQuote + (s.status == IRangeCall.Status.KnockedOut ? s.claimFunded : 0);
                    closureHash[id] = closureOf(s);
                }
                known[id] = s.status;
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
                s.closedAt
            )
        );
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
