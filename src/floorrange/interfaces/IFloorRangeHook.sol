// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {PoolKey} from "v4-core/src/types/PoolKey.sol";

/// @title IFloorRangeHook
/// @notice Types, events, errors and functions of the FloorRange hook. LPs deposit into one hook-owned
///         range per term; one underwriter escrows the quote token needed to buy every base token the
///         range can hold at the floor price, and is paid a share of the range's swap fees.
interface IFloorRangeHook {
    /// @notice Phase of a term. It is a pure function of storage and the block timestamp.
    enum Phase {
        None,
        Deposit,
        Auction,
        Live,
        Expired,
        Settled,
        Void
    }

    /// @notice Parameters of `openTerm`.
    /// @param tickLower Lower tick of the range.
    /// @param tickUpper Upper tick of the range.
    /// @param depositEnd End of the deposit window (exclusive).
    /// @param auctionEnd End of the auction window (exclusive).
    /// @param expiry Last moment of cover (exclusive).
    /// @param minSharePips Fee share offered when the auction starts.
    /// @param maxSharePips Fee share the offer approaches at the end of the auction.
    /// @param maxLiquidity Cap on the term's total liquidity.
    /// @param minLiquidity Least total liquidity at `depositEnd`; below it the term is Void. At most
    ///        `maxLiquidity`; 0 means any non-zero total.
    struct TermParams {
        int24 tickLower;
        int24 tickUpper;
        uint40 depositEnd;
        uint40 auctionEnd;
        uint40 expiry;
        uint24 minSharePips;
        uint24 maxSharePips;
        uint128 maxLiquidity;
        uint128 minLiquidity;
    }

    /// @notice Storage of one term. Field order fixes the packing: the "hot" group (expiry to
    ///         totalShares, 240 bits) occupies exactly one slot because `afterSwap` reads it.
    struct Term {
        // config: one slot of 216 bits, then the two liquidity bounds in one slot
        int24 tickLower;
        int24 tickUpper;
        uint40 withdrawEnd;
        uint40 depositEnd;
        uint40 auctionEnd;
        uint24 minSharePips;
        uint24 maxSharePips;
        uint128 maxLiquidity;
        uint128 minLiquidity;
        // price
        uint256 floorPriceX96;
        // hot slot
        uint40 expiry;
        uint40 activatedAt;
        bool settled;
        int24 extremeTick;
        uint128 totalShares;
        // escrow
        address underwriter;
        uint24 sharePips;
        uint256 escrowTotal;
        // use
        uint256 escrowPaid;
        uint256 escrowReleased;
        uint256 baseBought;
        uint128 sharesExercised;
        // fees
        uint256 feesEarned0;
        uint256 feesEarned1;
        uint256 feesPaid0;
        uint256 feesPaid1;
        uint256 lpFeeGrowth0X128;
        uint256 lpFeeGrowth1X128;
        // settlement
        uint128 settledShares;
        bool underwriterClaimed;
        uint256 settledAmount0;
        uint256 settledAmount1;
    }

    /// @notice One LP's account in one term.
    /// @param shares Liquidity units owned.
    /// @param feeGrowth0LastX128 `lpFeeGrowth0X128` when fees were last paid to this LP.
    /// @param feeGrowth1LastX128 `lpFeeGrowth1X128` when fees were last paid to this LP.
    struct LpAccount {
        uint128 shares;
        uint256 feeGrowth0LastX128;
        uint256 feeGrowth1LastX128;
    }

    /// @notice The on-chain record of a term.
    struct TermRecord {
        uint40 activatedAt;
        bool settled;
        address underwriter;
        uint24 sharePips;
        uint256 escrowTotal;
        uint256 escrowPaid;
        uint256 escrowReleased;
        uint256 baseBought;
        uint128 sharesExercised;
        uint256 feesEarned0;
        uint256 feesEarned1;
        uint256 feesPaid0;
        uint256 feesPaid1;
        int24 extremeTick;
        bool floorReached;
    }

    // ------------------------------------------------------------------------------------------------
    // Events
    // ------------------------------------------------------------------------------------------------

    /// @notice A term was opened by the curator.
    /// @param termId Id of the new term.
    /// @param tickLower Lower tick of the range.
    /// @param tickUpper Upper tick of the range.
    /// @param floorPriceX96 Floor price, quote per base, times 2^96.
    /// @param depositEnd End of the deposit window.
    /// @param auctionEnd End of the auction window.
    /// @param expiry End of cover.
    /// @param minSharePips Fee share offered at the start of the auction.
    /// @param maxSharePips Fee share approached at the end of the auction.
    /// @param maxLiquidity Cap on the term's total liquidity.
    /// @param minLiquidity Least total liquidity at `depositEnd` for the term to reach its auction.
    /// @param withdrawEnd End of the part of the deposit window in which LPs may withdraw.
    event TermOpened(
        uint256 indexed termId,
        int24 tickLower,
        int24 tickUpper,
        uint256 floorPriceX96,
        uint40 depositEnd,
        uint40 auctionEnd,
        uint40 expiry,
        uint24 minSharePips,
        uint24 maxSharePips,
        uint128 maxLiquidity,
        uint128 minLiquidity,
        uint40 withdrawEnd
    );

    /// @notice An LP added liquidity to the term's position.
    /// @param termId The term.
    /// @param lp The LP, credited with `liquidity` shares.
    /// @param liquidity Liquidity added.
    /// @param amount0 Principal paid in currency0.
    /// @param amount1 Principal paid in currency1.
    event Deposited(uint256 indexed termId, address indexed lp, uint128 liquidity, uint256 amount0, uint256 amount1);

    /// @notice An LP withdrew its whole position in the term.
    /// @param termId The term.
    /// @param lp The LP.
    /// @param liquidity Shares given up.
    /// @param amount0 Principal paid out in currency0.
    /// @param amount1 Principal paid out in currency1.
    event Withdrawn(uint256 indexed termId, address indexed lp, uint128 liquidity, uint256 amount0, uint256 amount1);

    /// @notice Fees owed to an LP were paid.
    /// @param termId The term.
    /// @param lp The LP.
    /// @param fees0 Fees paid in currency0.
    /// @param fees1 Fees paid in currency1.
    event LpFeesPaid(uint256 indexed termId, address indexed lp, uint256 fees0, uint256 fees1);

    /// @notice A term was escrowed in full and activated.
    /// @param termId The term.
    /// @param underwriter The one underwriter.
    /// @param escrowTotal Quote tokens escrowed.
    /// @param sharePips Fee share recorded for the term.
    /// @param liquidity Liquidity of the position at activation.
    /// @param tick Pool tick at activation.
    event TermActivated(
        uint256 indexed termId, address indexed underwriter, uint256 escrowTotal, uint24 sharePips, uint128 liquidity, int24 tick
    );

    /// @notice Escrow that no remaining share can use was paid to the underwriter.
    /// @param termId The term.
    /// @param underwriter The underwriter paid.
    /// @param amount Quote tokens released.
    event EscrowReleased(uint256 indexed termId, address indexed underwriter, uint256 amount);

    /// @notice Fees accrued by the term's position were collected into the hook.
    /// @param termId The term.
    /// @param fees0 Fees collected in currency0.
    /// @param fees1 Fees collected in currency1.
    /// @param toUnderwriter0 Part of `fees0` credited to the underwriter.
    /// @param toUnderwriter1 Part of `fees1` credited to the underwriter.
    event FeesCollected(
        uint256 indexed termId, uint256 fees0, uint256 fees1, uint256 toUnderwriter0, uint256 toUnderwriter1
    );

    /// @notice An LP exercised part of its shares.
    /// @param termId The term.
    /// @param lp The LP.
    /// @param liquidity Shares exercised.
    /// @param baseDelivered Base tokens handed to the underwriter's side.
    /// @param quotePrincipal Quote tokens the removed liquidity held.
    /// @param quoteFromEscrow Quote tokens paid from the escrow for the base delivered.
    event Exercised(
        uint256 indexed termId,
        address indexed lp,
        uint128 liquidity,
        uint256 baseDelivered,
        uint256 quotePrincipal,
        uint256 quoteFromEscrow
    );

    /// @notice Purchased base delivered to the underwriter before final settlement.
    event PurchasedBaseClaimed(uint256 indexed termId, address indexed underwriter, uint256 basePaid);

    /// @notice A term was settled.
    /// @param termId The term.
    /// @param liquidity Liquidity removed at settlement.
    /// @param amount0 Principal removed in currency0.
    /// @param amount1 Principal removed in currency1.
    event TermSettled(uint256 indexed termId, uint128 liquidity, uint256 amount0, uint256 amount1);

    /// @notice The underwriter claimed everything left for it.
    /// @param termId The term.
    /// @param underwriter The underwriter.
    /// @param escrowReturned Quote tokens of escrow returned.
    /// @param baseReceived Base tokens bought by exercises and still held at settlement.
    /// @param fees0 Fee share in currency0.
    /// @param fees1 Fee share in currency1.
    event UnderwriterClaimed(
        uint256 indexed termId,
        address indexed underwriter,
        uint256 escrowReturned,
        uint256 baseReceived,
        uint256 fees0,
        uint256 fees1
    );

    // ------------------------------------------------------------------------------------------------
    // Errors
    // ------------------------------------------------------------------------------------------------

    /// @notice The two currencies are equal or one is the native currency.
    error InvalidCurrencies();
    /// @notice The fee is above 1,000,000 pips (this includes the dynamic-fee flag).
    error InvalidFee();
    /// @notice The curator is the zero address.
    error InvalidCurator();
    /// @notice A pool other than the one fixed at construction was initialised with this hook.
    error WrongPool();
    /// @notice The caller is not the curator.
    error NotCurator();
    /// @notice A term is still in progress.
    /// @param termId The term in progress.
    error TermInProgress(uint256 termId);
    /// @notice The pool has not been initialised.
    error PoolNotInitialized();
    /// @notice The ticks are inverted, misaligned or outside the usable range.
    error InvalidRange();
    /// @notice A boundary of the range is too close to or too far from the current tick.
    error RangeOutsideLimits();
    /// @notice A window of the term is too short, too long or negative.
    error TimingOutsideLimits();
    /// @notice The fee-share bounds are inverted or above the hard cap.
    error ShareOutsideLimits();
    /// @notice The floor price has fewer than 32 bits of precision.
    error FloorPriceTooSmall();
    /// @notice The liquidity cap is zero or below the minimum liquidity.
    error InvalidLiquidityCap();
    /// @notice The term is in the wrong phase for this call.
    /// @param current The phase the term is in.
    error WrongPhase(Phase current);
    /// @notice An amount of zero was given.
    error ZeroAmount();
    /// @notice The deposit would take the term above its liquidity cap.
    error LiquidityCapExceeded();
    /// @notice Withdrawals in the Deposit phase are closed: the second half of the deposit window has begun.
    error WithdrawalsClosed();
    /// @notice The pool price is not strictly inside the range.
    error PriceOutOfRange();
    /// @notice An amount is outside the caller's bound.
    error SlippageExceeded();
    /// @notice The deadline has passed.
    error DeadlinePassed();
    /// @notice The caller does not hold that many shares.
    error InsufficientShares();
    /// @notice The caller has nothing to claim.
    error NothingToClaim();
    /// @notice A state-changing function was re-entered.
    error Reentrancy();

    // ------------------------------------------------------------------------------------------------
    // State-changing functions
    // ------------------------------------------------------------------------------------------------

    /// @notice Opens a new term. Curator only, inside the hard limits.
    /// @param p The term parameters.
    /// @return termId Id of the new term.
    function openTerm(TermParams calldata p) external returns (uint256 termId);

    /// @notice Adds `liquidity` to the term's position at the current price, paid by the caller.
    /// @param termId The term, which must be in its Deposit phase.
    /// @param liquidity Liquidity units to add; the caller receives the same number of shares.
    /// @param amount0Max Most currency0 the caller pays.
    /// @param amount1Max Most currency1 the caller pays.
    /// @return amount0 Principal paid in currency0.
    /// @return amount1 Principal paid in currency1.
    function deposit(uint256 termId, uint128 liquidity, uint256 amount0Max, uint256 amount1Max)
        external
        returns (uint256 amount0, uint256 amount1);

    /// @notice Pays out the caller's whole LP position in the term. In Deposit (before `withdrawEnd`) or Void
    ///         the liquidity is removed at the current price; in Settled the caller receives its pro-rata
    ///         part of the settled principal. Pending fees are paid in both cases.
    /// @param termId The term.
    /// @return amount0 Principal in currency0.
    /// @return amount1 Principal in currency1.
    /// @return fees0 Fees in currency0.
    /// @return fees1 Fees in currency1.
    function withdraw(uint256 termId)
        external
        returns (uint256 amount0, uint256 amount1, uint256 fees0, uint256 fees1);

    /// @notice Escrows the whole target of the term and activates it; the caller becomes its underwriter.
    /// @param termId The term, which must be in its Auction phase.
    /// @param deadline Latest block timestamp at which the call may execute.
    /// @return amount Quote tokens escrowed.
    /// @return sharePips Fee share recorded for the term.
    function underwrite(uint256 termId, uint256 deadline) external returns (uint256 amount, uint24 sharePips);

    /// @notice Fills the auction only if the pool price of base at activation is at least the caller's minimum.
    /// @param minBasePriceX96 Minimum quote atoms per base atom times 2^96, in either currency order.
    ///        The current ratio is rounded down. Zero accepts any pool price.
    function underwriteWithMinPrice(uint256 termId, uint256 deadline, uint256 minBasePriceX96)
        external
        returns (uint256 amount, uint24 sharePips);

    /// @notice Pays the underwriter the escrow that no remaining share can use.
    /// @param termId The term, which must be Live.
    /// @return released Quote tokens paid to the underwriter.
    function releaseEscrow(uint256 termId) external returns (uint256 released);

    /// @notice Pulls all purchased base still held for the calling underwriter during a live term.
    function claimPurchasedBase(uint256 termId) external returns (uint256 basePaid);

    /// @notice Cumulative purchased base delivered by `claimPurchasedBase`, excluding final settlement.
    function baseClaimedEarly(uint256 termId) external view returns (uint256);

    /// @notice Exercises `liquidity` of the caller's shares while the term is Live: the liquidity is removed,
    ///         its base tokens go to the underwriter's side and the caller receives the quote tokens it held
    ///         plus the floor price for each base token, from the escrow, and its pending fees. There is no
    ///         price condition; when the liquidity holds no base the call is a plain exit.
    /// @param termId The term, which must be Live.
    /// @param liquidity Shares to exercise.
    /// @param minQuoteOut Least quote the caller accepts, fees excluded.
    /// @return baseDelivered Base tokens handed over.
    /// @return quoteOut Quote tokens paid to the caller, fees excluded.
    function exercise(uint256 termId, uint128 liquidity, uint256 minQuoteOut)
        external
        returns (uint256 baseDelivered, uint256 quoteOut);

    /// @notice Settles a term that is Expired, or Live with no shares left: removes the remaining liquidity,
    ///         splits the fees collected with it and stores the settlement amounts. Anyone may call it.
    /// @param termId The term.
    function settleTerm(uint256 termId) external;

    /// @notice Pays the calling underwriter its final claim. Settles the term first if it is expired
    ///         or live with all shares exercised. An already settled term pays the same unclaimed balance.
    /// @param termId The funded term.
    /// @return escrowReturned Unused quote escrow, excluding previous releases.
    /// @return baseReceived Purchased base still owed after early claims.
    /// @return fees0 The underwriter's fees in currency0.
    /// @return fees1 The underwriter's fees in currency1.
    function settleAndClaim(uint256 termId)
        external
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1);

    /// @notice Pays the underwriter of a settled term everything left for it, in kind: the escrow neither
    ///         paid nor released, the base tokens bought by exercises and its fee share in both currencies.
    /// @param termId The term, which must be Settled.
    /// @return escrowReturned Quote tokens of escrow returned.
    /// @return baseReceived Base tokens bought.
    /// @return fees0 Fee share in currency0.
    /// @return fees1 Fee share in currency1.
    function claim(uint256 termId)
        external
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1);

    // ------------------------------------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------------------------------------

    /// @notice The one pool key this hook serves.
    /// @return The pool key.
    function poolKey() external view returns (PoolKey memory);

    /// @notice The phase of a term.
    /// @param termId The term.
    /// @return The phase.
    function phaseOf(uint256 termId) external view returns (Phase);

    /// @notice The whole storage of a term.
    /// @param termId The term.
    /// @return The term.
    function getTerm(uint256 termId) external view returns (Term memory);

    /// @notice The record of a term.
    /// @param termId The term.
    /// @return The record.
    function termRecord(uint256 termId) external view returns (TermRecord memory);

    /// @notice An LP's account in a term.
    /// @param termId The term.
    /// @param lp The LP.
    /// @return The account.
    function lpAccount(uint256 termId, address lp) external view returns (LpAccount memory);

    /// @notice The escrow target: `escrowTotal` once activated, otherwise `escrowRequired(totalShares)`.
    /// @param termId The term.
    /// @return Quote tokens.
    function escrowTarget(uint256 termId) external view returns (uint256);

    /// @notice The escrow the remaining shares can still use: `escrowRequired(totalShares)`.
    /// @param termId The term.
    /// @return Quote tokens.
    function escrowRequired(uint256 termId) external view returns (uint256);

    /// @notice What `releaseEscrow` would pay now; 0 outside Live.
    /// @param termId The term.
    /// @return Quote tokens.
    function releasableEscrow(uint256 termId) external view returns (uint256);

    /// @notice The fee share a fill would record now. Reverts outside Auction.
    /// @param termId The term.
    /// @return Fee share in pips.
    function offeredSharePips(uint256 termId) external view returns (uint24);

    /// @notice What exercising `liquidity` pays when the position holds only base.
    /// @param termId The term.
    /// @param liquidity Shares.
    /// @return Quote tokens.
    function floorPayout(uint256 termId, uint128 liquidity) external view returns (uint256);

    /// @notice What an exercise of `liquidity` would produce at the current pool price, with the PoolManager's
    ///         rounding. Use it to set `minQuoteOut`.
    /// @param termId The term.
    /// @param liquidity Shares.
    /// @return baseDelivered Base tokens.
    /// @return quotePrincipal Quote tokens the liquidity holds.
    /// @return quoteFromEscrow Quote tokens paid for the base.
    function previewExercise(uint256 termId, uint128 liquidity)
        external
        view
        returns (uint256 baseDelivered, uint256 quotePrincipal, uint256 quoteFromEscrow);

    /// @notice Fees already collected into the hook and owed to an LP.
    /// @param termId The term.
    /// @param lp The LP.
    /// @return fees0 In currency0.
    /// @return fees1 In currency1.
    function pendingLpFees(uint256 termId, address lp) external view returns (uint256 fees0, uint256 fees1);

    /// @notice Whether a swap or the activation of the live term ended with the position holding only base.
    /// @param termId The term.
    /// @return True if the floor was reached.
    function floorReached(uint256 termId) external view returns (bool);
}
