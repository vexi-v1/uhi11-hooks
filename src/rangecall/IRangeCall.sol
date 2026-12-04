// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {PoolKey} from "v4-core/src/types/PoolKey.sol";

/// @title IRangeCall
/// @notice The external interface of the RangeCall hook: LPs place base tokens in a hook-owned sell range
///         above the pool price, the hook auctions one transferable purchase right over that range, and the
///         range keeps serving swaps until the right is exercised, knocked out, or lapses.
/// @dev The right itself is an ERC-6909 token of supply one per series id; its functions and events are part
///      of this interface as well.
interface IRangeCall {
    // ------------------------------------------------------------------------------------------------
    // Types
    // ------------------------------------------------------------------------------------------------

    /// @notice Stored status of a series.
    enum Status {
        None,
        PreSale,
        Live,
        Exercised,
        KnockedOut,
        Expired,
        Unsold
    }

    /// @notice Phase of a series as returned by `phase`: the stored status refined by time and staleness.
    enum Phase {
        None,
        Open,
        Auction,
        Void,
        Live,
        Lapsed,
        Exercised,
        KnockedOut,
        Expired,
        Unsold
    }

    /// @notice Per-series result for the LPs and the holder.
    struct Receipt {
        Status status;
        address curator;
        int24 tickLower;
        int24 tickUpper;
        uint40 expiry;
        uint128 liquidity;
        uint256 base0;
        uint256 notionalQuote;
        uint256 premium;
        uint256 claimFunded;
        bool claimPaid;
        uint256 baseBought;
        uint256 strikePaid;
        uint256 lpBase;
        uint256 lpQuote;
        uint256 feeBase;
        uint256 feeQuote;
        uint160 closeSqrtPriceX96;
        uint40 closedAt;
        int256 lpVsPlain;
        uint256 escrow;
        uint128 floorLiquidity;
    }

    // ------------------------------------------------------------------------------------------------
    // Events
    // ------------------------------------------------------------------------------------------------

    /// @notice A curator opened a series.
    /// @param id Series id.
    /// @param curator The curator that opened it.
    /// @param tickLower Lower pool tick of the range.
    /// @param tickUpper Upper pool tick of the range.
    /// @param auctionStart Start of the auction, unix seconds.
    /// @param auctionEnd End of the auction, unix seconds.
    /// @param expiry Expiry of the right, unix seconds.
    /// @param reserveBps Reserve price in basis points of the notional.
    /// @param maxBase Largest base amount the series accepts.
    event SeriesOpened(
        uint256 indexed id,
        address indexed curator,
        int24 tickLower,
        int24 tickUpper,
        uint40 auctionStart,
        uint40 auctionEnd,
        uint40 expiry,
        uint16 reserveBps,
        uint128 maxBase
    );

    /// @notice An LP added liquidity to a series.
    /// @param id Series id.
    /// @param lp The LP.
    /// @param liquidity Liquidity units added, equal to the shares received.
    /// @param baseIn Base paid by the LP.
    event Deposited(uint256 indexed id, address indexed lp, uint128 liquidity, uint256 baseIn);

    /// @notice An LP removed liquidity from a series before the auction.
    /// @param id Series id.
    /// @param lp The LP.
    /// @param liquidity Liquidity units removed, equal to the shares burned.
    /// @param baseOut Base paid to the LP.
    event Withdrawn(uint256 indexed id, address indexed lp, uint128 liquidity, uint256 baseOut);

    /// @notice A swap entered the range of an unsold series; it can no longer be sold.
    /// @param id Series id.
    /// @param tick Pool tick after the swap.
    event RangeEntered(uint256 indexed id, int24 tick);

    /// @notice The right of a series was sold.
    /// @param id Series id.
    /// @param bidder The account that paid.
    /// @param to The receiver of the right.
    /// @param premium Quote paid.
    /// @param base0 Base backing the right.
    /// @param notionalQuote Strike value of `base0`.
    event Sold(
        uint256 indexed id,
        address indexed bidder,
        address indexed to,
        uint256 premium,
        uint256 base0,
        uint256 notionalQuote
    );

    /// @notice An LP claimed its share of the premium.
    /// @param id Series id.
    /// @param lp The LP.
    /// @param amount Quote paid.
    event PremiumClaimed(uint256 indexed id, address indexed lp, uint256 amount);

    /// @notice The holder exercised the right.
    /// @param id Series id.
    /// @param holder The holder.
    /// @param baseBought Base bought at the strike.
    /// @param strikePaid Quote paid for `baseBought`.
    /// @param claimAmount Cash claim paid to the holder.
    /// @param sqrtPriceX96 Pool price at the exercise.
    event Exercised(
        uint256 indexed id,
        address indexed holder,
        uint256 baseBought,
        uint256 strikePaid,
        uint256 claimAmount,
        uint160 sqrtPriceX96
    );

    /// @notice A swap filled the whole range of a live series; the position was removed and the claim set aside.
    /// @param id Series id.
    /// @param claimFunded Quote set aside for the holder.
    /// @param sqrtPriceX96 Pool price at the knock-out.
    event KnockedOut(uint256 indexed id, uint256 claimFunded, uint160 sqrtPriceX96);

    /// @notice The holder of a knocked-out right withdrew the claim.
    /// @param id Series id.
    /// @param holder The holder.
    /// @param amount Quote paid.
    event ClaimPaid(uint256 indexed id, address indexed holder, uint256 amount);

    /// @notice An unsold or lapsed series was closed and its position returned to the LPs.
    /// @param id Series id.
    /// @param status `Unsold` or `Expired`.
    /// @param lpBase Base pot of the LPs.
    /// @param lpQuote Quote pot of the LPs.
    /// @param sqrtPriceX96 Pool price at the closure.
    event Closed(uint256 indexed id, Status status, uint256 lpBase, uint256 lpQuote, uint160 sqrtPriceX96);

    /// @notice The floor of a knocked-out series was settled: the holder bought part of it at the strike and
    ///         the rest went to the LPs.
    /// @param id Series id.
    /// @param baseBought Floor base bought by the holder.
    /// @param toLps Floor base added to the LPs' base pot.
    event FloorSettled(uint256 indexed id, uint256 baseBought, uint256 toLps);

    /// @notice An LP redeemed its share of a closed series.
    /// @param id Series id.
    /// @param lp The LP.
    /// @param baseOut Base paid.
    /// @param quoteOut Quote paid, premium included.
    event Redeemed(uint256 indexed id, address indexed lp, uint256 baseOut, uint256 quoteOut);

    /// @notice ERC-6909 transfer of a right.
    /// @param caller The account that called the transfer.
    /// @param from Previous owner, zero on mint.
    /// @param to New owner, zero on burn.
    /// @param id Series id.
    /// @param amount Always 1.
    event Transfer(address caller, address indexed from, address indexed to, uint256 indexed id, uint256 amount);

    /// @notice ERC-6909 operator approval.
    /// @param owner The owner.
    /// @param spender The operator.
    /// @param approved Whether the operator is approved.
    event OperatorSet(address indexed owner, address indexed spender, bool approved);

    /// @notice ERC-6909 allowance approval.
    /// @param owner The owner.
    /// @param spender The spender.
    /// @param id Series id.
    /// @param amount Allowance.
    event Approval(address indexed owner, address indexed spender, uint256 indexed id, uint256 amount);

    // ------------------------------------------------------------------------------------------------
    // Errors
    // ------------------------------------------------------------------------------------------------

    /// @notice The caller is not the curator.
    error NotCurator();
    /// @notice Ticks are unordered, not multiples of the tick spacing, or outside the usable range.
    error InvalidTicks();
    /// @notice The range width is outside the allowed bounds.
    error InvalidWidth();
    /// @notice The range is too close to the current pool price.
    error TooCloseToPrice();
    /// @notice The auction or expiry times are outside the allowed bounds.
    error InvalidSchedule();
    /// @notice The reserve is outside the allowed bounds.
    error InvalidReserve();
    /// @notice Both watch entries are taken.
    error TooManySeries();
    /// @notice The series is not in a phase that allows the call.
    /// @param current The phase of the series.
    error WrongPhase(Phase current);
    /// @notice The deposit would take the series above its `maxBase`.
    error LotTooLarge();
    /// @notice The deposit costs more base than the caller allowed.
    error BaseInAboveMax();
    /// @notice Withdrawals are closed for this series.
    error WithdrawClosed();
    /// @notice The LP holds fewer shares than requested.
    error InsufficientShares();
    /// @notice The range was entered before the sale; the auction is void.
    error AuctionVoid();
    /// @notice Fees accrued inside the range since the last deposit or withdrawal.
    error RangeTraded();
    /// @notice The pool tick is too close to the strike for a bid.
    error TooCloseToStrike();
    /// @notice The lot is below the minimum lot.
    error LotTooSmall();
    /// @notice The auction price exceeds the bidder's maximum.
    error PriceAboveMax();
    /// @notice The caller does not own the right.
    error NotHolder();
    /// @notice The cash claim is below the caller's minimum.
    error ClaimBelowMin();
    /// @notice The strike payment exceeds the caller's maximum.
    error StrikeAboveMax();
    /// @notice The exercise would deliver fewer base units than the holder requires.
    error BaseBelowMin();
    /// @notice The exercise would move nothing.
    error NothingToExercise();
    /// @notice The caller holds no shares of the series.
    error NoShares();
    /// @notice The premium share was already paid.
    error AlreadyPaid();
    /// @notice A settlement did not receive exactly the expected amount.
    error PaymentMismatch();
    /// @notice The PoolManager reported amounts the hook did not expect.
    error UnexpectedDelta();
    /// @notice The hook serves only the pool its constructor created.
    error PoolBound();
    /// @notice A pool currency is unsupported (native currency).
    error UnsupportedCurrency();
    /// @notice The fee is zero, dynamic, or too large.
    error InvalidFee();
    /// @notice The minimum lot is below `MIN_LOT_QUOTE_FLOOR`.
    error InvalidMinLot();
    /// @notice An address argument is zero.
    error ZeroAddress();
    /// @notice An amount argument is zero.
    error ZeroAmount();
    /// @notice A right transfer amount is not exactly one.
    error InvalidRightAmount();
    /// @notice The right cannot be transferred in the series' current phase.
    error RightNotTransferable();
    /// @notice A state-changing entry point was re-entered.
    error Reentrancy();
    /// @notice The constructor's floor is above 10,000 basis points.
    error InvalidFloor();
    /// @notice The floor of a knocked-out series is still exercisable; LPs redeem after expiry.
    error FloorPending();

    // ------------------------------------------------------------------------------------------------
    // State-changing functions
    // ------------------------------------------------------------------------------------------------

    /// @notice Opens a series. Curator only.
    /// @param tickLower Lower pool tick of the range.
    /// @param tickUpper Upper pool tick of the range.
    /// @param auctionStart Start of the auction; deposits are possible before it.
    /// @param auctionEnd End of the auction.
    /// @param expiry Expiry of the right.
    /// @param reserveBps Reserve price in basis points of the notional.
    /// @param maxBase Largest base amount the series accepts.
    /// @return id The new series id.
    function openSeries(
        int24 tickLower,
        int24 tickUpper,
        uint40 auctionStart,
        uint40 auctionEnd,
        uint40 expiry,
        uint16 reserveBps,
        uint128 maxBase
    ) external returns (uint256 id);

    /// @notice Adds `liquidity` to the series' position; the caller pays the base and receives shares. All
    ///         of it goes into the range: nothing is held back for the floor before the right is sold.
    /// @param id Series id.
    /// @param liquidity Liquidity units to add.
    /// @param maxBaseIn Most base the caller pays.
    /// @return baseIn Base paid.
    function deposit(uint256 id, uint128 liquidity, uint256 maxBaseIn) external returns (uint256 baseIn);

    /// @notice Removes `liquidity` of the caller's shares from the series before the withdrawal cut-off.
    /// @param id Series id.
    /// @param liquidity Liquidity units to remove.
    /// @return baseOut Base paid to the caller.
    function withdraw(uint256 id, uint128 liquidity) external returns (uint256 baseOut);

    /// @notice Buys the right of a series in its auction. The same call moves the floor's share of the
    ///         liquidity out of the range and holds its base for the holder; if the removal does not return
    ///         exactly that base, the whole call reverts and no premium is taken.
    /// @param id Series id.
    /// @param maxPrice Most quote the caller pays.
    /// @param to Receiver of the right.
    /// @return price Quote paid.
    function bid(uint256 id, uint256 maxPrice, address to) external returns (uint256 price);

    /// @notice Pays the caller its share of the premium of a sold series, once.
    /// @param id Series id.
    /// @return amount Quote paid.
    function claimPremium(uint256 id) external returns (uint256 amount);

    /// @notice Exercises the right of a live series. Holder only.
    /// @param id Series id.
    /// @param baseToBuy Most base to buy at the strike.
    /// @param minClaim Smallest acceptable cash claim.
    /// @param maxStrike Largest acceptable strike payment.
    /// @param data If non-empty, passed to `onExercise` on the caller before payment is collected.
    /// @return baseBought Base bought.
    /// @return strikePaid Quote paid for it.
    /// @return claimAmount Cash claim.
    function exercise(uint256 id, uint128 baseToBuy, uint256 minClaim, uint256 maxStrike, bytes calldata data)
        external
        returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount);

    /// @notice Exercises with an additional minimum on the base tokens delivered.
    function exerciseWithMinBase(
        uint256 id, uint128 baseToBuy, uint128 minBaseBought, uint256 minClaim, uint256 maxStrike, bytes calldata data
    ) external returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount);

    /// @notice Pays the claim of a knocked-out right to its holder.
    /// @param id Series id.
    /// @return amount Quote paid.
    function claim(uint256 id) external returns (uint256 amount);

    /// @notice Closes a void or lapsed series and returns its position to the LPs.
    /// @param id Series id.
    function close(uint256 id) external;

    /// @notice Pays the caller its share of a closed series, including any unclaimed premium.
    /// @param id Series id.
    /// @return baseOut Base paid.
    /// @return quoteOut Quote paid.
    function redeem(uint256 id) external returns (uint256 baseOut, uint256 quoteOut);

    // ------------------------------------------------------------------------------------------------
    // ERC-6909 (the right)
    // ------------------------------------------------------------------------------------------------

    /// @notice ERC-6909 balance: 1 if `owner` holds right `id`, otherwise 0.
    /// @param owner The account.
    /// @param id Series id.
    /// @return amount The balance.
    function balanceOf(address owner, uint256 id) external view returns (uint256 amount);

    /// @notice ERC-6909 allowance.
    /// @param owner The owner.
    /// @param spender The spender.
    /// @param id Series id.
    /// @return amount The allowance.
    function allowance(address owner, address spender, uint256 id) external view returns (uint256 amount);

    /// @notice ERC-6909 operator status.
    /// @param owner The owner.
    /// @param spender The operator.
    /// @return approved Whether the operator is approved.
    function isOperator(address owner, address spender) external view returns (bool approved);

    /// @notice ERC-6909 transfer of the caller's right.
    /// @param receiver The receiver.
    /// @param id Series id.
    /// @param amount Must be 1.
    /// @return success Always true.
    function transfer(address receiver, uint256 id, uint256 amount) external returns (bool success);

    /// @notice ERC-6909 transfer by an owner, operator or spender.
    /// @param sender The owner.
    /// @param receiver The receiver.
    /// @param id Series id.
    /// @param amount Must be 1.
    /// @return success Always true.
    function transferFrom(address sender, address receiver, uint256 id, uint256 amount)
        external
        returns (bool success);

    /// @notice ERC-6909 allowance approval.
    /// @param spender The spender.
    /// @param id Series id.
    /// @param amount Allowance.
    /// @return success Always true.
    function approve(address spender, uint256 id, uint256 amount) external returns (bool success);

    /// @notice ERC-6909 operator approval.
    /// @param operator The operator.
    /// @param approved Whether the operator is approved.
    /// @return success Always true.
    function setOperator(address operator, bool approved) external returns (bool success);

    /// @notice ERC-165 support: ERC-165 and ERC-6909.
    /// @param interfaceId The interface id.
    /// @return supported Whether the interface is supported.
    function supportsInterface(bytes4 interfaceId) external view returns (bool supported);

    // ------------------------------------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------------------------------------

    /// @notice Phase of a series.
    /// @param id Series id.
    /// @return The phase.
    function phase(uint256 id) external view returns (Phase);

    /// @notice What an auction bid or an exercise would find in this block.
    /// @param id Series id.
    /// @return price Auction price now, 0 outside the auction window.
    /// @return claimNow Cash claim an exercise would pay now.
    /// @return baseNow Base an exercise could buy: the base left in the range plus the floor. Before the
    ///         sale, the base in the range, part of which the sale turns into the floor.
    /// @return strikeForAll Strike payment for `baseNow`.
    /// @return untouched Whether the series is not stale.
    function quote(uint256 id)
        external
        view
        returns (uint256 price, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched);

    /// @notice The raw storage slots of a series, in the order of the hook's `Series` struct. The
    ///         `RangeCallExerciseLens` decodes them into a `Receipt`.
    /// @param id Series id.
    /// @return The fourteen slots.
    function seriesSlots(uint256 id) external view returns (bytes32[14] memory);

    /// @notice Shares of an LP in a series.
    /// @param id Series id.
    /// @param lp The LP.
    /// @return shares Liquidity units owned.
    /// @return premiumClaimed Whether the LP claimed its premium.
    function sharesOf(uint256 id, address lp) external view returns (uint128 shares, bool premiumClaimed);

    /// @notice The key of the single pool this hook serves.
    /// @return The pool key.
    function poolKey() external view returns (PoolKey memory);

    /// @notice Series ids in the two watch entries, 0 for a free entry.
    /// @return id0 Series in entry 0.
    /// @return id1 Series in entry 1.
    function activeSeries() external view returns (uint256 id0, uint256 id1);
}
