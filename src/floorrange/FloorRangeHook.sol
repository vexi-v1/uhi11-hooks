// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {BaseHook} from "../common/BaseHook.sol";
import {IFloorRangeHook} from "./interfaces/IFloorRangeHook.sol";
import {FloorMath} from "./libraries/FloorMath.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";
import {Slot0} from "v4-core/src/types/Slot0.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";

import {ERC20} from "solmate/src/tokens/ERC20.sol";
import {SafeTransferLib} from "solmate/src/utils/SafeTransferLib.sol";

/// @title FloorRangeHook
/// @notice LPs pay for a fully funded price floor under a Uniswap v4 position with a share of the swap
///         fees that position earns. One deployment serves one pool. Terms run one after another; each
///         term has one hook-owned position (salt = term id) and at most one underwriter, who escrows the
///         quote token needed to buy every base token the range can hold at the floor price.
/// @dev Nothing that moves funds runs inside a callback: the mechanism runs in the hook's own `unlock`
///      calls. `afterSwap` only records the tick furthest towards the floor while a term is live.
contract FloorRangeHook is BaseHook, IFloorRangeHook, IUnlockCallback {
    using SafeTransferLib for ERC20;

    // ------------------------------------------------------------------------------------------------
    // Constants (section 8 of the specification)
    // ------------------------------------------------------------------------------------------------

    /// @notice One hundred percent in pips.
    uint256 public constant PIPS = 1_000_000;
    /// @notice Hard cap on the fee share paid to the underwriter (50%).
    uint24 public constant MAX_FEE_SHARE_PIPS = 500_000;
    /// @notice Least distance, in ticks, between the current tick and either boundary at `openTerm`.
    int24 public constant MIN_BOUNDARY_DISTANCE_TICKS = 100;
    /// @notice Greatest distance, in ticks, between the current tick and either boundary at `openTerm`.
    int24 public constant MAX_BOUNDARY_DISTANCE_TICKS = 2_500;
    /// @notice Shortest deposit window.
    uint256 public constant MIN_DEPOSIT_WINDOW = 10 minutes;
    /// @notice Longest deposit window.
    uint256 public constant MAX_DEPOSIT_WINDOW = 7 days;
    /// @notice Shortest auction window.
    uint256 public constant MIN_AUCTION_WINDOW = 10 minutes;
    /// @notice Longest auction window.
    uint256 public constant MAX_AUCTION_WINDOW = 1 days;
    /// @notice Shortest live window, from `auctionEnd` to `expiry`.
    uint256 public constant MIN_LIVE_WINDOW = 1 hours;
    /// @notice Longest live window, from `auctionEnd` to `expiry`.
    uint256 public constant MAX_LIVE_WINDOW = 30 days;
    /// @notice Smallest floor price times 2^96 (32 bits of precision).
    uint256 public constant MIN_FLOOR_PRICE_X96 = 1 << 32;

    // ------------------------------------------------------------------------------------------------
    // Immutables
    // ------------------------------------------------------------------------------------------------

    /// @notice The only address that may open terms.
    address public immutable curator;
    /// @notice The lower-sorted currency of the pool.
    Currency public immutable currency0;
    /// @notice The higher-sorted currency of the pool.
    Currency public immutable currency1;
    /// @notice Static LP fee of the pool, in pips.
    uint24 public immutable fee;
    /// @notice Tick spacing of the pool.
    int24 public immutable tickSpacing;
    /// @notice True if the base token is currency0.
    bool public immutable baseIsCurrency0;
    /// @notice Id of the one pool this hook serves.
    PoolId public immutable poolId;
    /// @dev Storage location of this pool's slot0 in the PoolManager, derived once at deployment.
    bytes32 private immutable _poolStateSlot;

    // ------------------------------------------------------------------------------------------------
    // Storage
    // ------------------------------------------------------------------------------------------------

    /// @notice Id of the latest term; 0 before the first term.
    uint256 public currentTermId;

    mapping(uint256 termId => Term) internal _terms;
    mapping(uint256 termId => mapping(address lp => LpAccount)) internal _lpAccounts;
    uint256 internal _entered = 1;
    /// @inheritdoc IFloorRangeHook
    mapping(uint256 termId => uint256) public baseClaimedEarly;

    /// @dev Everything the unlock callback needs; it reads no transient or temporary storage.
    struct ModifyArgs {
        uint256 termId;
        int24 tickLower;
        int24 tickUpper;
        int256 liquidityDelta;
        address payer;
        uint256 amount0Max;
        uint256 amount1Max;
    }

    /// @dev Reentrancy lock shared by all state-changing user functions.
    modifier nonReentrant() {
        if (_entered != 1) revert Reentrancy();
        _entered = 2;
        _;
        _entered = 1;
    }

    /// @notice Deploys the hook for the pool `(base, quote, fee_, tickSpacing_, this)`.
    /// @param poolManager_ The PoolManager.
    /// @param base_ The base (risky) token.
    /// @param quote_ The quote token (stablecoin).
    /// @param fee_ Static LP fee in pips.
    /// @param tickSpacing_ Tick spacing of the pool.
    /// @param curator_ The only address that may open terms.
    constructor(
        IPoolManager poolManager_,
        Currency base_,
        Currency quote_,
        uint24 fee_,
        int24 tickSpacing_,
        address curator_
    ) BaseHook(poolManager_) {
        if (base_ == quote_ || base_.isAddressZero() || quote_.isAddressZero()) revert InvalidCurrencies();
        if (fee_ > 1_000_000) revert InvalidFee();
        if (curator_ == address(0)) revert InvalidCurator();

        bool base0 = base_ < quote_;
        Currency c0 = base0 ? base_ : quote_;
        Currency c1 = base0 ? quote_ : base_;
        curator = curator_;
        currency0 = c0;
        currency1 = c1;
        fee = fee_;
        tickSpacing = tickSpacing_;
        baseIsCurrency0 = base0;
        PoolId id = PoolKey(c0, c1, fee_, tickSpacing_, IHooks(address(this))).toId();
        poolId = id;
        _poolStateSlot = keccak256(abi.encode(PoolId.unwrap(id), StateLibrary.POOLS_SLOT));
    }

    // ------------------------------------------------------------------------------------------------
    // Hook callbacks
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc BaseHook
    function getHookPermissions() public pure override returns (Hooks.Permissions memory p) {
        p.beforeInitialize = true;
        p.afterSwap = true;
    }

    /// @inheritdoc IHooks
    function beforeInitialize(address, PoolKey calldata key, uint160)
        external
        view
        override
        onlyPoolManager
        returns (bytes4)
    {
        if (
            !(key.currency0 == currency0) || !(key.currency1 == currency1) || key.fee != fee
                || key.tickSpacing != tickSpacing
        ) revert WrongPool();
        return IHooks.beforeInitialize.selector;
    }

    /// @inheritdoc IHooks
    /// @dev Records the tick furthest towards the floor while the current term is live. Two hook storage
    ///      reads on a swap towards the floor, one live PoolManager read and at most one storage write.
    function afterSwap(address, PoolKey calldata, SwapParams calldata params, BalanceDelta, bytes calldata)
        external
        override
        onlyPoolManager
        returns (bytes4, int128)
    {
        // Activation seeds the record at the live tick. A swap away from the floor cannot extend it.
        if (params.zeroForOne != baseIsCurrency0) return (IHooks.afterSwap.selector, 0);
        Term storage t = _terms[currentTermId];
        uint40 activatedAt = t.activatedAt;
        if (activatedAt != 0 && !t.settled && block.timestamp < t.expiry) {
            (, int24 tick) = _slot0();
            int24 extreme = t.extremeTick;
            if (baseIsCurrency0 ? tick < extreme : tick > extreme) t.extremeTick = tick;
        }
        return (IHooks.afterSwap.selector, 0);
    }

    /// @inheritdoc IUnlockCallback
    /// @dev Reached only through the hook's own `unlock`, because the PoolManager calls back the caller
    ///      of `unlock`. Runs the one liquidity routine and returns `abi.encode(callerDelta, feesAccrued)`.
    function unlockCallback(bytes calldata data) external onlyPoolManager returns (bytes memory) {
        ModifyArgs memory a = abi.decode(data, (ModifyArgs));
        (BalanceDelta callerDelta, BalanceDelta feesAccrued) = poolManager.modifyLiquidity(
            _poolKey(),
            ModifyLiquidityParams({
                tickLower: a.tickLower,
                tickUpper: a.tickUpper,
                liquidityDelta: a.liquidityDelta,
                salt: bytes32(a.termId)
            }),
            ""
        );
        int128 p0 = callerDelta.amount0() - feesAccrued.amount0();
        int128 p1 = callerDelta.amount1() - feesAccrued.amount1();

        if (a.liquidityDelta > 0) {
            // The depositor pays the full principal; checked before any token moves.
            if ((p0 < 0 && uint256(int256(-p0)) > a.amount0Max) || (p1 < 0 && uint256(int256(-p1)) > a.amount1Max)) {
                revert SlippageExceeded();
            }
            if (p0 < 0) _settleFrom(currency0, a.payer, uint256(int256(-p0)));
            if (p1 < 0) _settleFrom(currency1, a.payer, uint256(int256(-p1)));
        }

        uint256 take0 = uint256(int256(feesAccrued.amount0())) + (p0 > 0 ? uint256(int256(p0)) : 0);
        uint256 take1 = uint256(int256(feesAccrued.amount1())) + (p1 > 0 ? uint256(int256(p1)) : 0);
        if (take0 > 0) poolManager.take(currency0, address(this), take0);
        if (take1 > 0) poolManager.take(currency1, address(this), take1);

        return abi.encode(callerDelta, feesAccrued);
    }

    // ------------------------------------------------------------------------------------------------
    // Curator
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IFloorRangeHook
    function openTerm(TermParams calldata p) external nonReentrant returns (uint256 termId) {
        if (msg.sender != curator) revert NotCurator();
        uint256 cur = currentTermId;
        if (cur != 0) {
            Phase ph = _phase(_terms[cur]);
            if (ph != Phase.Settled && ph != Phase.Void) revert TermInProgress(cur);
        }
        (uint160 sqrtPriceX96, int24 tick) = _slot0();
        if (sqrtPriceX96 == 0) revert PoolNotInitialized();
        _checkRange(p.tickLower, p.tickUpper, tick);
        _checkTiming(p.depositEnd, p.auctionEnd, p.expiry);
        if (p.minSharePips > p.maxSharePips || p.maxSharePips > MAX_FEE_SHARE_PIPS) revert ShareOutsideLimits();
        uint256 floorPrice = FloorMath.floorPriceX96(
            TickMath.getSqrtPriceAtTick(p.tickLower), TickMath.getSqrtPriceAtTick(p.tickUpper), baseIsCurrency0
        );
        if (floorPrice < MIN_FLOOR_PRICE_X96) revert FloorPriceTooSmall();
        if (p.maxLiquidity == 0 || p.minLiquidity > p.maxLiquidity) revert InvalidLiquidityCap();

        termId = cur + 1;
        currentTermId = termId;
        Term storage t = _terms[termId];
        t.tickLower = p.tickLower;
        t.tickUpper = p.tickUpper;
        // Withdrawals close halfway through the deposit window (the later half, rounded down, is closed).
        uint40 withdrawEnd = p.depositEnd - uint40((p.depositEnd - block.timestamp) / 2);
        t.withdrawEnd = withdrawEnd;
        t.depositEnd = p.depositEnd;
        t.auctionEnd = p.auctionEnd;
        t.minSharePips = p.minSharePips;
        t.maxSharePips = p.maxSharePips;
        t.maxLiquidity = p.maxLiquidity;
        t.minLiquidity = p.minLiquidity;
        t.floorPriceX96 = floorPrice;
        t.expiry = p.expiry;
        _emitOpened(termId, p, floorPrice, withdrawEnd);
    }

    // ------------------------------------------------------------------------------------------------
    // LPs
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IFloorRangeHook
    function deposit(uint256 termId, uint128 liquidity, uint256 amount0Max, uint256 amount1Max)
        external
        nonReentrant
        returns (uint256 amount0, uint256 amount1)
    {
        Term storage t = _terms[termId];
        uint128 sharesBefore = _checkDeposit(termId, t, liquidity);
        (BalanceDelta principal, BalanceDelta fees) =
            _modifyPosition(termId, t, int256(uint256(liquidity)), msg.sender, amount0Max, amount1Max);
        amount0 = uint256(int256(-principal.amount0()));
        amount1 = uint256(int256(-principal.amount1()));
        _collectFees(termId, t, fees, sharesBefore);
        _addShares(termId, t, liquidity, sharesBefore);
        emit Deposited(termId, msg.sender, liquidity, amount0, amount1);
    }

    /// @inheritdoc IFloorRangeHook
    function withdraw(uint256 termId)
        external
        nonReentrant
        returns (uint256 amount0, uint256 amount1, uint256 fees0, uint256 fees1)
    {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Deposit && ph != Phase.Void && ph != Phase.Settled) revert WrongPhase(ph);
        if (ph == Phase.Deposit && block.timestamp >= t.withdrawEnd) revert WithdrawalsClosed();
        LpAccount storage acc = _lpAccounts[termId][msg.sender];
        uint128 shares = acc.shares;
        if (shares == 0) revert NothingToClaim();
        if (ph == Phase.Settled) return _withdrawSettled(termId, t, acc, shares);

        uint128 sharesBefore = t.totalShares;
        (BalanceDelta principal, BalanceDelta fees) =
            _modifyPosition(termId, t, -int256(uint256(shares)), address(0), 0, 0);
        amount0 = uint256(int256(principal.amount0()));
        amount1 = uint256(int256(principal.amount1()));

        _collectFees(termId, t, fees, sharesBefore);
        (fees0, fees1) = _accrueLp(t, acc);
        acc.shares = 0;
        t.totalShares = sharesBefore - shares;

        _send(currency0, msg.sender, amount0 + fees0);
        _send(currency1, msg.sender, amount1 + fees1);
        emit Withdrawn(termId, msg.sender, shares, amount0, amount1);
        if (fees0 != 0 || fees1 != 0) emit LpFeesPaid(termId, msg.sender, fees0, fees1);
    }

    /// @inheritdoc IFloorRangeHook
    function exercise(uint256 termId, uint128 liquidity, uint256 minQuoteOut)
        external
        nonReentrant
        returns (uint256 baseDelivered, uint256 quoteOut)
    {
        Term storage t = _terms[termId];
        LpAccount storage acc = _checkExercise(termId, t, liquidity);
        uint256 quotePrincipal;
        uint256 quoteFromEscrow;
        (baseDelivered, quotePrincipal, quoteFromEscrow) = _removeForExercise(termId, t, liquidity);
        quoteOut = quotePrincipal + quoteFromEscrow;
        if (quoteOut < minQuoteOut) revert SlippageExceeded();

        (uint256 owed0, uint256 owed1) = _accrueLp(t, acc);
        t.escrowPaid += quoteFromEscrow;
        t.baseBought += baseDelivered;
        t.sharesExercised += liquidity;
        acc.shares -= liquidity;
        t.totalShares -= liquidity;
        emit Exercised(termId, msg.sender, liquidity, baseDelivered, quotePrincipal, quoteFromEscrow);

        // Quote: the principal the liquidity held, the floor payment and the quote fees. Base: fees only;
        // the base tokens delivered stay in the hook for the underwriter.
        if (baseIsCurrency0) {
            _send(currency0, msg.sender, owed0);
            _send(currency1, msg.sender, quoteOut + owed1);
        } else {
            _send(currency0, msg.sender, quoteOut + owed0);
            _send(currency1, msg.sender, owed1);
        }
        if (owed0 != 0 || owed1 != 0) emit LpFeesPaid(termId, msg.sender, owed0, owed1);
    }

    // ------------------------------------------------------------------------------------------------
    // Underwriter
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IFloorRangeHook
    function underwrite(uint256 termId, uint256 deadline)
        external
        nonReentrant
        returns (uint256 amount, uint24 sharePips)
    {
        return _underwrite(termId, deadline, 0);
    }

    /// @inheritdoc IFloorRangeHook
    function underwriteWithMinPrice(uint256 termId, uint256 deadline, uint256 minBasePriceX96)
        external
        nonReentrant
        returns (uint256 amount, uint24 sharePips)
    {
        return _underwrite(termId, deadline, minBasePriceX96);
    }

    function _underwrite(uint256 termId, uint256 deadline, uint256 minBasePriceX96)
        private
        returns (uint256 amount, uint24 sharePips)
    {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Auction) revert WrongPhase(ph);
        if (block.timestamp > deadline) revert DeadlinePassed();

        uint160 entrySqrtPriceX96;
        if (minBasePriceX96 != 0) {
            (entrySqrtPriceX96,) = _slot0();
            _requireMinBasePrice(entrySqrtPriceX96, minBasePriceX96);
        }

        uint128 shares = t.totalShares;
        amount = _escrowRequired(t, shares);
        sharePips = _offeredShare(t);
        t.underwriter = msg.sender;
        t.sharePips = sharePips;
        t.escrowTotal = amount;
        ERC20(Currency.unwrap(_quote())).safeTransferFrom(msg.sender, address(this), amount);

        // Collect the fees accrued so far; they belong to the LPs (activatedAt is still 0).
        (, BalanceDelta fees) = _modifyPosition(termId, t, 0, address(0), 0, 0);
        _collectFees(termId, t, fees, shares);

        (uint160 sqrtPriceX96, int24 tick) = _slot0();
        // An unchanged price already passed the entry check. Recheck a move during funding.
        if (entrySqrtPriceX96 != 0 && entrySqrtPriceX96 != sqrtPriceX96) {
            _requireMinBasePrice(sqrtPriceX96, minBasePriceX96);
        }
        t.activatedAt = uint40(block.timestamp);
        t.extremeTick = tick;
        emit TermActivated(termId, msg.sender, amount, sharePips, shares, tick);
    }

    function _requireMinBasePrice(uint160 sqrtPriceX96, uint256 minimum) private view {
        if (FloorMath.floorPriceX96(sqrtPriceX96, sqrtPriceX96, baseIsCurrency0) < minimum) revert SlippageExceeded();
    }

    /// @inheritdoc IFloorRangeHook
    function releaseEscrow(uint256 termId) external nonReentrant returns (uint256 released) {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Live) revert WrongPhase(ph);
        released = _releasable(t);
        if (released == 0) revert NothingToClaim();
        t.escrowReleased += released;
        address uw = t.underwriter;
        _send(_quote(), uw, released);
        emit EscrowReleased(termId, uw, released);
    }

    /// @inheritdoc IFloorRangeHook
    function claimPurchasedBase(uint256 termId) external nonReentrant returns (uint256 basePaid) {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Live) revert WrongPhase(ph);
        if (msg.sender != t.underwriter) revert NothingToClaim();
        basePaid = t.baseBought - baseClaimedEarly[termId];
        if (basePaid == 0) revert NothingToClaim();
        baseClaimedEarly[termId] = t.baseBought;
        _send(baseIsCurrency0 ? currency0 : currency1, msg.sender, basePaid);
        emit PurchasedBaseClaimed(termId, msg.sender, basePaid);
    }

    /// @inheritdoc IFloorRangeHook
    function settleTerm(uint256 termId) external nonReentrant {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        _settleTerm(termId, t, ph);
    }

    /// @inheritdoc IFloorRangeHook
    function settleAndClaim(uint256 termId)
        external
        nonReentrant
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1)
    {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        _checkClaimant(t);
        if (ph != Phase.Settled) _settleTerm(termId, t, ph);
        return _claimUnderwriter(termId, t);
    }

    function _settleTerm(uint256 termId, Term storage t, Phase ph) private {
        uint128 shares = t.totalShares;
        if (ph != Phase.Expired && !(ph == Phase.Live && shares == 0)) revert WrongPhase(ph);

        uint256 amount0;
        uint256 amount1;
        // Touching an empty position reverts in the PoolManager, so it is only called with shares left.
        if (shares != 0) {
            (BalanceDelta principal, BalanceDelta fees) =
                _modifyPosition(termId, t, -int256(uint256(shares)), address(0), 0, 0);
            _collectFees(termId, t, fees, shares);
            amount0 = uint256(int256(principal.amount0()));
            amount1 = uint256(int256(principal.amount1()));
            t.settledAmount0 = amount0;
            t.settledAmount1 = amount1;
        }
        t.settledShares = shares;
        t.settled = true;
        emit TermSettled(termId, shares, amount0, amount1);
    }

    /// @inheritdoc IFloorRangeHook
    function claim(uint256 termId)
        external
        nonReentrant
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1)
    {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Settled) revert WrongPhase(ph);
        _checkClaimant(t);
        return _claimUnderwriter(termId, t);
    }

    function _checkClaimant(Term storage t) private view {
        if (msg.sender != t.underwriter || t.underwriterClaimed) revert NothingToClaim();
    }

    function _claimUnderwriter(uint256 termId, Term storage t)
        private
        returns (uint256 escrowReturned, uint256 baseReceived, uint256 fees0, uint256 fees1)
    {
        escrowReturned = t.escrowTotal - t.escrowPaid - t.escrowReleased;
        baseReceived = t.baseBought;
        if (baseReceived != 0) baseReceived -= baseClaimedEarly[termId];
        fees0 = t.feesPaid0;
        fees1 = t.feesPaid1;
        t.underwriterClaimed = true;

        // Everything in kind: quote is the remaining escrow plus the quote fees, base is the base bought
        // plus the base fees.
        if (baseIsCurrency0) {
            _send(currency0, msg.sender, baseReceived + fees0);
            _send(currency1, msg.sender, escrowReturned + fees1);
        } else {
            _send(currency0, msg.sender, escrowReturned + fees0);
            _send(currency1, msg.sender, baseReceived + fees1);
        }
        emit UnderwriterClaimed(termId, msg.sender, escrowReturned, baseReceived, fees0, fees1);
    }

    // ------------------------------------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IFloorRangeHook
    function poolKey() external view returns (PoolKey memory) {
        return _poolKey();
    }

    /// @inheritdoc IFloorRangeHook
    function phaseOf(uint256 termId) external view returns (Phase) {
        return _phaseOf(termId, _terms[termId]);
    }

    /// @inheritdoc IFloorRangeHook
    function getTerm(uint256 termId) external view returns (Term memory) {
        return _terms[termId];
    }

    /// @inheritdoc IFloorRangeHook
    function termRecord(uint256 termId) external view returns (TermRecord memory r) {
        Term storage t = _terms[termId];
        r.activatedAt = t.activatedAt;
        r.settled = t.settled;
        r.underwriter = t.underwriter;
        r.sharePips = t.sharePips;
        r.escrowTotal = t.escrowTotal;
        r.escrowPaid = t.escrowPaid;
        r.escrowReleased = t.escrowReleased;
        r.baseBought = t.baseBought;
        r.sharesExercised = t.sharesExercised;
        r.feesEarned0 = t.feesEarned0;
        r.feesEarned1 = t.feesEarned1;
        r.feesPaid0 = t.feesPaid0;
        r.feesPaid1 = t.feesPaid1;
        r.extremeTick = t.extremeTick;
        r.floorReached = _floorReached(t);
    }

    /// @inheritdoc IFloorRangeHook
    function lpAccount(uint256 termId, address lp) external view returns (LpAccount memory) {
        return _lpAccounts[termId][lp];
    }

    /// @inheritdoc IFloorRangeHook
    function escrowTarget(uint256 termId) external view returns (uint256) {
        Term storage t = _terms[termId];
        if (t.activatedAt != 0) return t.escrowTotal;
        return _escrowRequired(t, t.totalShares);
    }

    /// @inheritdoc IFloorRangeHook
    function escrowRequired(uint256 termId) external view returns (uint256) {
        Term storage t = _terms[termId];
        return _escrowRequired(t, t.totalShares);
    }

    /// @inheritdoc IFloorRangeHook
    function releasableEscrow(uint256 termId) external view returns (uint256) {
        Term storage t = _terms[termId];
        if (_phaseOf(termId, t) != Phase.Live) return 0;
        return _releasable(t);
    }

    /// @inheritdoc IFloorRangeHook
    function offeredSharePips(uint256 termId) external view returns (uint24) {
        Term storage t = _terms[termId];
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Auction) revert WrongPhase(ph);
        return _offeredShare(t);
    }

    /// @inheritdoc IFloorRangeHook
    function floorPayout(uint256 termId, uint128 liquidity) external view returns (uint256) {
        Term storage t = _terms[termId];
        return FloorMath.floorPayout(
            TickMath.getSqrtPriceAtTick(t.tickLower),
            TickMath.getSqrtPriceAtTick(t.tickUpper),
            liquidity,
            t.floorPriceX96,
            baseIsCurrency0
        );
    }

    /// @inheritdoc IFloorRangeHook
    function previewExercise(uint256 termId, uint128 liquidity)
        external
        view
        returns (uint256 baseDelivered, uint256 quotePrincipal, uint256 quoteFromEscrow)
    {
        Term storage t = _terms[termId];
        (uint160 sqrtPriceX96, int24 tick) = _slot0();
        (uint256 a0, uint256 a1) = FloorMath.removalAmounts(
            sqrtPriceX96,
            tick,
            t.tickLower,
            t.tickUpper,
            TickMath.getSqrtPriceAtTick(t.tickLower),
            TickMath.getSqrtPriceAtTick(t.tickUpper),
            liquidity
        );
        (baseDelivered, quotePrincipal) = baseIsCurrency0 ? (a0, a1) : (a1, a0);
        quoteFromEscrow = FloorMath.quoteForBase(baseDelivered, t.floorPriceX96);
    }

    /// @inheritdoc IFloorRangeHook
    function pendingLpFees(uint256 termId, address lp) external view returns (uint256 fees0, uint256 fees1) {
        Term storage t = _terms[termId];
        LpAccount storage acc = _lpAccounts[termId][lp];
        fees0 = FloorMath.pendingFees(acc.shares, t.lpFeeGrowth0X128, acc.feeGrowth0LastX128);
        fees1 = FloorMath.pendingFees(acc.shares, t.lpFeeGrowth1X128, acc.feeGrowth1LastX128);
    }

    /// @inheritdoc IFloorRangeHook
    function floorReached(uint256 termId) external view returns (bool) {
        return _floorReached(_terms[termId]);
    }

    // ------------------------------------------------------------------------------------------------
    // Internal
    // ------------------------------------------------------------------------------------------------

    function _poolKey() internal view returns (PoolKey memory) {
        return PoolKey(currency0, currency1, fee, tickSpacing, IHooks(address(this)));
    }

    function _quote() internal view returns (Currency) {
        return baseIsCurrency0 ? currency1 : currency0;
    }

    function _phaseOf(uint256 termId, Term storage t) internal view returns (Phase) {
        if (termId == 0 || termId > currentTermId) return Phase.None;
        return _phase(t);
    }

    /// @dev Phase of an existing term (section 4.1).
    function _phase(Term storage t) internal view returns (Phase) {
        if (t.settled) return Phase.Settled;
        if (t.activatedAt != 0) return block.timestamp < t.expiry ? Phase.Live : Phase.Expired;
        if (block.timestamp < t.depositEnd) return Phase.Deposit;
        uint128 shares = t.totalShares;
        if (shares == 0 || shares < t.minLiquidity) return Phase.Void;
        if (block.timestamp < t.auctionEnd) return Phase.Auction;
        return Phase.Void;
    }

    function _escrowRequired(Term storage t, uint128 shares) internal view returns (uint256) {
        return FloorMath.escrowRequired(
            TickMath.getSqrtPriceAtTick(t.tickLower),
            TickMath.getSqrtPriceAtTick(t.tickUpper),
            shares,
            t.floorPriceX96,
            baseIsCurrency0
        );
    }

    function _releasable(Term storage t) internal view returns (uint256) {
        uint256 remaining = t.escrowTotal - t.escrowPaid - t.escrowReleased;
        uint256 required = _escrowRequired(t, t.totalShares);
        return remaining > required ? remaining - required : 0;
    }

    function _offeredShare(Term storage t) internal view returns (uint24) {
        return FloorMath.offeredSharePips(t.minSharePips, t.maxSharePips, t.depositEnd, t.auctionEnd, block.timestamp);
    }

    function _floorReached(Term storage t) internal view returns (bool) {
        if (t.activatedAt == 0) return false;
        return baseIsCurrency0 ? t.extremeTick < t.tickLower : t.extremeTick >= t.tickUpper;
    }

    /// @dev Read the two fields this hook uses from the PoolManager's packed slot0.
    function _slot0() private view returns (uint160 sqrtPriceX96, int24 tick) {
        Slot0 word = Slot0.wrap(poolManager.extsload(_poolStateSlot));
        return (word.sqrtPriceX96(), word.tick());
    }

    function _checkRange(int24 tickLower, int24 tickUpper, int24 tick) internal view {
        int24 spacing = tickSpacing;
        if (
            tickLower >= tickUpper || tickLower % spacing != 0 || tickUpper % spacing != 0
                || tickLower < TickMath.minUsableTick(spacing) || tickUpper > TickMath.maxUsableTick(spacing)
        ) revert InvalidRange();
        int256 floorDistance;
        int256 upsideDistance;
        if (baseIsCurrency0) {
            floorDistance = int256(tick) - tickLower;
            upsideDistance = int256(tickUpper) - tick;
        } else {
            floorDistance = int256(tickUpper) - tick;
            upsideDistance = int256(tick) - tickLower;
        }
        if (
            floorDistance < MIN_BOUNDARY_DISTANCE_TICKS || floorDistance > MAX_BOUNDARY_DISTANCE_TICKS
                || upsideDistance < MIN_BOUNDARY_DISTANCE_TICKS || upsideDistance > MAX_BOUNDARY_DISTANCE_TICKS
        ) revert RangeOutsideLimits();
    }

    function _checkTiming(uint40 depositEnd, uint40 auctionEnd, uint40 expiry) internal view {
        if (depositEnd < block.timestamp || auctionEnd < depositEnd || expiry < auctionEnd) {
            revert TimingOutsideLimits();
        }
        uint256 depositWindow = depositEnd - block.timestamp;
        uint256 auctionWindow = auctionEnd - depositEnd;
        uint256 liveWindow = expiry - auctionEnd;
        if (
            depositWindow < MIN_DEPOSIT_WINDOW || depositWindow > MAX_DEPOSIT_WINDOW
                || auctionWindow < MIN_AUCTION_WINDOW || auctionWindow > MAX_AUCTION_WINDOW
                || liveWindow < MIN_LIVE_WINDOW || liveWindow > MAX_LIVE_WINDOW
        ) revert TimingOutsideLimits();
    }

    function _emitOpened(uint256 termId, TermParams calldata p, uint256 floorPrice, uint40 withdrawEnd) internal {
        emit TermOpened(
            termId,
            p.tickLower,
            p.tickUpper,
            floorPrice,
            p.depositEnd,
            p.auctionEnd,
            p.expiry,
            p.minSharePips,
            p.maxSharePips,
            p.maxLiquidity,
            p.minLiquidity,
            withdrawEnd
        );
    }

    /// @dev The one liquidity routine (section 7.1). Returns the principal and the fees separately.
    function _modifyPosition(
        uint256 termId,
        Term storage t,
        int256 liquidityDelta,
        address payer,
        uint256 amount0Max,
        uint256 amount1Max
    ) internal returns (BalanceDelta principal, BalanceDelta fees) {
        bytes memory result = poolManager.unlock(
            abi.encode(
                ModifyArgs({
                    termId: termId,
                    tickLower: t.tickLower,
                    tickUpper: t.tickUpper,
                    liquidityDelta: liquidityDelta,
                    payer: payer,
                    amount0Max: amount0Max,
                    amount1Max: amount1Max
                })
            )
        );
        BalanceDelta callerDelta;
        (callerDelta, fees) = abi.decode(result, (BalanceDelta, BalanceDelta));
        principal = callerDelta - fees;
    }

    /// @dev Pays `amount` of `currency` from `payer` to the PoolManager: sync, transfer, settle.
    function _settleFrom(Currency currency, address payer, uint256 amount) internal {
        poolManager.sync(currency);
        ERC20(Currency.unwrap(currency)).safeTransferFrom(payer, address(poolManager), amount);
        poolManager.settle();
    }

    /// @dev Credits collected fees (section 6.6). In an activated term (exercise and settlement) the
    ///      underwriter is credited `mulDiv(f, sharePips, PIPS)` of each currency and the record is updated;
    ///      before activation and in a void term everything belongs to the LPs. The LPs' part goes into
    ///      the wrapping per-share accumulator, which is left alone when there were no shares (then the
    ///      position had no liquidity and earned nothing).
    function _collectFees(uint256 termId, Term storage t, BalanceDelta fees, uint128 sharesBefore) internal {
        uint256 f0 = uint256(int256(fees.amount0()));
        uint256 f1 = uint256(int256(fees.amount1()));
        if (f0 == 0 && f1 == 0) return;
        uint256 u0;
        uint256 u1;
        if (t.activatedAt != 0) {
            uint24 share = t.sharePips;
            u0 = FloorMath.underwriterFees(f0, share);
            u1 = FloorMath.underwriterFees(f1, share);
            t.feesEarned0 += f0;
            t.feesEarned1 += f1;
            t.feesPaid0 += u0;
            t.feesPaid1 += u1;
        }
        if (sharesBefore != 0) {
            unchecked {
                t.lpFeeGrowth0X128 += FloorMath.feeGrowthX128(f0 - u0, sharesBefore);
                t.lpFeeGrowth1X128 += FloorMath.feeGrowthX128(f1 - u1, sharesBefore);
            }
        }
        emit FeesCollected(termId, f0, f1, u0, u1);
    }

    /// @dev The checks of `exercise` in their specified order; returns the caller's account.
    function _checkExercise(uint256 termId, Term storage t, uint128 liquidity)
        internal
        view
        returns (LpAccount storage acc)
    {
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Live) revert WrongPhase(ph);
        if (liquidity == 0) revert ZeroAmount();
        acc = _lpAccounts[termId][msg.sender];
        if (liquidity > acc.shares) revert InsufficientShares();
    }

    /// @dev Removes `liquidity` for an exercise, splits the fees collected with it, and returns the base
    ///      and quote principal the PoolManager paid and the floor payment owed for the base.
    function _removeForExercise(uint256 termId, Term storage t, uint128 liquidity)
        internal
        returns (uint256 baseDelivered, uint256 quotePrincipal, uint256 quoteFromEscrow)
    {
        (BalanceDelta principal, BalanceDelta fees) =
            _modifyPosition(termId, t, -int256(uint256(liquidity)), address(0), 0, 0);
        _collectFees(termId, t, fees, t.totalShares);
        uint256 a0 = uint256(int256(principal.amount0()));
        uint256 a1 = uint256(int256(principal.amount1()));
        (baseDelivered, quotePrincipal) = baseIsCurrency0 ? (a0, a1) : (a1, a0);
        quoteFromEscrow = FloorMath.quoteForBase(baseDelivered, t.floorPriceX96);
    }

    /// @dev `withdraw` in the Settled phase: the LP's pro-rata part of the settled principal plus its fees.
    function _withdrawSettled(uint256 termId, Term storage t, LpAccount storage acc, uint128 shares)
        internal
        returns (uint256 amount0, uint256 amount1, uint256 fees0, uint256 fees1)
    {
        (fees0, fees1) = _accrueLp(t, acc);
        uint128 settledShares = t.settledShares;
        amount0 = FloorMath.proRata(t.settledAmount0, shares, settledShares);
        amount1 = FloorMath.proRata(t.settledAmount1, shares, settledShares);
        acc.shares = 0;
        _send(currency0, msg.sender, amount0 + fees0);
        _send(currency1, msg.sender, amount1 + fees1);
        emit Withdrawn(termId, msg.sender, shares, amount0, amount1);
        if (fees0 != 0 || fees1 != 0) emit LpFeesPaid(termId, msg.sender, fees0, fees1);
    }

    /// @dev Computes an LP's pending fees and moves its marks to the current accumulator values.
    function _accrueLp(Term storage t, LpAccount storage acc) internal returns (uint256 owed0, uint256 owed1) {
        uint256 g0 = t.lpFeeGrowth0X128;
        uint256 g1 = t.lpFeeGrowth1X128;
        uint128 shares = acc.shares;
        owed0 = FloorMath.pendingFees(shares, g0, acc.feeGrowth0LastX128);
        owed1 = FloorMath.pendingFees(shares, g1, acc.feeGrowth1LastX128);
        acc.feeGrowth0LastX128 = g0;
        acc.feeGrowth1LastX128 = g1;
    }

    /// @dev The checks of `deposit` in their specified order; returns the term's shares before the deposit.
    function _checkDeposit(uint256 termId, Term storage t, uint128 liquidity) internal view returns (uint128 sharesBefore) {
        Phase ph = _phaseOf(termId, t);
        if (ph != Phase.Deposit) revert WrongPhase(ph);
        if (liquidity == 0) revert ZeroAmount();
        sharesBefore = t.totalShares;
        if (liquidity > t.maxLiquidity - sharesBefore) revert LiquidityCapExceeded();
        (uint160 sqrtPriceX96,) = _slot0();
        if (
            sqrtPriceX96 <= TickMath.getSqrtPriceAtTick(t.tickLower)
                || sqrtPriceX96 >= TickMath.getSqrtPriceAtTick(t.tickUpper)
        ) revert PriceOutOfRange();
    }

    /// @dev Pays the depositor's pending fees on its earlier shares and credits the new shares.
    function _addShares(uint256 termId, Term storage t, uint128 liquidity, uint128 sharesBefore) internal {
        LpAccount storage acc = _lpAccounts[termId][msg.sender];
        (uint256 owed0, uint256 owed1) = _accrueLp(t, acc);
        acc.shares += liquidity;
        t.totalShares = sharesBefore + liquidity;
        if (owed0 == 0 && owed1 == 0) return;
        _send(currency0, msg.sender, owed0);
        _send(currency1, msg.sender, owed1);
        emit LpFeesPaid(termId, msg.sender, owed0, owed1);
    }

    function _send(Currency currency, address to, uint256 amount) internal {
        if (amount != 0) ERC20(Currency.unwrap(currency)).safeTransfer(to, amount);
    }
}
