// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

import {Test} from "forge-std/Test.sol";
import {Vm} from "forge-std/Vm.sol";
import {StdInvariant} from "forge-std/StdInvariant.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {SqrtPriceMath} from "v4-core/src/libraries/SqrtPriceMath.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {PoolDonateTest} from "v4-core/src/test/PoolDonateTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Drives the hook with random actions by a small set of actors. Every action checks its own
///         preconditions and is skipped when they do not hold, so every call it makes is expected to
///         succeed (the invariant run fails on any revert). It counts the actions that succeeded.
contract FloorRangeHandler is Test {
    using StateLibrary for IPoolManager;

    FloorRangeHook public immutable hook;
    IPoolManager public immutable manager;
    PoolSwapTest public immutable swapRouter;
    PoolDonateTest public immutable donateRouter;
    address public immutable curator;
    address public immutable stranger;
    bool public immutable base0;
    PoolKey internal key;
    PoolId internal poolId;
    address[3] internal lps;
    address[2] internal uws;

    uint256 public nOpen;
    uint256 public nDeposit;
    uint256 public nWithdraw;
    uint256 public nSwap;
    uint256 public nDonate;
    uint256 public nWarp;
    uint256 public nUnderwrite;
    uint256 public nExercise;
    uint256 public nRelease;
    uint256 public nInventoryClaim;
    mapping(uint256 => uint256) public inventoryBought;
    mapping(uint256 => uint256) public inventoryDeliveredEarly;
    uint256 public nSettle;
    uint256 public nClaim;
    /// @notice Hook calls that collect or pay (bound for the rounding dust of I3).
    uint256 public ops;

    /// @notice Escrow pulled at activation, per term (I8).
    mapping(uint256 => uint256) public escrowAtActivation;
    /// @notice Sum over FeesCollected of (fees - toUnderwriter), per term and currency.
    mapping(uint256 => uint256[2]) internal credited;
    /// @notice Sum over LpFeesPaid, per term and currency.
    mapping(uint256 => uint256[2]) internal lpPaid;

    /// @notice Binds the handler to the fixture.
    constructor(
        FloorRangeHook hook_,
        IPoolManager manager_,
        PoolSwapTest swapRouter_,
        PoolDonateTest donateRouter_,
        PoolKey memory key_,
        address curator_,
        address stranger_,
        address[3] memory lps_,
        address[2] memory uws_
    ) {
        hook = hook_;
        manager = manager_;
        swapRouter = swapRouter_;
        donateRouter = donateRouter_;
        key = key_;
        poolId = key_.toId();
        curator = curator_;
        stranger = stranger_;
        lps = lps_;
        uws = uws_;
        base0 = hook_.baseIsCurrency0();
    }

    // ------------------------------------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------------------------------------

    /// @notice Opens a term around the current price if the previous one is finished.
    function openTerm(uint256 seed) public {
        uint256 cur = hook.currentTermId();
        if (cur != 0) {
            IFloorRangeHook.Phase ph = hook.phaseOf(cur);
            if (ph != IFloorRangeHook.Phase.Settled && ph != IFloorRangeHook.Phase.Void) return;
        }
        (, int24 tick,,) = manager.getSlot0(poolId);
        int24 d1 = int24(int256(bound(seed, 120, 1500)));
        int24 d2 = int24(int256(bound(seed >> 32, 120, 1500)));
        uint24 maxS = uint24(bound(seed >> 64, 0, 500_000));
        uint128 maxL = uint128(bound(seed >> 160, 1_000e18, 20_000e18));
        // A minimum term size in one term out of two (then up to a quarter of the cap), none otherwise.
        uint256 minSeed = uint256(keccak256(abi.encode(seed, "minLiquidity")));
        uint128 minL = minSeed % 2 == 0 ? 0 : uint128(bound(minSeed >> 1, 1, maxL / 4));
        IFloorRangeHook.TermParams memory p = IFloorRangeHook.TermParams({
            tickLower: _floor60(tick - d1),
            tickUpper: _ceil60(tick + d2),
            depositEnd: uint40(block.timestamp + 1 hours),
            auctionEnd: uint40(block.timestamp + 2 hours),
            expiry: uint40(block.timestamp + 2 hours + bound(seed >> 96, 1 hours, 3 days)),
            minSharePips: uint24(bound(seed >> 128, 0, maxS)),
            maxSharePips: maxS,
            maxLiquidity: maxL,
            minLiquidity: minL
        });
        vm.prank(curator);
        hook.openTerm(p);
        nOpen++;
        // A first LP joins the new term at once (the other LPs may join later).
        deposit(seed >> 200, seed >> 8);
    }

    /// @notice An LP deposits into the current term (opening one first if none is in progress).
    function deposit(uint256 actorSeed, uint256 liqSeed) public {
        uint256 cur = hook.currentTermId();
        if (cur == 0 || _finished(hook.phaseOf(cur))) {
            openTerm(liqSeed);
            cur = hook.currentTermId();
        }
        if (hook.phaseOf(cur) != IFloorRangeHook.Phase.Deposit) return;
        IFloorRangeHook.Term memory t = hook.getTerm(cur);
        (uint160 s,,,) = manager.getSlot0(poolId);
        if (s <= TickMath.getSqrtPriceAtTick(t.tickLower) || s >= TickMath.getSqrtPriceAtTick(t.tickUpper)) return;
        uint128 capLeft = t.maxLiquidity - t.totalShares;
        if (capLeft == 0) return;
        uint128 l = uint128(bound(liqSeed, 1, capLeft < 5_000e18 ? capLeft : 5_000e18));
        _record();
        vm.prank(lps[actorSeed % 3]);
        hook.deposit(cur, l, type(uint256).max, type(uint256).max);
        _scan(cur);
        nDeposit++;
    }

    /// @notice An LP withdraws its whole position from a term in Deposit, Void or Settled.
    function withdraw(uint256 actorSeed, uint256 termSeed) public {
        uint256 cur = hook.currentTermId();
        if (cur == 0) return;
        uint256 id = 1 + termSeed % cur;
        IFloorRangeHook.Phase ph = hook.phaseOf(id);
        if (ph != IFloorRangeHook.Phase.Deposit && ph != IFloorRangeHook.Phase.Void && ph != IFloorRangeHook.Phase.Settled) {
            return;
        }
        // In the Deposit phase withdrawals close halfway through the window.
        if (ph == IFloorRangeHook.Phase.Deposit && block.timestamp >= hook.getTerm(id).withdrawEnd) return;
        address lp = lps[actorSeed % 3];
        if (hook.lpAccount(id, lp).shares == 0) return;
        _record();
        vm.prank(lp);
        hook.withdraw(id);
        _scan(id);
        nWithdraw++;
    }

    /// @notice A swap towards a pseudo-random price between ticks -3,000 and 3,000.
    function swap(uint256 amountSeed, int256 tickSeed) public {
        int24 target = int24(bound(tickSeed, -3000, 3000));
        uint160 ts = TickMath.getSqrtPriceAtTick(target);
        (uint160 s,,,) = manager.getSlot0(poolId);
        // Already there (the fuzzer often repeats a target): step 60 ticks back towards the middle instead.
        if (ts == s) ts = TickMath.getSqrtPriceAtTick(target > 0 ? target - 60 : target + 60);
        swapRouter.swap(
            key,
            SwapParams({zeroForOne: ts < s, amountSpecified: -int256(bound(amountSeed, 1e9, 1e21)), sqrtPriceLimitX96: ts}),
            PoolSwapTest.TestSettings({takeClaims: false, settleUsingBurn: false}),
            ""
        );
        nSwap++;
    }

    /// @notice A donation to the in-range liquidity (it reaches the term's position as fees).
    function donate(uint256 a0, uint256 a1) public {
        if (manager.getLiquidity(poolId) == 0) return;
        a0 = bound(a0, 0, 1e18);
        a1 = bound(a1, 0, 1e18);
        if (a0 == 0 && a1 == 0) return;
        donateRouter.donate(key, a0, a1, "");
        nDonate++;
    }

    /// @notice Time passes.
    function warp(uint256 secs) public {
        vm.warp(block.timestamp + bound(secs, 1, 2 days));
        nWarp++;
    }

    /// @notice A candidate fills the current term's auction.
    function underwrite(uint256 uwSeed) public {
        uint256 cur = hook.currentTermId();
        if (cur == 0 || hook.phaseOf(cur) != IFloorRangeHook.Phase.Auction) return;
        uint256 expected = _expectedEscrow(cur);
        address uw = uws[uwSeed % 2];
        _record();
        vm.prank(uw);
        (uint256 amount,) = hook.underwrite(cur, block.timestamp);
        _scan(cur);
        require(amount == expected, "I8: escrow pulled != escrowRequired(totalShares)");
        escrowAtActivation[cur] = amount;
        nUnderwrite++;
    }

    /// @notice An LP exercises part of its shares in the live term.
    function exercise(uint256 actorSeed, uint256 fracSeed) public {
        uint256 cur = hook.currentTermId();
        if (cur == 0 || hook.phaseOf(cur) != IFloorRangeHook.Phase.Live) return;
        address lp = lps[actorSeed % 3];
        uint128 shares = hook.lpAccount(cur, lp).shares;
        if (shares == 0) return;
        _record();
        vm.prank(lp);
        (uint256 delivered,) = hook.exercise(cur, uint128(1 + fracSeed % shares), 0);
        inventoryBought[cur] += delivered;
        _scan(cur);
        nExercise++;
    }

    /// @notice A stranger releases the escrow no remaining share can use.
    function release() public {
        uint256 cur = hook.currentTermId();
        if (cur == 0 || hook.releasableEscrow(cur) == 0) return;
        vm.prank(stranger);
        hook.releaseEscrow(cur);
        ops++;
        nRelease++;
    }

    /// @notice The underwriter pulls precisely the base purchased since the previous delivery.
    function claimPurchasedBase() public {
        uint256 id = hook.currentTermId();
        if (hook.phaseOf(id) != IFloorRangeHook.Phase.Live) return;
        uint256 expected = inventoryBought[id] - inventoryDeliveredEarly[id];
        if (expected == 0) return;
        address uw = hook.getTerm(id).underwriter;
        MockERC20 token = MockERC20(Currency.unwrap(base0 ? key.currency0 : key.currency1));
        uint256 before = token.balanceOf(uw);
        vm.prank(uw);
        require(hook.claimPurchasedBase(id) == expected, "early inventory amount");
        uint256 received = token.balanceOf(uw) - before;
        require(received == expected, "early wallet delivery");
        inventoryDeliveredEarly[id] += received;
        nInventoryClaim++;
    }

    /// @notice Anyone settles the current term when it can be settled.
    function settle() public {
        uint256 cur = hook.currentTermId();
        if (cur == 0) return;
        IFloorRangeHook.Phase ph = hook.phaseOf(cur);
        bool early = ph == IFloorRangeHook.Phase.Live && hook.getTerm(cur).totalShares == 0;
        if (ph != IFloorRangeHook.Phase.Expired && !early) return;
        _record();
        vm.prank(stranger);
        hook.settleTerm(cur);
        _scan(cur);
        nSettle++;
    }

    /// @notice The underwriter of a settled term claims.
    function claim(uint256 termSeed) public {
        uint256 cur = hook.currentTermId();
        if (cur == 0) return;
        uint256 id = 1 + termSeed % cur;
        if (hook.phaseOf(id) != IFloorRangeHook.Phase.Settled) return;
        IFloorRangeHook.Term memory t = hook.getTerm(id);
        if (t.underwriterClaimed) return;
        _finalClaim(id, t.underwriter);
        nClaim++;
    }

    // ------------------------------------------------------------------------------------------------
    // Drain and views for the invariant contract
    // ------------------------------------------------------------------------------------------------

    /// @notice Ends the current term, settles it if it was activated, and lets every actor withdraw and
    ///         claim on every term. Any revert fails the caller.
    function drainAll() external {
        uint256 cur = hook.currentTermId();
        if (cur == 0) return;
        IFloorRangeHook.Term memory last = hook.getTerm(cur);
        if (block.timestamp < last.expiry) vm.warp(last.expiry);
        IFloorRangeHook.Phase ph = hook.phaseOf(cur);
        if (ph == IFloorRangeHook.Phase.Expired) settle();
        for (uint256 id = 1; id <= cur; id++) {
            for (uint256 i; i < 3; i++) {
                if (hook.lpAccount(id, lps[i]).shares == 0) continue;
                _record();
                vm.prank(lps[i]);
                hook.withdraw(id);
                _scan(id);
            }
            IFloorRangeHook.Term memory t = hook.getTerm(id);
            if (t.activatedAt != 0 && !t.underwriterClaimed) {
                _finalClaim(id, t.underwriter);
            }
        }
    }

    function _finalClaim(uint256 id, address uw) private {
        vm.prank(uw);
        (, uint256 baseReceived,,) = hook.claim(id);
        require(baseReceived + inventoryDeliveredEarly[id] == inventoryBought[id], "total inventory delivered");
        ops++;
    }

    /// @notice Fees credited to LPs and LP fees paid in a term, per currency.
    function lpFeeTotals(uint256 termId) external view returns (uint256[2] memory c, uint256[2] memory p) {
        return (credited[termId], lpPaid[termId]);
    }

    // ------------------------------------------------------------------------------------------------
    // Internal
    // ------------------------------------------------------------------------------------------------

    function _finished(IFloorRangeHook.Phase ph) internal pure returns (bool) {
        return ph == IFloorRangeHook.Phase.Settled || ph == IFloorRangeHook.Phase.Void;
    }

    function _record() internal {
        vm.recordLogs();
    }

    function _scan(uint256 termId) internal {
        ops++;
        Vm.Log[] memory logs = vm.getRecordedLogs();
        for (uint256 i; i < logs.length; i++) {
            if (logs[i].emitter != address(hook) || uint256(logs[i].topics[1]) != termId) continue;
            if (logs[i].topics[0] == IFloorRangeHook.FeesCollected.selector) {
                (uint256 f0, uint256 f1, uint256 u0, uint256 u1) =
                    abi.decode(logs[i].data, (uint256, uint256, uint256, uint256));
                credited[termId][0] += f0 - u0;
                credited[termId][1] += f1 - u1;
            } else if (logs[i].topics[0] == IFloorRangeHook.LpFeesPaid.selector) {
                (uint256 p0, uint256 p1) = abi.decode(logs[i].data, (uint256, uint256));
                lpPaid[termId][0] += p0;
                lpPaid[termId][1] += p1;
            }
        }
    }

    function _expectedEscrow(uint256 termId) internal view returns (uint256) {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        uint160 sL = TickMath.getSqrtPriceAtTick(t.tickLower);
        uint160 sU = TickMath.getSqrtPriceAtTick(t.tickUpper);
        uint256 maxB = base0
            ? SqrtPriceMath.getAmount0Delta(sL, sU, t.totalShares, true)
            : SqrtPriceMath.getAmount1Delta(sL, sU, t.totalShares, true);
        uint256 k = base0 ? FullMath.mulDiv(sL, sL, 1 << 96) : FullMath.mulDiv(1 << 192, 1 << 96, sU) / sU;
        return FullMath.mulDivRoundingUp(maxB, k, 1 << 96);
    }

    function _floor60(int24 t) internal pure returns (int24) {
        return t >= 0 ? (t / 60) * 60 : -(((-t) + 59) / 60) * 60;
    }

    function _ceil60(int24 t) internal pure returns (int24) {
        return t >= 0 ? ((t + 59) / 60) * 60 : -(((-t) / 60) * 60);
    }
}

/// @notice The stateful test of section 10.3: random sequences of every action, with I1, I2, I3 and I8
///         checked after every call, and a full drain at the end of each run.
abstract contract StatefulTest is FloorRangeFixture {
    FloorRangeHandler internal handler;

    /// @notice The fixture plus the handler, funded, with its twelve actions as the only fuzz targets.
    function setUp() public virtual override {
        super.setUp();
        handler = new FloorRangeHandler(
            hook, manager, swapRouter, donateRouter, key, curator, stranger, [lpA, lpB, lpC], [uw1, uw2]
        );
        _fund(currency0, address(handler), FUNDS, address(swapRouter));
        _fund(currency1, address(handler), FUNDS, address(swapRouter));
        vm.startPrank(address(handler));
        MockERC20(Currency.unwrap(currency0)).approve(address(donateRouter), type(uint256).max);
        MockERC20(Currency.unwrap(currency1)).approve(address(donateRouter), type(uint256).max);
        vm.stopPrank();

        bytes4[] memory sel = new bytes4[](12);
        sel[0] = FloorRangeHandler.openTerm.selector;
        sel[1] = FloorRangeHandler.deposit.selector;
        sel[2] = FloorRangeHandler.withdraw.selector;
        sel[3] = FloorRangeHandler.swap.selector;
        sel[4] = FloorRangeHandler.donate.selector;
        sel[5] = FloorRangeHandler.warp.selector;
        sel[6] = FloorRangeHandler.underwrite.selector;
        sel[7] = FloorRangeHandler.exercise.selector;
        sel[8] = FloorRangeHandler.release.selector;
        sel[9] = FloorRangeHandler.settle.selector;
        sel[10] = FloorRangeHandler.claim.selector;
        sel[11] = FloorRangeHandler.claimPurchasedBase.selector;
        targetSelector(StdInvariant.FuzzSelector({addr: address(handler), selectors: sel}));
        targetContract(address(handler));
    }

    /// @dev I1, I2, I3 and I8 over every term, after every handler call. Each concrete contract declares
    ///      `invariant_fundingAndShares` with its own run settings (inline config is not inherited).
    function _checkInvariants() internal view {
        address[] memory a = _actors();
        uint256 n = hook.currentTermId();
        for (uint256 id = 1; id <= n; id++) {
            _assertSharesAreLiquidity(id, a); // I1
            _assertFunded(id); // I2
            _assertActivation(id); // I8
            assertEq(hook.getTerm(id).baseBought, handler.inventoryBought(id));
            assertEq(hook.baseClaimedEarly(id), handler.inventoryDeliveredEarly(id));
            (uint256[2] memory c, uint256[2] memory p) = handler.lpFeeTotals(id);
            assertLe(p[0], c[0], "I3: LP fees paid <= credited (0)");
            assertLe(p[1], c[1], "I3: LP fees paid <= credited (1)");
        }
        _assertSolvent(a); // I3
    }

    /// @notice After each run: drain every term; no call reverts and only rounding dust is left.
    function afterInvariant() public {
        // A run of 80 random calls contains no swap about once in two thousand runs; then one swap is made
        // here, so every drain follows at least one swap through the hook.
        if (handler.nSwap() == 0) handler.swap(1e18, 600);
        assertGt(handler.nDeposit(), 0, "deposits happened");
        assertGt(handler.nSwap(), 0, "swaps happened");
        handler.drainAll();
        uint256 n = hook.currentTermId();
        for (uint256 id = 1; id <= n; id++) {
            IFloorRangeHook.Phase ph = hook.phaseOf(id);
            assertTrue(ph == IFloorRangeHook.Phase.Settled || ph == IFloorRangeHook.Phase.Void, "every term finished");
        }
        uint256 bound_ = 2 * handler.ops() + 2;
        assertLe(_bal(currency0, address(hook)), bound_, "I3: residue0 is dust");
        assertLe(_bal(currency1, address(hook)), bound_, "I3: residue1 is dust");
    }

    /// @dev The deterministic companion: one fixed sequence in which every kind of action succeeds.
    function test_stateful_handlerReachesEveryAction() public {
        handler.deposit(0, 1_000e18 + 17); // opens term 1 first
        handler.deposit(1, 400e18);
        handler.swap(5e18, 300);
        handler.donate(1e15, 2e15);
        handler.swap(5e18, -300);
        handler.warp(1 hours); // Auction
        handler.underwrite(0);
        handler.swap(1e21, base0Above()); // base price above the range
        handler.exercise(1, 400e18 - 1); // all of lpB: a plain exit, frees escrow
        handler.release();
        handler.swap(1e21, -base0Above()); // below the floor
        handler.exercise(0, 400e18 - 1);
        handler.claimPurchasedBase();
        handler.warp(2 days);
        handler.warp(2 days); // past any expiry
        handler.settle();
        handler.withdraw(0, 0);
        handler.claim(0);
        handler.openTerm(42);
        handler.deposit(2, 10e18);
        handler.warp(2 hours); // nobody fills: Void
        handler.withdraw(2, 1);
        _checkInvariants();
        assertGt(handler.nOpen(), 1);
        assertGt(handler.nDeposit(), 2);
        assertGt(handler.nWithdraw(), 1);
        assertGt(handler.nSwap(), 3);
        assertGt(handler.nDonate(), 0);
        assertGt(handler.nWarp(), 3);
        assertGt(handler.nUnderwrite(), 0);
        assertGt(handler.nExercise(), 1);
        assertGt(handler.nRelease(), 0);
        assertGt(handler.nInventoryClaim(), 0);
        assertGt(handler.nSettle(), 0);
        assertGt(handler.nClaim(), 0);
        afterInvariant();
    }

    function base0Above() internal pure returns (int256) {
        return _baseIsCurrency0() ? int256(2900) : int256(-2900);
    }

    /// @dev I8: escrowTotal is 0 until activation; afterwards it is the amount pulled at activation, which
    ///      happened inside the auction window.
    function _assertActivation(uint256 termId) internal view {
        IFloorRangeHook.Term memory t = hook.getTerm(termId);
        if (t.activatedAt == 0) {
            assertEq(t.escrowTotal, 0, "I8: no escrow before activation");
            assertEq(t.underwriter, address(0), "I8: no underwriter before activation");
            return;
        }
        assertEq(t.escrowTotal, handler.escrowAtActivation(termId), "I8: escrowTotal never changes");
        assertGe(t.activatedAt, t.depositEnd, "I8: not before depositEnd");
        assertLt(t.activatedAt, t.auctionEnd, "I8: before auctionEnd");
    }
}

contract StatefulTest_Base0 is StatefulTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    /// forge-config: default.invariant.runs = 64
    /// forge-config: default.invariant.depth = 80
    /// forge-config: default.invariant.fail-on-revert = true
    function invariant_fundingAndShares() public view {
        _checkInvariants();
    }
}

contract StatefulTest_Base1 is StatefulTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }

    /// forge-config: default.invariant.runs = 64
    /// forge-config: default.invariant.depth = 80
    /// forge-config: default.invariant.fail-on-revert = true
    function invariant_fundingAndShares() public view {
        _checkInvariants();
    }
}
