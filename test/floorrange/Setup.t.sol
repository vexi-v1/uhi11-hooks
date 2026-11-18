// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";
import {BaseHook} from "../../src/common/BaseHook.sol";

import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {CustomRevert} from "v4-core/src/libraries/CustomRevert.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams, ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Skeleton, permissions, pool binding and `openTerm` with every hard limit.
abstract contract SetupTest is FloorRangeFixture {
    // ------------------------------------------------------------------------------------------------
    // Permissions and constructor
    // ------------------------------------------------------------------------------------------------

    /// @notice Permissions equal the address bits 0x2040; an address with other flags is rejected (I16).
    function test_permissions_matchAddressFlags() public {
        Hooks.Permissions memory p = hook.getHookPermissions();
        assertTrue(p.beforeInitialize);
        assertTrue(p.afterSwap);
        assertFalse(p.afterInitialize);
        assertFalse(p.beforeAddLiquidity);
        assertFalse(p.afterAddLiquidity);
        assertFalse(p.beforeRemoveLiquidity);
        assertFalse(p.afterRemoveLiquidity);
        assertFalse(p.beforeSwap);
        assertFalse(p.beforeDonate);
        assertFalse(p.afterDonate);
        assertFalse(p.beforeSwapReturnDelta);
        assertFalse(p.afterSwapReturnDelta);
        assertFalse(p.afterAddLiquidityReturnDelta);
        assertFalse(p.afterRemoveLiquidityReturnDelta);
        assertEq(uint160(address(hook)) & Hooks.ALL_HOOK_MASK, 0x2040);

        // An address with other flags is rejected by the base constructor.
        address wrong = address(HOOK_NAMESPACE | (uint160(9) << 16) | FLAGS | Hooks.BEFORE_SWAP_FLAG);
        (bool ok, bytes memory ret) = _rawDeploy(wrong, abi.encode(manager, base, quote, FEE, SPACING, curator));
        assertFalse(ok);
        assertEq(ret, abi.encodeWithSelector(Hooks.HookAddressNotValid.selector, wrong));
    }

    /// @notice Each bad constructor argument reverts with its own error (I15).
    function test_constructor_rejectsBadArguments() public {
        address at = address(HOOK_NAMESPACE | (uint160(9) << 16) | FLAGS);
        bytes4 invalidCurrencies = IFloorRangeHook.InvalidCurrencies.selector;
        _expectRawRevert(at, abi.encode(manager, Currency.wrap(address(0)), quote, FEE, SPACING, curator), invalidCurrencies);
        _expectRawRevert(at, abi.encode(manager, base, Currency.wrap(address(0)), FEE, SPACING, curator), invalidCurrencies);
        _expectRawRevert(at, abi.encode(manager, base, base, FEE, SPACING, curator), invalidCurrencies);
        _expectRawRevert(
            at, abi.encode(manager, base, quote, uint24(1_000_001), SPACING, curator), IFloorRangeHook.InvalidFee.selector
        );
        _expectRawRevert(
            at, abi.encode(manager, base, quote, uint24(0x800000), SPACING, curator), IFloorRangeHook.InvalidFee.selector
        );
        _expectRawRevert(
            at, abi.encode(manager, base, quote, FEE, SPACING, address(0)), IFloorRangeHook.InvalidCurator.selector
        );
        // The limit itself is accepted.
        (bool ok,) = _rawDeploy(at, abi.encode(manager, base, quote, uint24(1_000_000), SPACING, curator));
        assertTrue(ok);
    }

    /// @notice The immutables and the pool key match the deployment.
    function test_immutables_andPoolKey() public view {
        assertEq(hook.baseIsCurrency0(), _baseIsCurrency0());
        assertEq(hook.curator(), curator);
        assertEq(Currency.unwrap(hook.currency0()), Currency.unwrap(currency0));
        assertEq(Currency.unwrap(hook.currency1()), Currency.unwrap(currency1));
        assertEq(hook.fee(), FEE);
        assertEq(hook.tickSpacing(), SPACING);
        assertEq(PoolId.unwrap(hook.poolId()), PoolId.unwrap(poolId));
        PoolKey memory k = hook.poolKey();
        assertEq(PoolId.unwrap(k.toId()), PoolId.unwrap(poolId));
        assertEq(hook.currentTermId(), 0);
        assertEq(uint256(hook.phaseOf(0)), uint256(IFloorRangeHook.Phase.None));
        assertEq(uint256(hook.phaseOf(1)), uint256(IFloorRangeHook.Phase.None));
    }

    // ------------------------------------------------------------------------------------------------
    // Pool binding and callbacks
    // ------------------------------------------------------------------------------------------------

    /// @notice Only the one key can be initialised with the hook (I15).
    function test_initialize_onlyTheOnePool() public {
        bytes memory wrapped = abi.encodeWithSelector(
            CustomRevert.WrappedError.selector,
            address(hook),
            IHooks.beforeInitialize.selector,
            abi.encodeWithSelector(IFloorRangeHook.WrongPool.selector),
            abi.encodeWithSelector(Hooks.HookCallFailed.selector)
        );
        PoolKey memory k = key;
        k.fee = 500;
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);

        k = key;
        k.fee = 0x800000; // dynamic-fee flag
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);

        k = key;
        k.tickSpacing = 10;
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);

        MockERC20 other = new MockERC20("OTHER", "OTH", 18);
        (Currency a, Currency b) = Currency.wrap(address(other)) < quote
            ? (Currency.wrap(address(other)), quote)
            : (quote, Currency.wrap(address(other)));
        k = PoolKey(a, b, FEE, SPACING, IHooks(address(hook)));
        vm.expectRevert(wrapped);
        manager.initialize(k, SQRT_PRICE_1_1);

        // The right key was initialised in setUp.
        (uint160 s,) = _slot0(key);
        assertEq(s, SQRT_PRICE_1_1);
    }

    /// @notice Callbacks are PoolManager-only and unused callbacks revert (I13).
    function test_callbacks_onlyPoolManager() public {
        SwapParams memory sp;
        ModifyLiquidityParams memory mp;
        vm.startPrank(stranger);
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.beforeInitialize(stranger, key, SQRT_PRICE_1_1);
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.afterSwap(stranger, key, sp, BalanceDelta.wrap(0), ZERO_BYTES);
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.unlockCallback(ZERO_BYTES);
        vm.stopPrank();

        vm.startPrank(address(manager));
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterInitialize(stranger, key, SQRT_PRICE_1_1, 0);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeAddLiquidity(stranger, key, mp, ZERO_BYTES);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeRemoveLiquidity(stranger, key, mp, ZERO_BYTES);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeSwap(stranger, key, sp, ZERO_BYTES);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeDonate(stranger, key, 1, 1, ZERO_BYTES);
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.afterDonate(stranger, key, 1, 1, ZERO_BYTES);
        // afterSwap from the PoolManager returns its selector and no delta.
        (bytes4 sel, int128 d) = hook.afterSwap(stranger, key, sp, BalanceDelta.wrap(0), ZERO_BYTES);
        vm.stopPrank();
        assertEq(sel, IHooks.afterSwap.selector);
        assertEq(d, 0);
    }

    /// @dev Section 3.3: expiry, activatedAt, settled, extremeTick and totalShares share one slot (the
    ///      fourth of the term), which is what `afterSwap` reads.
    function test_storage_hotSlotIsOneSlot() public {
        uint256 termId = _liveTerm(1000e18, 23e18);
        _moveBase(-200);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        bytes32 termBase = keccak256(abi.encode(termId, uint256(1)));
        uint256 hot = uint256(vm.load(address(hook), bytes32(uint256(termBase) + 3)));
        assertEq(uint40(hot), t.expiry);
        assertEq(uint40(hot >> 40), t.activatedAt);
        assertEq(uint8(hot >> 80), 0); // settled == false
        assertEq(int24(uint24(hot >> 88)), t.extremeTick);
        assertEq(uint128(hot >> 112), 1023e18);
        assertEq(hot >> 240, 0);
        assertTrue(t.extremeTick != 0);
    }

    // ------------------------------------------------------------------------------------------------
    // openTerm
    // ------------------------------------------------------------------------------------------------

    /// @notice Only the curator can open a term (I12).
    function test_openTerm_onlyCurator() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        address[3] memory others = [stranger, lpA, uw1];
        for (uint256 i; i < others.length; i++) {
            vm.prank(others[i]);
            vm.expectRevert(IFloorRangeHook.NotCurator.selector);
            hook.openTerm(p);
        }
        assertEq(hook.currentTermId(), 0);
        uint256 termId = _open();
        assertEq(termId, 1);
        assertEq(hook.currentTermId(), 1);
    }

    /// @notice `openTerm` stores the configuration and emits `TermOpened`.
    function test_openTerm_storesConfigAndEmits() public {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        p.minLiquidity = 5e18;
        uint256 floorPrice = _floorPriceX96(TL, TU);
        // The deposit window is one hour: withdrawals close after its first half.
        uint40 withdrawEnd = p.depositEnd - 30 minutes;
        vm.expectEmit(true, true, true, true, address(hook));
        emit IFloorRangeHook.TermOpened(
            1, TL, TU, floorPrice, p.depositEnd, p.auctionEnd, p.expiry, MIN_SHARE, MAX_SHARE, MAX_LIQ, 5e18, withdrawEnd
        );
        uint256 termId = _openWith(p);
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        assertEq(t.tickLower, TL);
        assertEq(t.tickUpper, TU);
        assertEq(t.depositEnd, p.depositEnd);
        assertEq(t.auctionEnd, p.auctionEnd);
        assertEq(t.expiry, p.expiry);
        assertEq(t.minSharePips, MIN_SHARE);
        assertEq(t.maxSharePips, MAX_SHARE);
        assertEq(t.maxLiquidity, MAX_LIQ);
        assertEq(t.minLiquidity, 5e18);
        assertEq(t.withdrawEnd, withdrawEnd);
        assertEq(t.floorPriceX96, floorPrice);
        assertEq(t.activatedAt, 0);
        assertEq(t.totalShares, 0);
        assertEq(t.escrowTotal, 0);
        assertEq(t.underwriter, address(0));
        _assertPhase(termId, IFloorRangeHook.Phase.Deposit);
    }

    /// @notice Timing windows, fee-share bounds and the liquidity cap: on the limit succeeds, one step outside reverts (I12).
    function test_openTerm_limits_timingShareCap() public {
        IFloorRangeHook.TermParams memory p;
        uint40 now_ = uint40(block.timestamp);
        bytes4 timing = IFloorRangeHook.TimingOutsideLimits.selector;

        // Deposit window [10 minutes, 7 days].
        p = _defaultParams();
        p.depositEnd = now_ + 10 minutes;
        _expectOpenOk(p);
        p.depositEnd = now_ + 10 minutes - 1;
        _expectOpenRevert(p, timing);
        p = _defaultParams();
        p.depositEnd = now_ + 7 days;
        p.auctionEnd = p.depositEnd + 1 hours;
        p.expiry = p.auctionEnd + 1 days;
        _expectOpenOk(p);
        p.depositEnd += 1;
        _expectOpenRevert(p, timing);
        p = _defaultParams();
        p.depositEnd = now_ - 1; // negative window
        _expectOpenRevert(p, timing);

        // Auction window [10 minutes, 1 day].
        p = _defaultParams();
        p.auctionEnd = p.depositEnd + 10 minutes;
        _expectOpenOk(p);
        p.auctionEnd -= 1;
        _expectOpenRevert(p, timing);
        p = _defaultParams();
        p.auctionEnd = p.depositEnd + 1 days;
        p.expiry = p.auctionEnd + 1 days;
        _expectOpenOk(p);
        p.auctionEnd += 1;
        _expectOpenRevert(p, timing);
        p = _defaultParams();
        p.auctionEnd = p.depositEnd - 1; // negative window
        _expectOpenRevert(p, timing);

        // Live window [1 hour, 30 days].
        p = _defaultParams();
        p.expiry = p.auctionEnd + 1 hours;
        _expectOpenOk(p);
        p.expiry -= 1;
        _expectOpenRevert(p, timing);
        p.expiry = p.auctionEnd + 30 days;
        _expectOpenOk(p);
        p.expiry += 1;
        _expectOpenRevert(p, timing);
        p.expiry = p.auctionEnd - 1; // negative window
        _expectOpenRevert(p, timing);

        // Fee share: min <= max <= 500,000.
        bytes4 share = IFloorRangeHook.ShareOutsideLimits.selector;
        p = _defaultParams();
        p.maxSharePips = 500_000;
        _expectOpenOk(p);
        p.maxSharePips = 500_001;
        _expectOpenRevert(p, share);
        p = _defaultParams();
        p.minSharePips = 250_000;
        p.maxSharePips = 250_000;
        _expectOpenOk(p);
        p.minSharePips = 250_001;
        _expectOpenRevert(p, share);

        // Liquidity cap > 0.
        p = _defaultParams();
        p.maxLiquidity = 1;
        _expectOpenOk(p);
        p.maxLiquidity = 0;
        _expectOpenRevert(p, IFloorRangeHook.InvalidLiquidityCap.selector);
        // Minimum liquidity: up to the cap succeeds, one unit above it reverts.
        p = _defaultParams();
        p.maxLiquidity = 1000e18;
        p.minLiquidity = 1000e18;
        _expectOpenOk(p);
        p.minLiquidity = 1000e18 + 1;
        _expectOpenRevert(p, IFloorRangeHook.InvalidLiquidityCap.selector);
        p.maxLiquidity = 1;
        p.minLiquidity = 1;
        _expectOpenOk(p);
        p.minLiquidity = 2;
        _expectOpenRevert(p, IFloorRangeHook.InvalidLiquidityCap.selector);
    }

    /// @notice Inverted, empty, misaligned and out-of-range ticks revert (I12).
    function test_openTerm_limits_rangeShape() public {
        bytes4 invalid = IFloorRangeHook.InvalidRange.selector;
        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.tickLower, p.tickUpper) = (TU, TL); // inverted
        _expectOpenRevert(p, invalid);
        (p.tickLower, p.tickUpper) = (TL, TL); // empty
        _expectOpenRevert(p, invalid);
        (p.tickLower, p.tickUpper) = (TL + 10, TU); // misaligned lower
        _expectOpenRevert(p, invalid);
        (p.tickLower, p.tickUpper) = (TL, TU - 10); // misaligned upper
        _expectOpenRevert(p, invalid);
        (p.tickLower, p.tickUpper) = (TickMath.minUsableTick(SPACING) - SPACING, TU); // below the usable range
        _expectOpenRevert(p, invalid);
        (p.tickLower, p.tickUpper) = (TL, TickMath.maxUsableTick(SPACING) + SPACING); // above the usable range
        _expectOpenRevert(p, invalid);
    }

    /// @dev Boundary distances are measured from the live tick. Spacing 60 cannot put a boundary exactly
    ///      100 or 2,500 ticks from tick 0, so the price of the empty pool is moved first (free, F19).
    function test_openTerm_limits_boundaryDistances() public {
        bytes4 outside = IFloorRangeHook.RangeOutsideLimits.selector;
        uint256 snap = vm.snapshotState();

        // Lower boundary (distance = tick - tickLower), at tick 40. For base = currency0 this is the
        // floor distance, for base = currency1 the upside distance; both have the same limits.
        _moveTo(key, _sqrt(40));
        (, int24 tick) = _slot0(key);
        assertEq(tick, 40);
        _expectRangeOk(-60, 600); // distance 100
        _expectRangeRevert(0, 600, outside); // distance 40
        _expectRangeOk(-2460, 600); // distance 2,500
        _expectRangeRevert(-2520, 600, outside); // distance 2,560
        vm.revertToState(snap);

        // Upper boundary (distance = tickUpper - tick), at tick 20.
        _moveTo(key, _sqrt(20));
        (, tick) = _slot0(key);
        assertEq(tick, 20);
        _expectRangeOk(-600, 120); // distance 100
        _expectRangeRevert(-600, 60, outside); // distance 40
        _expectRangeOk(-600, 2520); // distance 2,500
        _expectRangeRevert(-600, 2580, outside); // distance 2,560
    }

    /// @notice A floor price below 2^32 reverts; the first one at or above it succeeds (I12).
    function test_openTerm_floorPriceTooSmall() public {
        // A second deployment whose pool sits where the floor price crosses 2^32.
        FloorRangeHook low = FloorRangeHook(
            _deployHook(
                "FloorRangeHook.sol:FloorRangeHook", abi.encode(manager, base, quote, FEE, SPACING, curator), FLAGS, 2
            )
        );
        (int24 okBoundary, int24 badBoundary) = _floorLimitBoundary();
        bool b0 = _baseIsCurrency0();
        int24 poolTick = b0 ? okBoundary + 300 : okBoundary - 300;
        PoolKey memory k = PoolKey(currency0, currency1, FEE, SPACING, IHooks(address(low)));
        manager.initialize(k, _sqrt(poolTick));

        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.tickLower, p.tickUpper) = b0 ? (badBoundary, okBoundary + 600) : (okBoundary - 600, badBoundary);
        vm.prank(curator);
        vm.expectRevert(IFloorRangeHook.FloorPriceTooSmall.selector);
        low.openTerm(p);

        (p.tickLower, p.tickUpper) = b0 ? (okBoundary, okBoundary + 600) : (okBoundary - 600, okBoundary);
        vm.prank(curator);
        uint256 termId = low.openTerm(p);
        assertGe(low.getTerm(termId).floorPriceX96, 1 << 32);
        assertEq(low.getTerm(termId).floorPriceX96, _floorPriceX96(p.tickLower, p.tickUpper));
    }

    /// @notice `openTerm` reverts before the pool is initialised.
    function test_openTerm_poolNotInitialized() public {
        FloorRangeHook fresh = FloorRangeHook(
            _deployHook(
                "FloorRangeHook.sol:FloorRangeHook", abi.encode(manager, base, quote, FEE, SPACING, curator), FLAGS, 3
            )
        );
        IFloorRangeHook.TermParams memory p = _defaultParams();
        vm.prank(curator);
        vm.expectRevert(IFloorRangeHook.PoolNotInitialized.selector);
        fresh.openTerm(p);
    }

    /// @notice A new term opens only after the previous one is Settled or Void; the old configuration is unchanged (I12).
    function test_openTerm_onlyWhenPreviousTermFinished() public {
        uint256 termId = _open();
        IFloorRangeHook.TermParams memory p = _defaultParams();
        _assertPhase(termId, IFloorRangeHook.Phase.Deposit);
        _expectOpenRevert(p, abi.encodeWithSelector(IFloorRangeHook.TermInProgress.selector, termId));
        _deposit(lpA, termId, 1000e18);
        vm.warp(depositEnd);
        _assertPhase(termId, IFloorRangeHook.Phase.Auction);
        _expectOpenRevert(_defaultParams(), abi.encodeWithSelector(IFloorRangeHook.TermInProgress.selector, termId));
        _underwrite(uw1, termId);
        _assertPhase(termId, IFloorRangeHook.Phase.Live);
        _expectOpenRevert(_defaultParams(), abi.encodeWithSelector(IFloorRangeHook.TermInProgress.selector, termId));
        vm.warp(expiry);
        _assertPhase(termId, IFloorRangeHook.Phase.Expired);
        _expectOpenRevert(_defaultParams(), abi.encodeWithSelector(IFloorRangeHook.TermInProgress.selector, termId));
        assertEq(hook.currentTermId(), termId);
        IFloorRangeHook.Term memory before = hook.getTerm(termId);
        hook.settleTerm(termId);
        _assertPhase(termId, IFloorRangeHook.Phase.Settled);
        // After Settled a new term opens; the old term's configuration is unchanged.
        uint256 next = _open();
        assertEq(next, termId + 1);
        _assertPhase(next, IFloorRangeHook.Phase.Deposit);
        IFloorRangeHook.Term memory afterSettle = hook.getTerm(termId);
        assertEq(afterSettle.tickLower, before.tickLower);
        assertEq(afterSettle.tickUpper, before.tickUpper);
        assertEq(afterSettle.depositEnd, before.depositEnd);
        assertEq(afterSettle.auctionEnd, before.auctionEnd);
        assertEq(afterSettle.expiry, before.expiry);
        assertEq(afterSettle.minSharePips, before.minSharePips);
        assertEq(afterSettle.maxSharePips, before.maxSharePips);
        assertEq(afterSettle.maxLiquidity, before.maxLiquidity);
        assertEq(afterSettle.floorPriceX96, before.floorPriceX96);
        assertEq(hook.currentTermId(), next);
    }

    /// @notice New terms open after void terms and earlier configurations do not change (I12).
    function test_openTerm_afterVoidTerms() public {
        // Void because nobody deposited.
        uint256 t1 = _open();
        IFloorRangeHook.Term memory before1 = hook.getTerm(t1);
        vm.warp(depositEnd);
        _assertPhase(t1, IFloorRangeHook.Phase.Void);
        uint256 t2 = _open();
        assertEq(t2, 2);
        // Void because nobody underwrote.
        _deposit(lpA, t2, 1000e18);
        vm.warp(auctionEnd);
        _assertPhase(t2, IFloorRangeHook.Phase.Void);
        uint256 t3 = _open();
        assertEq(t3, 3);
        _assertPhase(t3, IFloorRangeHook.Phase.Deposit);
        // The configuration of the first term did not change.
        IFloorRangeHook.Term memory after1 = hook.getTerm(t1);
        assertEq(keccak256(abi.encode(after1)), keccak256(abi.encode(before1)));
        _assertPhase(t1, IFloorRangeHook.Phase.Void);
        _assertPhase(t2, IFloorRangeHook.Phase.Void);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    function _rawDeploy(address at, bytes memory args) internal returns (bool ok, bytes memory ret) {
        vm.etch(at, abi.encodePacked(vm.getCode("FloorRangeHook.sol:FloorRangeHook"), args));
        (ok, ret) = at.call("");
    }

    function _expectRawRevert(address at, bytes memory args, bytes4 err) internal {
        (bool ok, bytes memory ret) = _rawDeploy(at, args);
        assertFalse(ok);
        assertEq(ret, abi.encodeWithSelector(err));
    }

    function _expectOpenOk(IFloorRangeHook.TermParams memory p) internal {
        uint256 snap = vm.snapshotState();
        vm.prank(curator);
        uint256 termId = hook.openTerm(p);
        assertEq(termId, hook.currentTermId());
        assertEq(hook.getTerm(termId).tickLower, p.tickLower);
        vm.revertToState(snap);
    }

    function _expectOpenRevert(IFloorRangeHook.TermParams memory p, bytes4 err) internal {
        _expectOpenRevert(p, abi.encodeWithSelector(err));
    }

    function _expectOpenRevert(IFloorRangeHook.TermParams memory p, bytes memory err) internal {
        vm.prank(curator);
        vm.expectRevert(err);
        hook.openTerm(p);
    }

    function _expectRangeOk(int24 tl, int24 tu) internal {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.tickLower, p.tickUpper) = (tl, tu);
        _expectOpenOk(p);
    }

    function _expectRangeRevert(int24 tl, int24 tu, bytes4 err) internal {
        IFloorRangeHook.TermParams memory p = _defaultParams();
        (p.tickLower, p.tickUpper) = (tl, tu);
        _expectOpenRevert(p, err);
    }

    /// @dev The floor boundary (a multiple of 60) whose floor price is the smallest one >= 2^32, and the
    ///      next boundary one spacing further down in base price, whose floor price is below 2^32.
    function _floorLimitBoundary() internal pure returns (int24 okBoundary, int24 badBoundary) {
        if (_baseIsCurrency0()) {
            // K = sL^2 / 2^96 grows with tickLower.
            int24 t = (TickMath.getTickAtSqrtPrice(uint160(1 << 64)) / SPACING) * SPACING;
            while (_floorPriceX96(t, t + SPACING) < (1 << 32)) t += SPACING;
            while (_floorPriceX96(t - SPACING, t) >= (1 << 32)) t -= SPACING;
            return (t, t - SPACING);
        }
        // K = 2^288 / sU^2 falls as tickUpper grows.
        int24 u = (TickMath.getTickAtSqrtPrice(uint160(1 << 128)) / SPACING) * SPACING;
        while (_floorPriceX96(u - SPACING, u) < (1 << 32)) u -= SPACING;
        while (_floorPriceX96(u, u + SPACING) >= (1 << 32)) u += SPACING;
        return (u, u + SPACING);
    }
}

contract SetupTest_Base0 is SetupTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract SetupTest_Base1 is SetupTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
