// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {BaseHook} from "../common/BaseHook.sol";
import {IRangeCall} from "./IRangeCall.sol";
import {IRangeCallCallback} from "./IRangeCallCallback.sol";
import {RangeCallRight} from "./RangeCallRight.sol";
import {RangeCallMath} from "./RangeCallMath.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {Position} from "v4-core/src/libraries/Position.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId, PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {ERC20} from "solmate/src/tokens/ERC20.sol";
import {SafeTransferLib} from "solmate/src/utils/SafeTransferLib.sol";

/// @title RangeCallHook
/// @notice LPs place base tokens in a hook-owned sell range above the pool price. The hook auctions one
///         transferable purchase right over that range. Every deposited token is in the range until the
///         right is sold; the sale itself moves the floor's share out of the range and holds it for the
///         holder. The rest stays in the pool, serving swaps and earning fees, until the right is exercised,
///         the range is completely filled (knock-out, inside the swap that fills it), or the right expires.
///         One deployment serves exactly one pool, created by the constructor.
/// @dev Permissions: `beforeInitialize` and `afterSwap` only (address flags 0x2040). Static fee, no
///      return-delta permission, no owner, no upgrade, no oracle. Every amount the hook owes is held as
///      ERC-6909 claims on the PoolManager and counted per series.
contract RangeCallHook is BaseHook, RangeCallRight, IUnlockCallback {
    using PoolIdLibrary for PoolKey;

    // ------------------------------------------------------------------------------------------------
    // Constants (section 8 of the specification)
    // ------------------------------------------------------------------------------------------------

    /// @notice Hook address flags: `beforeInitialize` and `afterSwap`.
    uint160 public constant HOOK_FLAGS = Hooks.BEFORE_INITIALIZE_FLAG | Hooks.AFTER_SWAP_FLAG;
    /// @notice Most series that are open, in auction or live at once.
    uint256 public constant MAX_ACTIVE_SERIES = 2;
    /// @notice Smallest distance in ticks between the pool tick and the strike tick at `openSeries`.
    int256 internal constant MIN_OPEN_DISTANCE_TICKS = 100;
    /// @notice Smallest distance in ticks between the pool tick and the strike tick at `bid`.
    int256 internal constant MIN_BID_DISTANCE_TICKS = 50;
    /// @notice Narrowest range in ticks.
    int256 internal constant MIN_WIDTH_TICKS = 480;
    /// @notice Widest range in ticks.
    int256 internal constant MAX_WIDTH_TICKS = 960;
    /// @notice Longest `expiry - auctionStart`.
    uint256 internal constant MAX_TERM = 7 days;
    /// @notice Shortest auction.
    uint256 internal constant MIN_AUCTION = 10 minutes;
    /// @notice Longest auction.
    uint256 internal constant MAX_AUCTION = 2 hours;
    /// @notice Longest `auctionStart - now` at `openSeries`.
    uint256 internal constant MAX_LEAD = 1 days;
    /// @notice Withdrawals stop this long before `auctionStart`.
    uint256 public constant WITHDRAW_CUTOFF = 30 minutes;
    /// @notice Lower bound for the constructor's `minLotQuote`.
    uint256 public constant MIN_LOT_QUOTE_FLOOR = 1e6;
    /// @notice Smallest reserve in basis points.
    uint16 internal constant MIN_RESERVE_BPS = 10;
    /// @notice Largest reserve in basis points.
    uint16 internal constant MAX_RESERVE_BPS = 200;
    /// @notice Auction start price multiple of the reserve.
    uint256 internal constant AUCTION_START_MULTIPLE = 4;
    /// @notice Basis-point denominator.
    uint256 internal constant BPS = 10_000;

    uint256 internal constant MODE_EMPTY = 0;
    uint256 internal constant MODE_PRESALE = 1;
    uint256 internal constant MODE_ENTERED = 2;
    uint256 internal constant MODE_LIVE = 3;

    /// @dev Bit width of one watch entry inside the watch word, and its mask.
    uint256 internal constant ENTRY_BITS = 104;
    uint256 internal constant ENTRY_MASK = (1 << 104) - 1;
    /// @dev `pools` mapping slot and `Pool.State` field offsets in the PoolManager (`StateLibrary`).
    uint256 internal constant POOLS_SLOT = 6;
    uint256 internal constant TICKS_OFFSET = 4;
    uint256 internal constant POSITIONS_OFFSET = 6;

    uint256 internal constant ACTION_DEPOSIT = 1;
    uint256 internal constant ACTION_WITHDRAW = 2;
    uint256 internal constant ACTION_BID = 3;
    uint256 internal constant ACTION_PAY = 4;
    uint256 internal constant ACTION_CLOSE = 5;
    uint256 internal constant ACTION_EXERCISE = 6;

    // ------------------------------------------------------------------------------------------------
    // Storage
    // ------------------------------------------------------------------------------------------------

    /// @dev One series: configuration, position, sale and closure. See section 3.2 of the specification.
    struct Series {
        address curator;
        int24 tickLower;
        int24 tickUpper;
        uint40 auctionStart;
        uint40 auctionEnd;
        uint40 expiry;
        uint16 reserveBps;
        Status status;
        bool claimPaid;
        uint128 maxBase;
        uint128 liquidity;
        uint128 base0;
        uint256 notionalQuote;
        uint256 premium;
        uint256 claimFunded;
        uint256 baseBought;
        uint256 strikePaid;
        // One removal funds both base amounts; only the unpaid balance falls on redemption.
        uint128 lpBase;
        uint128 unpaidBase;
        uint256 lpQuote;
        // Each fee is one int128 component of the removal BalanceDelta.
        uint128 feeBase;
        uint128 feeQuote;
        uint256 unpaidQuote;
        uint160 closeSqrtPriceX96;
        uint40 closedAt;
        // Floor base still owed to the holder, held as the hook's ERC-6909 claims; 0 before the sale and
        // once settled.
        uint128 escrow;
        // Liquidity the sale moved out of the range to fund the floor; 0 before the sale. The position in
        // the pool holds `liquidity - floorLiquidity`; `liquidity` stays the total of the LP shares.
        uint128 floorLiquidity;
    }

    /// @dev Arguments of an exercise, carried into the hook's unlock.
    struct ExerciseArgs {
        uint256 id;
        address holder;
        uint256 baseToBuy;
        uint256 minBaseBought;
        uint256 minClaim;
        uint256 maxStrike;
        bytes data;
    }

    /// @dev Shares of one LP in one series.
    struct LpPosition {
        uint128 shares;
        bool premiumClaimed;
    }

    /// @dev The only storage `afterSwap` reads on an ordinary swap: one slot. The hook stores it as one
    ///      `uint256` word with exactly this struct's packing (entry 0 in bits 0-103, entry 1 in bits
    ///      104-207; inside an entry: id 0-31, tick 32-55, expiry 56-95, mode 96-103) and reads and writes
    ///      it with shifts, which keeps the bytecode small.
    struct Watch {
        uint32 id0;
        int24 tick0;
        uint40 expiry0;
        uint8 mode0;
        uint32 id1;
        int24 tick1;
        uint40 expiry1;
        uint8 mode1;
    }

    /// @notice First pool currency.
    Currency internal immutable currency0;
    /// @notice Second pool currency.
    Currency internal immutable currency1;
    /// @notice Static LP fee of the pool.
    uint24 internal immutable fee;
    /// @notice Tick spacing of the pool.
    int24 internal immutable tickSpacing;
    /// @notice Id of the pool.
    PoolId internal immutable poolId;
    /// @dev Storage slot of `pools[poolId]` in the PoolManager, read through `extsload`.
    bytes32 internal immutable stateSlot;
    /// @notice Whether the base (the token LPs sell) is `currency0`.
    bool public immutable baseIsCurrency0;
    /// @notice The only account that may open series.
    address public immutable curator;
    /// @notice Smallest `strikeQuote(base0)` that may be sold, in quote wei.
    uint256 public immutable minLotQuote;
    /// @notice Floor the sale moves out of the range for the holder, in basis points of the base that stays
    ///         in the range.
    uint16 public immutable floorBps;

    uint256 internal watch;
    uint32 internal nextId;
    uint256 internal locked;
    mapping(uint256 id => Series) internal series;
    mapping(uint256 id => mapping(address lp => LpPosition)) internal lpPositions;

    // ------------------------------------------------------------------------------------------------
    // Construction
    // ------------------------------------------------------------------------------------------------

    /// @notice Deploys the hook and creates its single pool.
    /// @param poolManager_ The PoolManager.
    /// @param currency0_ First currency of the pool (sorted, not native).
    /// @param currency1_ Second currency of the pool.
    /// @param fee_ Static LP fee, `0 < fee < 1_000_000`.
    /// @param tickSpacing_ Tick spacing.
    /// @param sqrtPriceX96_ Initial pool price.
    /// @param baseIsCurrency0_ Whether the base is `currency0`.
    /// @param curator_ The curator.
    /// @param minLotQuote_ Minimum lot in quote wei, at least `MIN_LOT_QUOTE_FLOOR`.
    /// @param floorBps_ Floor in basis points of the base left in the range at the sale, at most 10,000.
    constructor(
        IPoolManager poolManager_,
        Currency currency0_,
        Currency currency1_,
        uint24 fee_,
        int24 tickSpacing_,
        uint160 sqrtPriceX96_,
        bool baseIsCurrency0_,
        address curator_,
        uint256 minLotQuote_,
        uint16 floorBps_
    ) BaseHook(poolManager_) {
        if (currency0_.isAddressZero()) revert UnsupportedCurrency();
        if (fee_ == 0 || fee_ >= 1_000_000) revert InvalidFee();
        if (curator_ == address(0)) revert ZeroAddress();
        if (minLotQuote_ < MIN_LOT_QUOTE_FLOOR) revert InvalidMinLot();
        if (floorBps_ > BPS) revert InvalidFloor();
        currency0 = currency0_;
        currency1 = currency1_;
        fee = fee_;
        tickSpacing = tickSpacing_;
        baseIsCurrency0 = baseIsCurrency0_;
        curator = curator_;
        minLotQuote = minLotQuote_;
        floorBps = floorBps_;
        PoolKey memory key = PoolKey(currency0_, currency1_, fee_, tickSpacing_, IHooks(address(this)));
        PoolId id_ = key.toId();
        poolId = id_;
        stateSlot = keccak256(abi.encode(id_, POOLS_SLOT));
        locked = 1;
        poolManager_.initialize(key, sqrtPriceX96_);
    }

    /// @inheritdoc BaseHook
    function getHookPermissions() public pure override returns (Hooks.Permissions memory p) {
        p.beforeInitialize = true;
        p.afterSwap = true;
    }

    /// @dev The reentrancy lock shared by every state-changing entry point. The body lives in internal
    ///      functions so the modifier adds two jumps per entry point instead of a copy of the code.
    modifier nonReentrant() {
        _enter();
        _;
        _exit();
    }

    // ------------------------------------------------------------------------------------------------
    // Curator
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    function openSeries(
        int24 tickLower,
        int24 tickUpper,
        uint40 auctionStart,
        uint40 auctionEnd,
        uint40 expiry,
        uint16 reserveBps,
        uint128 maxBase
    ) external nonReentrant returns (uint256 id) {
        if (msg.sender != curator) revert NotCurator();
        _checkRange(tickLower, tickUpper);
        _checkTerms(auctionStart, auctionEnd, expiry, reserveBps, maxBase);
        id = _takeEntry(baseIsCurrency0 ? tickLower : tickUpper, expiry);
        Series storage s = series[id];
        // The two configuration slots of a fresh series, written whole with the packing of `Series`:
        // slot A = curator | tickLower << 160 | tickUpper << 184 | auctionStart << 208,
        // slot B = auctionEnd | expiry << 40 | reserveBps << 80 | status << 96 | claimPaid << 104 | maxBase << 112.
        assembly ("memory-safe") {
            let a := s.slot
            sstore(
                a,
                or(or(caller(), shl(160, and(tickLower, 0xffffff))), or(shl(184, and(tickUpper, 0xffffff)), shl(208, auctionStart)))
            )
            sstore(add(a, 1), or(or(auctionEnd, shl(40, expiry)), or(or(shl(80, reserveBps), shl(96, 1)), shl(112, maxBase))))
        }
        _emitOpened(id, s);
    }

    function _enter() internal {
        if (locked != 1) revert Reentrancy();
        locked = 2;
    }

    function _exit() internal {
        locked = 1;
    }

    /// @dev Tick checks of `openSeries`, in the order of the specification.
    function _checkRange(int24 tickLower, int24 tickUpper) internal view {
        // For spacing-aligned ticks, checking the global extremes also enforces each usable extreme.
        int24 spacing = tickSpacing;
        if (
            tickLower >= tickUpper || tickLower % spacing != 0 || tickUpper % spacing != 0
                || tickLower < TickMath.MIN_TICK || tickUpper > TickMath.MAX_TICK
        ) revert InvalidTicks();
        int256 width = int256(tickUpper) - int256(tickLower);
        if (width < MIN_WIDTH_TICKS || width > MAX_WIDTH_TICKS) revert InvalidWidth();
        if (_distance(tickLower, tickUpper) < MIN_OPEN_DISTANCE_TICKS) revert TooCloseToPrice();
    }

    /// @dev Schedule, reserve and size checks of `openSeries`.
    function _checkTerms(uint40 auctionStart, uint40 auctionEnd, uint40 expiry, uint16 reserveBps, uint128 maxBase)
        internal
        view
    {
        uint256 start = auctionStart;
        if (
            start < block.timestamp || start > block.timestamp + MAX_LEAD || auctionEnd < start + MIN_AUCTION
                || auctionEnd > start + MAX_AUCTION || expiry <= auctionEnd || expiry > start + MAX_TERM
        ) revert InvalidSchedule();
        if (reserveBps < MIN_RESERVE_BPS || reserveBps > MAX_RESERVE_BPS) revert InvalidReserve();
        if (maxBase == 0) revert ZeroAmount();
    }

    /// @dev Takes a free watch entry for a new series in mode `PreSale` and returns the new id.
    function _takeEntry(int24 strikeTick, uint40 expiry) internal returns (uint256 id) {
        id = ++nextId;
        uint256 w = watch;
        uint256 shift;
        if (_mode(w) == MODE_EMPTY) shift = 0;
        else if (_mode(w >> ENTRY_BITS) == MODE_EMPTY) shift = ENTRY_BITS;
        else revert TooManySeries();
        _setEntry(w, shift, _entry(id, strikeTick, expiry, MODE_PRESALE));
    }

    function _emitOpened(uint256 id, Series storage s) internal {
        emit SeriesOpened(
            id, s.curator, s.tickLower, s.tickUpper, s.auctionStart, s.auctionEnd, s.expiry, s.reserveBps, s.maxBase
        );
    }

    // ------------------------------------------------------------------------------------------------
    // LPs before the sale
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    function deposit(uint256 id, uint128 liquidity, uint256 maxBaseIn) external nonReentrant returns (uint256 baseIn) {
        if (liquidity == 0) revert ZeroAmount();
        Phase p = _phase(id);
        if (p != Phase.Open) revert WrongPhase(p);
        Series storage s = series[id];
        uint256 newLiquidity = uint256(s.liquidity) + liquidity;
        if (newLiquidity > type(uint128).max || _baseOf(uint128(newLiquidity), s) > s.maxBase) revert LotTooLarge();
        s.liquidity = uint128(newLiquidity);
        lpPositions[id][msg.sender].shares += liquidity;
        baseIn = _unlock(ACTION_DEPOSIT, id, msg.sender, liquidity, maxBaseIn);
        emit Deposited(id, msg.sender, liquidity, baseIn);
    }

    /// @inheritdoc IRangeCall
    function withdraw(uint256 id, uint128 liquidity) external nonReentrant returns (uint256 baseOut) {
        if (liquidity == 0) revert ZeroAmount();
        Phase p = _phase(id);
        if (p != Phase.Open) revert WrongPhase(p);
        Series storage s = series[id];
        if (block.timestamp + WITHDRAW_CUTOFF >= s.auctionStart) revert WithdrawClosed();
        LpPosition storage lp = lpPositions[id][msg.sender];
        if (lp.shares < liquidity) revert InsufficientShares();
        lp.shares -= liquidity;
        s.liquidity -= liquidity;
        baseOut = _unlock(ACTION_WITHDRAW, id, msg.sender, liquidity, 0);
        emit Withdrawn(id, msg.sender, liquidity, baseOut);
    }

    // ------------------------------------------------------------------------------------------------
    // Auction
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    function bid(uint256 id, uint256 maxPrice, address to) external nonReentrant returns (uint256 price) {
        Series storage s = series[id];
        // 1. Status and time only, so a stale series inside the window reaches the specific errors below.
        if (s.status != Status.PreSale || block.timestamp < s.auctionStart || block.timestamp >= s.auctionEnd) {
            revert WrongPhase(_phase(id));
        }
        // 2.-3. The stale-auction rule (decision D9).
        if (_entered(id)) revert AuctionVoid();
        if (_traded(id, s)) revert RangeTraded();
        // 4. Distance from the strike (decision D7); a tick inside the range has a negative distance.
        if (_distance(s.tickLower, s.tickUpper) < MIN_BID_DISTANCE_TICKS) revert TooCloseToStrike();
        // 5. Minimum lot, an empty lot included. The lot is the range as the sale leaves it: the floor's
        //    share of the liquidity moves out of the range in this call, and not before.
        (uint256 base0, uint256 notional, uint128 floorLiquidity, uint256 floorBase) = _lot(s);
        if (notional < minLotQuote) revert LotTooSmall();
        if (to == address(0)) revert ZeroAddress();
        price = _auctionPrice(s, base0, notional, floorBase);
        if (price > maxPrice) revert PriceAboveMax();

        _goLive(id, base0, notional);
        s.premium = price;
        s.unpaidQuote += price;
        s.floorLiquidity = floorLiquidity;
        _mintRight(to, id);
        // The premium comes in and the floor leaves the range inside one unlock: both happen or neither.
        _unlock(ACTION_BID, id, msg.sender, price, floorLiquidity);
        emit Sold(id, msg.sender, to, price, base0, notional);
    }

    // ------------------------------------------------------------------------------------------------
    // Holder
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    /// @dev §5.2 and §7.6. Step 1 (status, burn, release) is written before the unlock; everything else runs
    ///      inside it, so the series is final before `onExercise` runs and the guards revert bare.
    function exercise(uint256 id, uint128 baseToBuy, uint256 minClaim, uint256 maxStrike, bytes calldata data)
        external
        returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount)
    {
        return exerciseWithMinBase(id, baseToBuy, 0, minClaim, maxStrike, data);
    }

    /// @inheritdoc IRangeCall
    function exerciseWithMinBase(
        uint256 id, uint128 baseToBuy, uint128 minBaseBought, uint256 minClaim, uint256 maxStrike, bytes calldata data
    ) public nonReentrant returns (uint256 baseBought, uint256 strikePaid, uint256 claimAmount) {
        _startExercise(id);
        ExerciseArgs memory args = ExerciseArgs(id, msg.sender, baseToBuy, minBaseBought, minClaim, maxStrike, data);
        bytes memory result = _unlockPayload(abi.encode(ACTION_EXERCISE, args));
        uint160 sqrtPriceX96;
        (baseBought, strikePaid, claimAmount, sqrtPriceX96) = abi.decode(result, (uint256, uint256, uint256, uint160));
        emit Exercised(id, msg.sender, baseBought, strikePaid, claimAmount, sqrtPriceX96);
    }

    /// @dev §7.6 step 1, before the unlock. A live series becomes `Exercised` and releases its watch entry.
    ///      After a knock-out the right still buys the floor until expiry, unless the claim was paid; the
    ///      status stays `KnockedOut` and there is no watch entry left to release.
    function _startExercise(uint256 id) internal {
        if (holderOf[id] != msg.sender) revert NotHolder();
        Series storage s = series[id];
        Phase p = _phase(id);
        bool live = p == Phase.Live;
        if (live) {
            s.status = Status.Exercised;
        } else if (p != Phase.KnockedOut || s.escrow == 0 || s.claimPaid || block.timestamp >= s.expiry) {
            revert WrongPhase(p);
        }
        _burnRight(id);
        if (live) _release(id);
    }

    /// @inheritdoc IRangeCall
    function claim(uint256 id) external nonReentrant returns (uint256 amount) {
        if (holderOf[id] != msg.sender) revert NotHolder();
        Series storage s = series[id];
        if (s.status != Status.KnockedOut) revert WrongPhase(_phase(id));
        amount = s.claimFunded;
        s.claimPaid = true;
        s.unpaidQuote -= amount;
        // Taking the cash forfeits the floor to the LPs.
        _releaseFloor(s, id);
        _burnRight(id);
        _payOut(msg.sender, 0, amount);
        emit ClaimPaid(id, msg.sender, amount);
    }

    // ------------------------------------------------------------------------------------------------
    // Closure and LP payouts
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    function close(uint256 id) external nonReentrant {
        Phase p = _phase(id);
        if (p != Phase.Void && p != Phase.Lapsed) revert WrongPhase(p);
        // T11 burns the right here, outside the unlock, so its `Transfer` event names the caller.
        if (p == Phase.Lapsed) _burnRight(id);
        // §7.7: skipped entirely (no unlock) when the series holds no liquidity.
        if (series[id].liquidity == 0) _closeSeries(id);
        else _unlock(ACTION_CLOSE, id, address(0), 0, 0);
    }

    /// @inheritdoc IRangeCall
    function claimPremium(uint256 id) external nonReentrant returns (uint256 amount) {
        Series storage s = series[id];
        Status st = s.status;
        if (st < Status.Live || st == Status.Unsold) revert WrongPhase(_phase(id));
        LpPosition storage lp = lpPositions[id][msg.sender];
        uint256 shares = lp.shares;
        if (shares == 0) revert NoShares();
        if (lp.premiumClaimed) revert AlreadyPaid();
        lp.premiumClaimed = true;
        amount = FullMath.mulDiv(s.premium, shares, s.liquidity);
        s.unpaidQuote -= amount;
        _payOut(msg.sender, 0, amount);
        emit PremiumClaimed(id, msg.sender, amount);
    }

    /// @inheritdoc IRangeCall
    function redeem(uint256 id) external nonReentrant returns (uint256 baseOut, uint256 quoteOut) {
        Series storage s = series[id];
        if (s.status < Status.Exercised) revert WrongPhase(_phase(id));
        // A floor left after a knock-out is the holder's until expiry, then the LPs'.
        if (s.escrow != 0) {
            if (block.timestamp < s.expiry) revert FloorPending();
            _releaseFloor(s, id);
        }
        LpPosition storage lp = lpPositions[id][msg.sender];
        uint256 shares = lp.shares;
        if (shares == 0) revert NoShares();
        uint256 liquidity = s.liquidity;
        baseOut = FullMath.mulDiv(s.lpBase, shares, liquidity);
        quoteOut = FullMath.mulDiv(s.lpQuote, shares, liquidity);
        if (!lp.premiumClaimed) quoteOut += FullMath.mulDiv(s.premium, shares, liquidity);
        lp.shares = 0;
        // Checked subtraction guarantees the remainder is at most the original uint128.
        s.unpaidBase = uint128(uint256(s.unpaidBase) - baseOut);
        s.unpaidQuote -= quoteOut;
        _payOut(msg.sender, baseOut, quoteOut);
        emit Redeemed(id, msg.sender, baseOut, quoteOut);
    }

    // ------------------------------------------------------------------------------------------------
    // PoolManager callbacks
    // ------------------------------------------------------------------------------------------------

    /// @notice Rejects every pool initialization: the hook serves only the pool its constructor created.
    /// @dev The PoolManager skips this callback when the hook itself initializes (its constructor).
    function beforeInitialize(address, PoolKey calldata, uint160) external view override onlyPoolManager returns (bytes4) {
        revert PoolBound();
    }

    /// @notice Sets the `Entered` mode of an unsold series whose range a swap entered, and latches a live
    ///         series whose range a swap completely filled.
    /// @dev Watches for crossings only on swaps that can raise the price of base.
    function afterSwap(address, PoolKey calldata, SwapParams calldata params, BalanceDelta, bytes calldata)
        external
        override
        onlyPoolManager
        returns (bytes4, int128)
    {
        // The strike is above spot at open, and the cap is above spot at sale. A sale of base
        // cannot newly reach either threshold. An earlier upward crossing has already been recorded.
        if (params.zeroForOne == baseIsCurrency0) return (IHooks.afterSwap.selector, 0);
        uint256 w = watch;
        if (w == 0) return (IHooks.afterSwap.selector, 0);
        (uint160 sqrtPriceX96, int24 tick) = _slot0();
        uint256 next = _react(w & ENTRY_MASK, tick, sqrtPriceX96)
            | (_react((w >> ENTRY_BITS) & ENTRY_MASK, tick, sqrtPriceX96) << ENTRY_BITS);
        if (next != w) watch = next;
        return (IHooks.afterSwap.selector, 0);
    }

    /// @notice Runs the hook's own PoolManager actions. Only reachable through an unlock the hook opened.
    /// @param data Encoded action: `(action, id, account, a, b)`.
    /// @return Encoded result.
    function unlockCallback(bytes calldata data) external onlyPoolManager returns (bytes memory) {
        if (uint256(bytes32(data[:32])) == ACTION_EXERCISE) {
            (, ExerciseArgs memory args) = abi.decode(data, (uint256, ExerciseArgs));
            return _exerciseUnlocked(args);
        }
        (uint256 action, uint256 id, address account, uint256 a, uint256 b) =
            abi.decode(data, (uint256, uint256, address, uint256, uint256));
        (Currency base, Currency quoteCurrency) = _roles();
        if (action == ACTION_PAY) {
            // §7.5: burn the hook's claims and send the tokens; a zero amount makes no call.
            _send(base, account, a);
            _send(quoteCurrency, account, b);
            return "";
        }
        if (action == ACTION_CLOSE) {
            _closeSeries(id);
            return "";
        }
        // Deposit (§7.2), withdrawal (§7.3) or sale (§7.4): `a` liquidity in, or `a` (for a sale, `b`) out.
        int256 liquidityDelta = int256(a);
        if (action == ACTION_BID) {
            // The floor's liquidity leaves the range first; a hook without a floor makes no liquidity
            // call. The bidder pays the premium last, so no token call runs before the removal.
            if (b == 0) return _pullPremium(quoteCurrency, account, a);
            liquidityDelta = int256(b);
        }
        if (action != ACTION_DEPOSIT) liquidityDelta = -liquidityDelta;
        Series storage s = series[id];
        (BalanceDelta callerDelta, BalanceDelta feesAccrued) = _modify(id, s, liquidityDelta);
        (int128 baseAmount, int128 quoteAmount) = baseIsCurrency0
            ? (callerDelta.amount0(), callerDelta.amount1())
            : (callerDelta.amount1(), callerDelta.amount0());
        if (BalanceDelta.unwrap(feesAccrued) != 0 || quoteAmount != 0) revert UnexpectedDelta();
        if (action == ACTION_DEPOSIT) {
            if (baseAmount >= 0) revert UnexpectedDelta();
            uint256 baseIn = uint256(-int256(baseAmount));
            if (baseIn > b) revert BaseInAboveMax();
            _pull(base, account, baseIn);
            return abi.encode(baseIn);
        }
        if (baseAmount < 0) revert UnexpectedDelta();
        uint256 baseOut = uint256(int256(baseAmount));
        if (action == ACTION_BID) {
            // The floor: exactly the base of the liquidity moved out, or the sale reverts as a whole. It
            // stays in the PoolManager as the hook's claims until it is settled.
            if (baseOut != _baseOf(uint128(b), s)) revert UnexpectedDelta();
            _mintClaims(base, baseOut);
            s.escrow = uint128(baseOut);
            return _pullPremium(quoteCurrency, account, a);
        }
        _take(base, account, baseOut);
        return abi.encode(baseOut);
    }

    /// @dev The bidder pays the premium into the PoolManager; the hook keeps it as claims.
    function _pullPremium(Currency quoteCurrency, address bidder, uint256 amount) private returns (bytes memory) {
        _pull(quoteCurrency, bidder, amount);
        _mintClaims(quoteCurrency, amount);
        return "";
    }

    // ------------------------------------------------------------------------------------------------
    // Views
    // ------------------------------------------------------------------------------------------------

    /// @inheritdoc IRangeCall
    function phase(uint256 id) external view returns (Phase) {
        return _phase(id);
    }

    /// @inheritdoc IRangeCall
    function quote(uint256 id)
        external
        view
        returns (uint256 price, uint256 claimNow, uint256 baseNow, uint256 strikeForAll, bool untouched)
    {
        Series storage s = series[id];
        untouched = !_stale(id, s);
        // Only a phase in which a bid or an exercise can succeed reports amounts: `Open` and `Auction` the
        // lot a sale would fix now, `Live` what an exercise in this block finds. `Void`, `Lapsed` and every
        // closed phase report zeros (deviation 10).
        Phase p = _phase(id);
        if (p == Phase.Open || p == Phase.Auction) {
            // Before the sale every token is in the range and the range is untouched: the lot and the
            // floor are the split a sale in this block would make, and there is no claim yet.
            (uint256 lotBase, uint256 notional,, uint256 floorBase) = _lot(s);
            if (p == Phase.Auction) price = _auctionPrice(s, lotBase, notional, floorBase);
            baseNow = lotBase + floorBase;
            strikeForAll = _strikeQuote(baseNow, s);
        } else if (p == Phase.Live) {
            uint256 y;
            (baseNow, y) = _principalNow(s);
            // The claim is on the range alone; the floor joins the base an exercise would buy.
            claimNow = _claimOf(s, baseNow, y);
            baseNow += s.escrow;
            strikeForAll = _strikeQuote(baseNow, s);
        }
    }

    /// @inheritdoc IRangeCall
    function seriesSlots(uint256 id) external view returns (bytes32[14] memory r) {
        Series storage s = series[id];
        assembly ("memory-safe") {
            let p := s.slot
            for { let i := 0 } lt(i, 14) { i := add(i, 1) } { mstore(add(r, shl(5, i)), sload(add(p, i))) }
        }
    }

    /// @inheritdoc IRangeCall
    function sharesOf(uint256 id, address lp) external view returns (uint128 shares, bool premiumClaimed) {
        LpPosition storage p = lpPositions[id][lp];
        return (p.shares, p.premiumClaimed);
    }

    /// @inheritdoc IRangeCall
    function poolKey() external view returns (PoolKey memory) {
        return _key();
    }

    /// @inheritdoc IRangeCall
    function activeSeries() external view returns (uint256 id0, uint256 id1) {
        uint256 w = watch;
        return (uint32(w), uint32(w >> ENTRY_BITS));
    }

    // ------------------------------------------------------------------------------------------------
    // Internal
    // ------------------------------------------------------------------------------------------------

    /// @dev Opens an unlock for one of the hook's own actions and decodes a single-word result, if any.
    function _unlock(uint256 action, uint256 id, address account, uint256 a, uint256 b) internal returns (uint256) {
        bytes memory result = _unlockPayload(abi.encode(action, id, account, a, b));
        return result.length == 0 ? 0 : abi.decode(result, (uint256));
    }

    /// @dev Keep the external call and its return-data decoder shared by all action payloads.
    function _unlockPayload(bytes memory payload) private returns (bytes memory) {
        return poolManager.unlock(payload);
    }

    /// @dev Pays `baseAmount` base and `quoteAmount` quote out of the hook's claims (§7.5); no unlock at all
    ///      when both are zero.
    function _payOut(address to, uint256 baseAmount, uint256 quoteAmount) internal {
        if (baseAmount != 0 || quoteAmount != 0) _unlock(ACTION_PAY, 0, to, baseAmount, quoteAmount);
    }

    /// @dev `burn` the hook's claims and `take` the tokens to `to`; skipped for a zero amount.
    function _send(Currency currency, address to, uint256 amount) internal {
        _burnClaims(currency, amount);
        _take(currency, to, amount);
    }

    /// @dev `burn` of `amount` of the hook's own claims; no call for a zero amount.
    function _burnClaims(Currency currency, uint256 amount) internal {
        if (amount != 0) poolManager.burn(address(this), currency.toId(), amount);
    }

    /// @dev `take` of `amount` to `to`; no call for a zero amount.
    function _take(Currency currency, address to, uint256 amount) internal {
        if (amount != 0) poolManager.take(currency, to, amount);
    }

    /// @dev `mint` of `amount` claims to the hook itself; no call for a zero amount.
    function _mintClaims(Currency currency, uint256 amount) internal {
        if (amount != 0) poolManager.mint(address(this), currency.toId(), amount);
    }

    /// @dev `sync` → `transferFrom(from → PoolManager)` → `settle()`, which must return exactly `amount`.
    function _pull(Currency currency, address from, uint256 amount) internal {
        IPoolManager manager = poolManager;
        manager.sync(currency);
        SafeTransferLib.safeTransferFrom(ERC20(Currency.unwrap(currency)), from, address(manager), amount);
        if (manager.settle() != amount) revert PaymentMismatch();
    }

    /// @dev Applies the table of §3.3 to one watch entry after a swap and returns the entry as it must be
    ///      stored afterwards: unchanged, in mode `Entered`, or zero (released) after a latch.
    function _react(uint256 e, int24 tick, uint160 sqrtPriceX96) internal returns (uint256) {
        uint256 mode = _mode(e);
        int24 entryTick = int24(uint24(e >> 32));
        if ((mode != MODE_PRESALE && mode != MODE_LIVE) || !_reached(tick, entryTick)) return e;
        uint256 id = uint32(e);
        if (mode == MODE_PRESALE) {
            emit RangeEntered(id, tick);
            return _entry(id, entryTick, uint40(e >> 56), MODE_ENTERED);
        }
        if (block.timestamp >= uint40(e >> 56)) return e;
        _latch(id, sqrtPriceX96);
        return 0;
    }

    /// @dev Packs one watch entry.
    function _entry(uint256 id, int24 tick, uint40 expiry, uint256 mode) internal pure returns (uint256) {
        return id | (uint256(uint24(tick)) << 32) | (uint256(expiry) << 56) | (mode << 96);
    }

    /// @dev Mode of the watch entry in the low bits of `e`.
    function _mode(uint256 e) internal pure returns (uint256) {
        return uint8(e >> 96);
    }

    /// @dev Stores watch word `w` with the entry at `shift` replaced by `e`.
    function _setEntry(uint256 w, uint256 shift, uint256 e) internal {
        watch = (w & ~(ENTRY_MASK << shift)) | (e << shift);
    }

    /// @dev The watch word, the shift of the entry that holds series `id` and that entry. Only called for a
    ///      series in status `PreSale` or `Live`, which always holds an entry; a missing entry is a broken
    ///      invariant and panics (0x01) instead of falling back to entry 0, which belongs to another series.
    function _entryOf(uint256 id) internal view returns (uint256 w, uint256 shift, uint256 e) {
        w = watch;
        if (uint32(w) == id) return (w, 0, w & ENTRY_MASK);
        if (uint32(w >> ENTRY_BITS) == id) return (w, ENTRY_BITS, (w >> ENTRY_BITS) & ENTRY_MASK);
        assert(false);
    }

    /// @dev Reads `sqrtPriceX96` and `tick` from the pool's `slot0`.
    function _slot0() internal view returns (uint160 sqrtPriceX96, int24 tick) {
        uint256 data = uint256(poolManager.extsload(stateSlot));
        sqrtPriceX96 = uint160(data);
        tick = int24(uint24(data >> 160));
    }

    function _key() internal view returns (PoolKey memory) {
        return PoolKey(currency0, currency1, fee, tickSpacing, IHooks(address(this)));
    }

    /// @dev Whether a pool tick meets the tick condition of a watch entry (§3.3).
    function _reached(int24 tick, int24 entryTick) internal view returns (bool) {
        return baseIsCurrency0 ? tick >= entryTick : tick < entryTick;
    }

    /// @dev Distance `d` in ticks between the pool tick and the near edge of the range (§4.1); negative when
    ///      the tick is inside the range or beyond it.
    function _distance(int24 tickLower, int24 tickUpper) internal view returns (int256) {
        (, int24 tick) = _slot0();
        // Differences between two int24 ticks always fit int256.
        unchecked {
            return baseIsCurrency0 ? int256(tickLower) - int256(tick) : int256(tick) - int256(tickUpper);
        }
    }

    /// @dev Principal `(x, y)` a removal of the whole position would return at the current pool state
    ///      (§6.2), branching on the pool tick exactly like `Pool.modifyLiquidity`.
    function _principalNow(Series storage s) internal view returns (uint256 x, uint256 y) {
        (uint160 sP, int24 tick) = _slot0();
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        uint128 l = _rangeLiquidity(s);
        uint256 a0;
        uint256 a1;
        if (tick < s.tickLower) {
            a0 = SqrtPriceMath.getAmount0Delta(sL, sU, l, false);
        } else if (tick < s.tickUpper) {
            a0 = SqrtPriceMath.getAmount0Delta(sP, sU, l, false);
            a1 = SqrtPriceMath.getAmount1Delta(sL, sP, l, false);
        } else {
            a1 = SqrtPriceMath.getAmount1Delta(sL, sU, l, false);
        }
        (x, y) = baseIsCurrency0 ? (a0, a1) : (a1, a0);
    }

    function _sqrtPrices(Series storage s) internal view returns (uint160 sL, uint160 sU) {
        sL = TickMath.getSqrtPriceAtTick(s.tickLower);
        sU = TickMath.getSqrtPriceAtTick(s.tickUpper);
    }

    function _baseOf(uint128 liquidity, Series storage s) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        return RangeCallMath.baseOf(liquidity, sL, sU, baseIsCurrency0);
    }

    /// @dev Liquidity of the series' position in the pool: every share before the sale, and the shares
    ///      less the floor's liquidity after it.
    function _rangeLiquidity(Series storage s) internal view returns (uint128) {
        return s.liquidity - s.floorLiquidity;
    }

    /// @dev The split a sale would make now. `floorLiquidity = floor(liquidity * floorBps / (10_000 +
    ///      floorBps))` leaves the range and the rest stays, so the floor is `floorBps` of the base left in
    ///      the range. `base0 = baseOf(liquidity - floorLiquidity)`, `notionalQuote = strikeQuote(base0)` and
    ///      `floorBase = baseOf(floorLiquidity)`, the base a removal of that liquidity returns while the
    ///      range is untouched.
    function _lot(Series storage s)
        internal
        view
        returns (uint256 base0, uint256 notional, uint128 floorLiquidity, uint256 floorBase)
    {
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        bool b0 = baseIsCurrency0;
        uint256 l = s.liquidity;
        // At most 128 + 14 bits, and the quotient is at most half of `l`.
        floorLiquidity = uint128(l * floorBps / (BPS + floorBps));
        base0 = RangeCallMath.baseOf(uint128(l) - floorLiquidity, sL, sU, b0);
        floorBase = RangeCallMath.baseOf(floorLiquidity, sL, sU, b0);
        notional = RangeCallMath.strikeQuote(base0, sL, sU, b0);
    }

    function _capQuote(uint256 b, Series storage s) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        return RangeCallMath.capQuote(b, sL, sU, baseIsCurrency0);
    }

    function _strikeQuote(uint256 b, Series storage s) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        return RangeCallMath.strikeQuote(b, sL, sU, baseIsCurrency0);
    }

    /// @dev Auction price of §6.6 at the current block time, for the lot `(base0, notional)` plus the floor
    ///      `e` the sale would move out of the range.
    function _auctionPrice(Series storage s, uint256 base0, uint256 notional, uint256 e)
        internal
        view
        returns (uint256)
    {
        (uint256 reserve, uint256 start) = RangeCallMath.auctionBounds(
            notional + _strikeQuote(e, s), _capQuote(base0 + e, s), s.reserveBps, AUCTION_START_MULTIPLE
        );
        return RangeCallMath.auctionPrice(reserve, start, s.auctionStart, s.auctionEnd, block.timestamp);
    }

    function _phase(uint256 id) internal view returns (Phase) {
        Series storage s = series[id];
        Status st = s.status;
        if (st == Status.PreSale) {
            if (_stale(id, s)) return Phase.Void;
            if (block.timestamp < s.auctionStart) return Phase.Open;
            if (block.timestamp >= s.auctionEnd) return Phase.Void;
            (, uint256 notional,,) = _lot(s);
            if (notional < minLotQuote) return Phase.Void;
            return Phase.Auction;
        }
        if (st == Status.Live) return block.timestamp < s.expiry ? Phase.Live : Phase.Lapsed;
        if (st == Status.None) return Phase.None;
        // Exercised, KnockedOut, Expired, Unsold map one to one, three places further on.
        return Phase(uint8(st) + 3);
    }

    /// @dev Stale (decision D9): the range was entered, or fees accrued inside it since the last deposit
    ///      or withdrawal.
    function _stale(uint256 id, Series storage s) internal view returns (bool) {
        return _entered(id) || _traded(id, s);
    }

    /// @dev Whether the watch entry of series `id` is in mode `Entered` (the `entered` flag of D9). False for a
    ///      series without an entry (it is not in `PreSale`), so `quote` works for every id.
    function _entered(uint256 id) internal view returns (bool) {
        uint256 w = watch;
        return (uint32(w) == id && _mode(w) == MODE_ENTERED)
            || (uint32(w >> ENTRY_BITS) == id && _mode(w >> ENTRY_BITS) == MODE_ENTERED);
    }

    /// @dev Whether fee growth inside the range differs, in either currency, from the value stored in the
    ///      series' position (the second witness of D9). False for a series without liquidity.
    ///      Reads exactly the slots `StateLibrary.getFeeGrowthInside` and `StateLibrary.getPositionInfo` read
    ///      (`pools[poolId]` slot0 and fee growth globals, `ticks[tickLower]` and `ticks[tickUpper]` fee growth
    ///      outside, the position's fee growth inside last) in one `extsload(bytes32[])` call, and applies the
    ///      same three branches as `getFeeGrowthInside`. Written in assembly only to keep the bytecode small.
    function _traded(uint256 id, Series storage s) internal view returns (bool traded) {
        if (s.liquidity == 0) return false;
        int24 tickLower = s.tickLower;
        int24 tickUpper = s.tickUpper;
        bytes32 positionKey = Position.calculatePositionKey(address(this), tickLower, tickUpper, bytes32(id));
        bytes32 state = stateSlot;
        IPoolManager pm = poolManager;
        assembly ("memory-safe") {
            tickLower := signextend(2, tickLower)
            tickUpper := signextend(2, tickUpper)
            // Mapping slots: keccak256(key . mappingSlot), as in StateLibrary.
            mstore(0x20, add(state, TICKS_OFFSET))
            mstore(0x00, tickLower)
            let lower := keccak256(0x00, 0x40)
            mstore(0x00, tickUpper)
            let upper := keccak256(0x00, 0x40)
            mstore(0x00, positionKey)
            mstore(0x20, add(state, POSITIONS_OFFSET))
            let pos := keccak256(0x00, 0x40)
            // extsload(bytes32[9]) in scratch memory above the free memory pointer.
            let p := mload(0x40)
            mstore(p, shl(224, 0xdbd035ff))
            mstore(add(p, 0x04), 0x20)
            mstore(add(p, 0x24), 9)
            mstore(add(p, 0x44), state) // slot0
            mstore(add(p, 0x64), add(state, 1)) // feeGrowthGlobal0X128
            mstore(add(p, 0x84), add(state, 2)) // feeGrowthGlobal1X128
            mstore(add(p, 0xa4), add(lower, 1)) // ticks[tickLower].feeGrowthOutside0X128
            mstore(add(p, 0xc4), add(lower, 2)) // ticks[tickLower].feeGrowthOutside1X128
            mstore(add(p, 0xe4), add(upper, 1)) // ticks[tickUpper].feeGrowthOutside0X128
            mstore(add(p, 0x104), add(upper, 2)) // ticks[tickUpper].feeGrowthOutside1X128
            mstore(add(p, 0x124), add(pos, 1)) // positions[key].feeGrowthInside0LastX128
            mstore(add(p, 0x144), add(pos, 2)) // positions[key].feeGrowthInside1LastX128
            if iszero(staticcall(gas(), pm, p, 0x164, p, 0x160)) {
                returndatacopy(0, 0, returndatasize())
                revert(0, returndatasize())
            }
            // Return data: offset, length, then the nine words.
            let v := add(p, 0x40)
            let tick := signextend(2, shr(160, mload(v)))
            for { let c := 0 } lt(c, 2) { c := add(c, 1) } {
                let lo := mload(add(v, shl(5, add(3, c))))
                let hi := mload(add(v, shl(5, add(5, c))))
                let inside := sub(sub(mload(add(v, shl(5, add(1, c)))), lo), hi)
                if slt(tick, tickLower) { inside := sub(lo, hi) }
                if iszero(slt(tick, tickUpper)) { inside := sub(hi, lo) }
                if iszero(eq(inside, mload(add(v, shl(5, add(7, c)))))) { traded := 1 }
            }
        }
    }

    /// @dev Moves a series from `PreSale` to `Live`: fixes `base0` and `notionalQuote` and turns its watch
    ///      entry into a `Live` entry on the cap tick. Used by the sale.
    function _goLive(uint256 id, uint256 base0, uint256 notional) internal {
        Series storage s = series[id];
        s.base0 = uint128(base0);
        s.notionalQuote = notional;
        s.status = Status.Live;
        (uint256 w, uint256 shift,) = _entryOf(id);
        _setEntry(w, shift, _entry(id, baseIsCurrency0 ? s.tickUpper : s.tickLower, s.expiry, MODE_LIVE));
    }

    /// @dev Releases the watch entry of series `id`.
    function _release(uint256 id) internal {
        (uint256 w, uint256 shift,) = _entryOf(id);
        _setEntry(w, shift, 0);
    }

    /// @dev The knock-out (transition T9), inside a third party's swap. Removes the whole position, mints
    ///      exactly the returned amounts as claims to the hook and sets the holder's claim aside.
    function _latch(uint256 id, uint160 sqrtPriceX96) internal {
        Series storage s = series[id];
        (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote) = _removeAndMint(id, s);
        uint256 claimFunded = RangeCallMath.claim(y, s.notionalQuote, _capQuote(s.base0, s));
        s.claimFunded = claimFunded;
        _writeClosure(s, x + feeBase, y + feeQuote - claimFunded, feeBase, feeQuote, sqrtPriceX96);
        s.unpaidQuote += claimFunded;
        s.status = Status.KnockedOut;
        emit KnockedOut(id, claimFunded, sqrtPriceX96);
    }

    /// @dev Writes the write-once closure fields and adds the LP pots to the series' unpaid claims.
    function _writeClosure(
        Series storage s,
        uint256 lpBase,
        uint256 lpQuote,
        uint128 feeBase,
        uint128 feeQuote,
        uint160 sqrtPriceX96
    ) internal {
        if (lpBase > type(uint128).max) revert UnexpectedDelta();
        s.lpBase = uint128(lpBase);
        s.unpaidBase = uint128(lpBase);
        s.lpQuote = lpQuote;
        s.feeBase = feeBase;
        s.feeQuote = feeQuote;
        s.unpaidQuote += lpQuote;
        s.closeSqrtPriceX96 = sqrtPriceX96;
        s.closedAt = uint40(block.timestamp);
    }

    /// @dev Closure of a void or lapsed series (T7, T11), run inside the hook's unlock when the series holds
    ///      liquidity: removes the whole position, mints exactly the returned amounts as the LP pots, records
    ///      the pool price and releases the watch entry. `close` has already burned a lapsed right.
    function _closeSeries(uint256 id) internal {
        Series storage s = series[id];
        (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote) = _removeAndMint(id, s);
        (uint160 sqrtPriceX96,) = _slot0();
        // The floor is already held as claims: it joins the LPs' base pot without a mint.
        x += feeBase + s.escrow;
        s.escrow = 0;
        _writeClosure(s, x, y + feeQuote, feeBase, feeQuote, sqrtPriceX96);
        _release(id);
        Status st = s.status == Status.Live ? Status.Expired : Status.Unsold;
        s.status = st;
        emit Closed(id, st, x, y + feeQuote, sqrtPriceX96);
    }

    /// @dev `modifyLiquidity` on the series' own position `(hook, tickLower, tickUpper, bytes32(id))`.
    function _modify(uint256 id, Series storage s, int256 liquidityDelta)
        internal
        returns (BalanceDelta callerDelta, BalanceDelta feesAccrued)
    {
        return poolManager.modifyLiquidity(
            _key(), ModifyLiquidityParams(s.tickLower, s.tickUpper, liquidityDelta, bytes32(id)), ""
        );
    }

    /// @dev Removes the whole position of a series (skipped when it holds no liquidity) and mints exactly
    ///      the returned amounts as claims to the hook. Returns the principal and the fees by role.
    function _removeAndMint(uint256 id, Series storage s)
        internal
        returns (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote)
    {
        if (s.liquidity == 0) return (0, 0, 0, 0);
        (x, y, feeBase, feeQuote) = _remove(id, s);
        (Currency b, Currency q) = _roles();
        _mintClaims(b, x + feeBase);
        _mintClaims(q, y + feeQuote);
    }

    /// @dev Removes the whole position of a series and returns the principal and the fees by role. The
    ///      amounts are `callerDelta - feesAccrued` and `feesAccrued`, never recomputed.
    function _remove(uint256 id, Series storage s)
        internal
        returns (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote)
    {
        (BalanceDelta callerDelta, BalanceDelta feesAccrued) = _modify(id, s, -int256(uint256(_rangeLiquidity(s))));
        if (callerDelta.amount0() < 0 || callerDelta.amount1() < 0) revert UnexpectedDelta();
        return _byRole(callerDelta - feesAccrued, feesAccrued);
    }

    /// @dev `(base, quote)` currencies of this deployment.
    function _roles() internal view returns (Currency, Currency) {
        Currency c0 = currency0;
        Currency c1 = currency1;
        return baseIsCurrency0 ? (c0, c1) : (c1, c0);
    }

    /// @dev The exercise inside the hook's unlock (§7.6 steps 1-8). The series is already `Exercised`, its
    ///      right burned and its watch entry released.
    function _exerciseUnlocked(ExerciseArgs memory a) internal returns (bytes memory) {
        (uint160 sqrtPriceX96,) = _slot0();
        (uint256 claimAmount, uint256 baseBought, uint256 strikePaid) = _exerciseClose(a, sqrtPriceX96);
        (Currency b, Currency q) = _roles();
        _take(b, a.holder, baseBought);
        uint256 owed;
        if (claimAmount > strikePaid) _take(q, a.holder, claimAmount - strikePaid);
        else owed = strikePaid - claimAmount;
        if (a.data.length != 0) {
            IRangeCallCallback(a.holder).onExercise(a.id, baseBought, owed, claimAmount, a.data);
        }
        if (owed != 0) _pull(q, a.holder, owed);
        return abi.encode(baseBought, strikePaid, claimAmount, sqrtPriceX96);
    }

    /// @dev §7.6 steps 2-4: removes the position, applies the guards, writes the closure and the receipt
    ///      fields, and mints the two LP pots as claims. A knocked-out series takes `_exerciseLatched`.
    function _exerciseClose(ExerciseArgs memory a, uint160 sqrtPriceX96)
        internal
        returns (uint256 claimAmount, uint256 baseBought, uint256 strikePaid)
    {
        Series storage s = series[a.id];
        if (s.status == Status.KnockedOut) return _exerciseLatched(s, a);
        (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote) = _remove(a.id, s);
        claimAmount = _claimOf(s, x, y);
        s.claimFunded = claimAmount;
        // The floor joins the base on offer: its claims are burned here, a credit inside this unlock.
        x += _takeFloor(s);
        (baseBought, strikePaid) = _exerciseTerms(s, x, claimAmount, a);
        _writeClosure(s, x - baseBought + feeBase, y - claimAmount + strikePaid + feeQuote, feeBase, feeQuote, sqrtPriceX96);
        (Currency b, Currency q) = _roles();
        _mintClaims(b, s.lpBase);
        _mintClaims(q, s.lpQuote);
    }

    /// @dev The claim of §5.2 step 3 for range principal `(x, y)`; the claim is on the range alone (swaps
    ///      never see the floor).
    function _claimOf(Series storage s, uint256 x, uint256 y) internal view returns (uint256) {
        (uint160 sL, uint160 sU) = _sqrtPrices(s);
        bool b0 = baseIsCurrency0;
        uint256 base0 = s.base0;
        return RangeCallMath.claim(
            y, RangeCallMath.strikeQuote(base0 - x, sL, sU, b0), RangeCallMath.capQuote(base0, sL, sU, b0)
        );
    }

    /// @dev Exercise of the floor after a knock-out. The closure is already written and the claim funded as
    ///      claims, so nothing is removed: the floor's unbought part and the strike join the LP pots, and the
    ///      hook's claims change by exactly what the shared tail of `_exerciseUnlocked` takes and pulls.
    function _exerciseLatched(Series storage s, ExerciseArgs memory a)
        internal
        returns (uint256 claimAmount, uint256 baseBought, uint256 strikePaid)
    {
        uint256 e = _takeFloor(s);
        claimAmount = s.claimFunded;
        (baseBought, strikePaid) = _exerciseTerms(s, e, claimAmount, a);
        uint128 toLps = uint128(e - baseBought);
        s.lpBase += toLps;
        s.unpaidBase += toLps;
        s.lpQuote += strikePaid;
        s.unpaidQuote = s.unpaidQuote + strikePaid - claimAmount;
        // The floor's claims were burned whole; the unbought part, the strike and the paid claim settle here.
        (Currency b, Currency q) = _roles();
        _mintClaims(b, toLps);
        _burnClaims(q, claimAmount);
        _mintClaims(q, strikePaid);
        emit FloorSettled(a.id, baseBought, toLps);
    }

    /// @dev §5.2 steps 3-4: the purchase out of `avail` base and the guards. Writes `baseBought`,
    ///      `strikePaid` and `claimPaid` (the exercise pays the claim at once).
    function _exerciseTerms(Series storage s, uint256 avail, uint256 claimAmount, ExerciseArgs memory a)
        internal
        returns (uint256 baseBought, uint256 strikePaid)
    {
        baseBought = a.baseToBuy < avail ? a.baseToBuy : avail;
        strikePaid = _strikeQuote(baseBought, s);
        if (claimAmount < a.minClaim) revert ClaimBelowMin();
        if (strikePaid > a.maxStrike) revert StrikeAboveMax();
        if (baseBought < a.minBaseBought) revert BaseBelowMin();
        if (baseBought == 0 && claimAmount == 0) revert NothingToExercise();
        s.baseBought = baseBought;
        s.strikePaid = strikePaid;
        s.claimPaid = true;
    }

    /// @dev Burns the floor's claims inside the hook's unlock (a credit the exercise spends) and returns it.
    function _takeFloor(Series storage s) internal returns (uint256 e) {
        e = s.escrow;
        s.escrow = 0;
        (Currency b,) = _roles();
        _burnClaims(b, e);
    }

    /// @dev Gives a pending floor to the LPs: its claims are already held, so it only joins the base pot.
    function _releaseFloor(Series storage s, uint256 id) internal {
        uint128 e = s.escrow;
        if (e == 0) return;
        s.escrow = 0;
        s.lpBase += e;
        s.unpaidBase += e;
        emit FloorSettled(id, 0, e);
    }

    /// @dev Splits a principal and a fee delta into base and quote amounts.
    function _byRole(BalanceDelta principal, BalanceDelta fees)
        internal
        view
        returns (uint256 x, uint256 y, uint128 feeBase, uint128 feeQuote)
    {
        x = uint128(principal.amount0());
        y = uint128(principal.amount1());
        feeBase = uint128(fees.amount0());
        feeQuote = uint128(fees.amount1());
        if (!baseIsCurrency0) {
            (x, y) = (y, x);
            (feeBase, feeQuote) = (feeQuote, feeBase);
        }
    }

    /// @inheritdoc RangeCallRight
    function _rightTransferable(uint256 id) internal view override returns (bool) {
        Series storage s = series[id];
        return (s.status == Status.Live && block.timestamp < s.expiry)
            || (s.status == Status.KnockedOut && !s.claimPaid);
    }
}
