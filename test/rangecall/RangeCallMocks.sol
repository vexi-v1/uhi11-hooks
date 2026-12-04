// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallReceipts} from "../../src/rangecall/RangeCallExerciseLens.sol";
import {IRangeCallCallback} from "../../src/rangecall/IRangeCallCallback.sol";

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {TransientStateLibrary} from "v4-core/src/libraries/TransientStateLibrary.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {CurrencySettler} from "v4-core/test/utils/CurrencySettler.sol";
import {ERC20} from "solmate/src/tokens/ERC20.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";

/// @title RangeCallMockVenue
/// @notice Test-only market outside the pool that buys base for quote at a fixed price.
contract RangeCallMockVenue {
    /// @notice Token the venue buys.
    ERC20 public immutable baseToken;
    /// @notice Token the venue pays.
    ERC20 public immutable quoteToken;
    /// @notice Quote paid per 1e18 base.
    uint256 public immutable priceE18;

    /// @notice Creates the venue.
    /// @param base_ Base token.
    /// @param quote_ Quote token.
    /// @param priceE18_ Quote paid per 1e18 base.
    constructor(ERC20 base_, ERC20 quote_, uint256 priceE18_) {
        baseToken = base_;
        quoteToken = quote_;
        priceE18 = priceE18_;
    }

    /// @notice Buys `baseIn` base from the caller (pulled with `transferFrom`) and pays quote at the fixed price.
    /// @param baseIn Base sold by the caller.
    /// @return quoteOut Quote paid to the caller.
    function sell(uint256 baseIn) external returns (uint256 quoteOut) {
        baseToken.transferFrom(msg.sender, address(this), baseIn);
        quoteOut = baseIn * priceE18 / 1e18;
        quoteToken.transfer(msg.sender, quoteOut);
    }
}

/// @title RangeCallMockBuyer
/// @notice Test-only holder contract. It exercises through `onExercise` and, inside the callback, sells the
///         delivered base to the venue or into the pool itself, buys base from the pool, refuses to pay, or
///         tries to re-enter the hook. It records what it observed inside the callback.
contract RangeCallMockBuyer is IRangeCallCallback {
    using TransientStateLibrary for IPoolManager;

    /// @notice What the callback does.
    enum Mode {
        Nothing,
        SellVenue,
        SellPool,
        BuyUp,
        Refuse,
        Reenter,
        SwapNoSettle
    }

    /// @notice Re-entry targets for `Mode.Reenter`.
    enum Target {
        ExerciseSame,
        ExerciseOther,
        Claim,
        Redeem,
        ClaimPremium,
        Close,
        Bid,
        Deposit,
        Withdraw,
        OpenSeries,
        Unlock
    }

    /// @notice The RangeCall hook.
    IRangeCall public immutable hook;
    /// @notice The PoolManager.
    IPoolManager public immutable manager;
    /// @notice Base currency of the hook.
    Currency public immutable base;
    /// @notice Quote currency of the hook.
    Currency public immutable quote;
    /// @notice Token order of the hook.
    bool public immutable baseIsCurrency0;
    /// @notice Venue used by `Mode.SellVenue`.
    RangeCallMockVenue public venue;
    PoolKey internal key;

    /// @notice Number of `onExercise` calls.
    uint256 public calls;
    /// @notice Series id seen by the last `onExercise`.
    uint256 public seenId;
    /// @notice `baseBought` seen by the last `onExercise`.
    uint256 public seenBaseBought;
    /// @notice `quoteOwed` seen by the last `onExercise`.
    uint256 public seenOwed;
    /// @notice `claimAmount` seen by the last `onExercise`.
    uint256 public seenClaim;
    /// @notice Base balance of the buyer when `onExercise` started.
    uint256 public baseAtCallback;
    /// @notice Quote balance of the buyer when `onExercise` started.
    uint256 public quoteAtCallback;
    /// @notice The hook's quote delta on the PoolManager before the callback's own action.
    int256 public hookQuoteDeltaBefore;
    /// @notice The hook's quote delta on the PoolManager after the callback's own action.
    int256 public hookQuoteDeltaAfter;
    /// @notice Quote the callback's sale returned.
    uint256 public saleProceeds;

    /// @notice Creates the buyer.
    /// @param hook_ The RangeCall hook.
    /// @param manager_ The PoolManager.
    /// @param baseIsCurrency0_ Token order of the hook.
    constructor(IRangeCall hook_, IPoolManager manager_, bool baseIsCurrency0_) {
        hook = hook_;
        manager = manager_;
        baseIsCurrency0 = baseIsCurrency0_;
        PoolKey memory k = hook_.poolKey();
        key = k;
        (base, quote) = baseIsCurrency0_ ? (k.currency0, k.currency1) : (k.currency1, k.currency0);
    }

    /// @notice Sets the venue used by `Mode.SellVenue`.
    /// @param venue_ The venue.
    function setVenue(RangeCallMockVenue venue_) external {
        venue = venue_;
    }

    /// @notice Calls `exercise` on the hook as the holder.
    /// @param id Series id.
    /// @param baseToBuy Most base to buy.
    /// @param minClaim Smallest acceptable claim.
    /// @param maxStrike Largest acceptable strike payment.
    /// @param data Callback data: `abi.encode(Mode, uint256 param)`, or empty for no callback.
    /// @return baseBought Base bought.
    /// @return strikePaid Strike paid.
    /// @return claimAmount Claim.
    function exercise(uint256 id, uint128 baseToBuy, uint256 minClaim, uint256 maxStrike, bytes calldata data)
        external
        returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount)
    {
        return hook.exercise(id, baseToBuy, minClaim, maxStrike, data);
    }

    /// @notice Calls `claim` on the hook as the holder of a knocked-out right.
    /// @param id Series id.
    /// @return amount Quote paid.
    function claim(uint256 id) external returns (uint256 amount) {
        return hook.claim(id);
    }

    /// @notice Approves the hook for `amount` quote (for an exercise without a callback).
    /// @param amount Allowance.
    function approveQuote(uint256 amount) external {
        ERC20(Currency.unwrap(quote)).approve(address(hook), amount);
    }

    /// @inheritdoc IRangeCallCallback
    function onExercise(uint256 id, uint256 baseBought, uint256 quoteOwed, uint256 claimAmount, bytes calldata data)
        external
    {
        require(msg.sender == address(hook), "not the hook");
        calls++;
        seenId = id;
        seenBaseBought = baseBought;
        seenOwed = quoteOwed;
        seenClaim = claimAmount;
        baseAtCallback = _balance(base);
        quoteAtCallback = _balance(quote);
        (Mode mode, uint256 param) = abi.decode(data, (Mode, uint256));
        hookQuoteDeltaBefore = manager.currencyDelta(address(hook), quote);
        if (mode == Mode.SellVenue) {
            ERC20(Currency.unwrap(base)).approve(address(venue), baseBought);
            saleProceeds = venue.sell(baseBought);
        } else if (mode == Mode.SellPool) {
            saleProceeds = _sellBase(baseBought);
        } else if (mode == Mode.BuyUp) {
            _buyBase(uint160(param));
        } else if (mode == Mode.Reenter) {
            _reenter(Target(param >> 128), uint128(param));
        } else if (mode == Mode.SwapNoSettle) {
            // Buys base with `param` quote and never settles: the buyer's own delta stays open.
            manager.swap(
                key,
                SwapParams(!baseIsCurrency0, -int256(param), baseIsCurrency0 ? TickMath.MAX_SQRT_PRICE - 1 : TickMath.MIN_SQRT_PRICE + 1),
                ""
            );
        }
        hookQuoteDeltaAfter = manager.currencyDelta(address(hook), quote);
        if (mode != Mode.Refuse) ERC20(Currency.unwrap(quote)).approve(address(hook), quoteOwed);
    }

    /// @dev Sells `amount` base into the pool, directly on the PoolManager the hook has unlocked.
    function _sellBase(uint256 amount) internal returns (uint256 quoteOut) {
        bool zeroForOne = baseIsCurrency0;
        BalanceDelta d = manager.swap(
            key,
            SwapParams(zeroForOne, -int256(amount), zeroForOne ? TickMath.MIN_SQRT_PRICE + 1 : TickMath.MAX_SQRT_PRICE - 1),
            ""
        );
        (int128 baseDelta, int128 quoteDelta) = zeroForOne ? (d.amount0(), d.amount1()) : (d.amount1(), d.amount0());
        CurrencySettler.settle(base, manager, address(this), uint256(-int256(baseDelta)), false);
        quoteOut = uint256(int256(quoteDelta));
        manager.take(quote, address(this), quoteOut);
    }

    /// @dev Buys base from the pool with the buyer's own quote until sqrt price `limit`.
    function _buyBase(uint160 limit) internal {
        bool zeroForOne = !baseIsCurrency0;
        BalanceDelta d = manager.swap(key, SwapParams(zeroForOne, -1e36, limit), "");
        (int128 baseDelta, int128 quoteDelta) =
            baseIsCurrency0 ? (d.amount0(), d.amount1()) : (d.amount1(), d.amount0());
        CurrencySettler.settle(quote, manager, address(this), uint256(-int256(quoteDelta)), false);
        manager.take(base, address(this), uint256(int256(baseDelta)));
    }

    /// @dev One re-entry attempt; its revert bubbles up through the hook.
    function _reenter(Target t, uint256 id) internal {
        if (t == Target.ExerciseSame) hook.exercise(seenId, type(uint128).max, 0, type(uint256).max, "");
        else if (t == Target.ExerciseOther) hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        else if (t == Target.Claim) hook.claim(id);
        else if (t == Target.Redeem) hook.redeem(id);
        else if (t == Target.ClaimPremium) hook.claimPremium(id);
        else if (t == Target.Close) hook.close(id);
        else if (t == Target.Bid) hook.bid(id, type(uint256).max, address(this));
        else if (t == Target.Deposit) hook.deposit(id, 1, type(uint256).max);
        else if (t == Target.Withdraw) hook.withdraw(id, 1);
        else if (t == Target.OpenSeries) hook.openSeries(200, 690, uint40(block.timestamp + 1 hours), uint40(block.timestamp + 2 hours), uint40(block.timestamp + 3 hours), 20, 1);
        else manager.unlock("");
    }

    function _balance(Currency c) internal view returns (uint256) {
        return ERC20(Currency.unwrap(c)).balanceOf(address(this));
    }
}

/// @title RangeCallProbeRouter
/// @notice Test-only swap router that reads the hook's PoolManager delta right after `swap` returns, inside its
///         own unlock, then settles from the payer and takes to the payer.
contract RangeCallProbeRouter is IUnlockCallback {
    using TransientStateLibrary for IPoolManager;

    /// @notice The PoolManager.
    IPoolManager public immutable manager;
    /// @notice The hook whose delta is read.
    address public immutable hook;
    /// @notice The hook's delta in currency0 right after the last swap.
    int256 public hookDelta0;
    /// @notice The hook's delta in currency1 right after the last swap.
    int256 public hookDelta1;

    /// @notice Creates the router.
    /// @param manager_ The PoolManager.
    /// @param hook_ The hook whose delta is read.
    constructor(IPoolManager manager_, address hook_) {
        manager = manager_;
        hook = hook_;
    }

    /// @notice Swaps for the caller, who must have approved this router for the input currency.
    /// @param key Pool key.
    /// @param params Swap parameters.
    /// @return delta The swapper's balance delta.
    function swap(PoolKey memory key, SwapParams memory params) external returns (BalanceDelta delta) {
        delta = abi.decode(manager.unlock(abi.encode(msg.sender, key, params)), (BalanceDelta));
    }

    /// @inheritdoc IUnlockCallback
    function unlockCallback(bytes calldata raw) external returns (bytes memory) {
        require(msg.sender == address(manager), "not the manager");
        (address payer, PoolKey memory key, SwapParams memory params) = abi.decode(raw, (address, PoolKey, SwapParams));
        BalanceDelta d = manager.swap(key, params, "");
        hookDelta0 = manager.currencyDelta(hook, key.currency0);
        hookDelta1 = manager.currencyDelta(hook, key.currency1);
        _resolve(key.currency0, payer, d.amount0());
        _resolve(key.currency1, payer, d.amount1());
        return abi.encode(d);
    }

    function _resolve(Currency c, address payer, int128 amount) internal {
        if (amount < 0) CurrencySettler.settle(c, manager, payer, uint256(-int256(amount)), false);
        else if (amount > 0) manager.take(c, payer, uint256(int256(amount)));
    }
}

/// @title RangeCallDonor
/// @notice Test-only stranger that gives the hook PoolManager claims without calling the hook: it mints claims
///         to the hook inside its own unlock, and mints claims to itself and moves them with an ERC-6909
///         `transfer` (fact F19).
contract RangeCallDonor is IUnlockCallback {
    /// @notice The PoolManager.
    IPoolManager public immutable manager;

    /// @notice Creates the donor.
    /// @param manager_ The PoolManager.
    constructor(IPoolManager manager_) {
        manager = manager_;
    }

    /// @notice Pays `minted + transferred` of `c` into the PoolManager, mints `minted` claims to `to`, mints
    ///         `transferred` claims to itself and transfers them to `to`.
    /// @param c Currency.
    /// @param to Receiver of the claims.
    /// @param minted Claims minted to `to` directly.
    /// @param transferred Claims moved to `to` with an ERC-6909 transfer.
    function donate(Currency c, address to, uint256 minted, uint256 transferred) external {
        manager.unlock(abi.encode(c, to, minted, transferred));
        manager.transfer(to, c.toId(), transferred);
    }

    /// @inheritdoc IUnlockCallback
    function unlockCallback(bytes calldata raw) external returns (bytes memory) {
        require(msg.sender == address(manager), "not the manager");
        (Currency c, address to, uint256 minted, uint256 transferred) = abi.decode(raw, (Currency, address, uint256, uint256));
        CurrencySettler.settle(c, manager, address(this), minted + transferred, false);
        manager.mint(to, c.toId(), minted);
        manager.mint(address(this), c.toId(), transferred);
        return "";
    }
}

/// @title RangeCallLaggingTrader
/// @notice Test-only trader for known limit 7: in one transaction it bids on a series, moves this pool into
///         the range with a swap, and exercises with the push-proof call.
contract RangeCallLaggingTrader {
    /// @notice Runs the three steps; the caller must have funded this contract with both tokens.
    /// @param hook The RangeCall hook.
    /// @param router The swap router.
    /// @param id Series id.
    /// @param zeroForOne Direction of the swap that raises the document price.
    /// @param limit Sqrt price where the swap stops.
    /// @return premium Premium paid.
    function run(IRangeCall hook, PoolSwapTest router, uint256 id, bool zeroForOne, uint160 limit)
        external
        returns (uint256 premium)
    {
        PoolKey memory k = hook.poolKey();
        ERC20(Currency.unwrap(k.currency0)).approve(address(hook), type(uint256).max);
        ERC20(Currency.unwrap(k.currency1)).approve(address(hook), type(uint256).max);
        ERC20(Currency.unwrap(k.currency0)).approve(address(router), type(uint256).max);
        ERC20(Currency.unwrap(k.currency1)).approve(address(router), type(uint256).max);
        premium = hook.bid(id, type(uint256).max, address(this));
        router.swap(k, SwapParams(zeroForOne, -1e30, limit), PoolSwapTest.TestSettings(false, false), "");
        hook.exercise(id, type(uint128).max, 0, RangeCallReceipts.read(hook, id).notionalQuote, "");
    }
}

/// @title RangeCallDipBidder
/// @notice Test-only bidder for known limit 3: in one transaction it sells base to move this pool away from
///         the strike, bids, and buys the same base back.
contract RangeCallDipBidder {
    using PoolIdLibrary for PoolKey;

    /// @notice Quote received for the base sold.
    uint256 public quoteIn;
    /// @notice Quote paid to buy the base back.
    uint256 public quoteOut;
    /// @notice Base sold, and bought back.
    uint256 public baseSold;
    /// @notice Pool tick right after the dip, when the bid is placed.
    int24 public tickAtBid;

    /// @notice Runs the three steps; the caller must have funded this contract with both tokens.
    /// @param hook The RangeCall hook.
    /// @param manager The PoolManager.
    /// @param router The swap router.
    /// @param id Series id.
    /// @param sellIsZeroForOne Direction of a swap that sells base.
    /// @param dipLimit Sqrt price where the dip stops.
    /// @return premium Premium paid.
    function run(
        IRangeCall hook,
        IPoolManager manager,
        PoolSwapTest router,
        uint256 id,
        bool sellIsZeroForOne,
        uint160 dipLimit
    ) external returns (uint256 premium) {
        PoolKey memory k = hook.poolKey();
        ERC20(Currency.unwrap(k.currency0)).approve(address(hook), type(uint256).max);
        ERC20(Currency.unwrap(k.currency1)).approve(address(hook), type(uint256).max);
        ERC20(Currency.unwrap(k.currency0)).approve(address(router), type(uint256).max);
        ERC20(Currency.unwrap(k.currency1)).approve(address(router), type(uint256).max);
        BalanceDelta d =
            router.swap(k, SwapParams(sellIsZeroForOne, -1e30, dipLimit), PoolSwapTest.TestSettings(false, false), "");
        (int128 baseD, int128 quoteD) = sellIsZeroForOne ? (d.amount0(), d.amount1()) : (d.amount1(), d.amount0());
        baseSold = uint256(-int256(baseD));
        quoteIn = uint256(int256(quoteD));
        (, tickAtBid,,) = StateLibrary.getSlot0(manager, k.toId());
        premium = hook.bid(id, type(uint256).max, address(this));
        d = router.swap(
            k,
            SwapParams(
                !sellIsZeroForOne,
                int256(baseSold),
                sellIsZeroForOne ? TickMath.MAX_SQRT_PRICE - 1 : TickMath.MIN_SQRT_PRICE + 1
            ),
            PoolSwapTest.TestSettings(false, false),
            ""
        );
        (baseD, quoteD) = sellIsZeroForOne ? (d.amount0(), d.amount1()) : (d.amount1(), d.amount0());
        require(uint256(int256(baseD)) == baseSold, "bought back exactly");
        quoteOut = uint256(-int256(quoteD));
    }
}
