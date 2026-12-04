// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {stdError} from "forge-std/StdError.sol";
import {console2} from "forge-std/console2.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallHandler} from "./RangeCallHandler.sol";
import {RangeCallProbeRouter} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";

import {Currency} from "v4-core/src/types/Currency.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Invariants checked across many swaps or from the outside (I4 with the probe router, I6 and I22
///         under fuzzed swap sequences with two live series, I23, I12 for the latch).
abstract contract RangeCallInvariantsTest is RangeCallSoldFixture {
    uint256 internal id2;
    int24 internal lo2;
    int24 internal hi2;

    /// A second sold series, document range [300, 800], so two cap ticks are live.
    function setUp() public virtual override {
        super.setUp();
        (lo2, hi2) = _range(300, 800);
        (uint40 s2,,) = _schedule();
        vm.prank(curator);
        id2 = hook.openSeries(lo2, hi2, s2, s2 + 1 hours, s2 + 2 days, RESERVE_BPS, MAX_BASE);
        _deposit(lpC, id2, _liquidityFor(lo2, hi2, 1500e18));
        vm.warp(s2 + 30 minutes);
        _bid(bidder, id2, stranger);
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Live));
    }

    /// I4 (L7): a probe router reads the hook's PoolManager delta right after a third party's swap that latches
    /// both series, inside its own unlock: zero in both currencies.
    function test_I4_probeRouter_hookDeltaZeroRightAfterALatchingSwap() public {
        RangeCallProbeRouter probe = new RangeCallProbeRouter(manager, address(hook));
        MockERC20(Currency.unwrap(currency0)).mint(stranger, 1e30);
        MockERC20(Currency.unwrap(currency1)).mint(stranger, 1e30);
        vm.startPrank(stranger);
        MockERC20(Currency.unwrap(currency0)).approve(address(probe), type(uint256).max);
        MockERC20(Currency.unwrap(currency1)).approve(address(probe), type(uint256).max);
        bool up = !b0; // zeroForOne for a price rise
        probe.swap(key, SwapParams(up, -1e30, TickMath.getSqrtPriceAtTick(_poolTick(900))));
        vm.stopPrank();
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut), "first latched");
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.KnockedOut), "second latched");
        assertEq(probe.hookDelta0(), 0, "hook delta 0 after the swap");
        assertEq(probe.hookDelta1(), 0, "hook delta 1 after the swap");
        _assertCustody(id2);
    }

    /// I6, I22, I3: a fuzzed sequence of six third-party swaps (exact input or exact output, up or down, to
    /// document ticks between -1000 and +1500) with two live series never reverts because of the hook, and
    /// after every swap no series is `Live` with the tick at or beyond its cap tick; claims equal the ledgers.
    function testFuzz_I6_I22_latchCompleteness_underRandomSwaps(uint256 seed) public {
        for (uint256 i; i < 6; ++i) {
            seed = uint256(keccak256(abi.encode(seed, i)));
            int24 target = int24(int256(seed % 2500)) - 1000;
            bool exactOut = (seed >> 128) % 2 == 1;
            uint160 limit = TickMath.getSqrtPriceAtTick(_poolTick(target));
            uint160 now_ = _sqrtPrice();
            if (limit == now_) continue;
            bool zeroForOne = limit < now_;
            int256 amount = exactOut ? int256(uint256(1e30)) : -1e30;
            _swap(key, zeroForOne, amount, limit);
            int24 t = _tick();
            uint256[2] memory ids = [id, id2];
            for (uint256 k; k < 2; ++k) {
                (int24 l, int24 h) = _ticksOf(ids[k]);
                if (_filled(t, l, h)) {
                    assertTrue(_phaseOf(ids[k]) != uint8(IRangeCall.Phase.Live), "I6: no live series beyond its cap");
                }
            }
            _assertCustody(id2);
        }
    }

    /// I6 non-vacuity: a deterministic sequence through both caps and back latches both, in one swap each.
    function test_I6_I22_deterministicSequence_latchesBoth() public {
        _swapToDocTick(750);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut));
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Live), "second not yet");
        _swap(key, b0, int256(uint256(1e18)), TickMath.getSqrtPriceAtTick(_poolTick(-300)));
        _swap(key, !b0, int256(uint256(1e30)), TickMath.getSqrtPriceAtTick(_poolTick(900)));
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.KnockedOut), "exact output crossing latches the second");
        _assertCustody(id2);
    }

    /// I22 (L8): a crossing swap given gas between the cost of the same swap with the latch disarmed and its
    /// cost with the latch reverts as a whole: the series is still `Live`, its position and the pool price are
    /// unchanged. With enough gas the same call succeeds and latches.
    function test_I22_tooLittleGasForTheLatch_revertsAsAWhole() public {
        bytes memory call = abi.encodeCall(
            swapRouter.swap,
            (
                key,
                SwapParams(!b0, -1e30, TickMath.getSqrtPriceAtTick(_poolTick(750))),
                PoolSwapTest.TestSettings(false, false),
                ""
            )
        );
        uint256 snap = vm.snapshotState();
        hook.harnessSetMode(id, 0); // disarm the first series; the second is not reached at +750
        vm.prank(swapper);
        uint256 g = gasleft();
        (bool ok,) = address(swapRouter).call(call);
        uint256 disarmed = g - gasleft();
        assertTrue(ok, "disarmed swap");
        vm.revertToState(snap);
        snap = vm.snapshotState();
        vm.prank(swapper);
        g = gasleft();
        (ok,) = address(swapRouter).call(call);
        uint256 armed = g - gasleft();
        assertTrue(ok, "armed swap");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.KnockedOut));
        vm.revertToState(snap);
        assertGt(armed, disarmed, "the latch costs gas");

        uint160 priceBefore = _sqrtPrice();
        vm.prank(swapper);
        (ok,) = address(swapRouter).call{gas: disarmed + (armed - disarmed) / 2}(call);
        assertFalse(ok, "reverts as a whole");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
        assertEq(_positionLiquidity(id), liq, "position intact");
        assertEq(_sqrtPrice(), priceBefore, "price unchanged");
        console2.log("gas, crossing swap without / with the latch (one series, fees pending):", disarmed, armed);
    }

    /// I12: after expiry the latch does not fire, even for a swap far beyond the cap.
    function test_I12_noLatchAfterExpiry() public {
        vm.warp(expiry);
        _swapToDocTick(1200);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Lapsed), "lapsed, not latched");
        assertEq(_positionLiquidity(id), liq, "position untouched");
        assertEq(_phaseOf(id2), uint8(IRangeCall.Phase.Lapsed), "second lapsed too (shorter expiry)");
    }

    /// I23: the curator cannot exercise, claim, close early, redeem, withdraw, bid for free or redirect
    /// anything; the hook has no setter, owner, pause or upgrade function (calls to such selectors revert
    /// with empty data because the contract has no fallback).
    function test_I23_noPrivilege() public {
        _toInside(400);
        vm.startPrank(curator);
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.exercise(id, type(uint128).max, 0, type(uint256).max, "");
        vm.expectRevert(IRangeCall.NotHolder.selector);
        hook.claim(id);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.close(id);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.redeem(id);
        vm.expectRevert(_wrongPhase(IRangeCall.Phase.Live));
        hook.withdraw(id, 1);
        vm.expectRevert(IRangeCall.NoShares.selector);
        hook.claimPremium(id);
        vm.expectRevert(stdError.arithmeticError); // no allowance
        hook.transferFrom(holder, curator, id, 1);
        vm.stopPrank();
        string[8] memory setters = [
            "setCurator(address)",
            "transferOwnership(address)",
            "owner()",
            "pause()",
            "setMinLotQuote(uint256)",
            "upgradeTo(address)",
            "sweep(address,address,uint256)",
            "setFee(uint24)"
        ];
        for (uint256 i; i < setters.length; ++i) {
            vm.prank(curator);
            (bool ok, bytes memory ret) = address(hook).call(abi.encodeWithSignature(setters[i], curator));
            assertFalse(ok, setters[i]);
            assertEq(ret.length, 0, "no such function");
        }
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "nothing changed");
        assertEq(hook.balanceOf(holder, id), 1);
    }
}

contract RangeCallInvariantsBase0Test is RangeCallInvariantsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallInvariantsBase1Test is RangeCallInvariantsTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}

/// @notice V1 and V2 (SPEC §10.3): the stateful run over `RangeCallHandler`. After every call: the handler
///         saw no failure of a call that had to succeed (rule 3 of §10.2, which covers I22 for swaps), I3 with
///         the donations as the slack, I6, I16, I24 for every series id (ledger equal to the ghost ledger,
///         and within the dust bound of what is owed) and I25 for every series id. V2 drives the handler
///         through a full life cycle and asserts that every action succeeded at least once.
abstract contract RangeCallStatefulTest is RangeCallFixture {
    RangeCallHandler internal handler;

    /// Background option A, the handler, and the target selectors of the run.
    function setUp() public virtual override {
        super.setUp();
        (int24 l, int24 h) = _range(STRIKE, CAP);
        _addBackground(key, 20 * _liquidityFor(l, h, 1000e18));
        handler = new RangeCallHandler(hook, manager, swapRouter, curator, swapper, lpA, lpB);
        targetContract(address(handler));
        // With a floor, the run also exercises knocked-out rights for their floor and redeems after expiry.
        bytes4[] memory sel = new bytes4[](floorBps() == 0 ? 13 : 20);
        sel[0] = RangeCallHandler.open.selector;
        sel[1] = RangeCallHandler.deposit.selector;
        sel[2] = RangeCallHandler.withdraw.selector;
        sel[3] = RangeCallHandler.warp.selector;
        sel[4] = RangeCallHandler.bid.selector;
        sel[5] = RangeCallHandler.swap.selector;
        sel[6] = RangeCallHandler.exercise.selector;
        sel[7] = RangeCallHandler.claim.selector;
        sel[8] = RangeCallHandler.close.selector;
        sel[9] = RangeCallHandler.redeem.selector;
        sel[10] = RangeCallHandler.claimPremium.selector;
        sel[11] = RangeCallHandler.donate.selector;
        sel[12] = RangeCallHandler.open.selector; // opening twice as often keeps series coming
        if (floorBps() != 0) {
            sel[13] = RangeCallHandler.exerciseAfterKnockOut.selector;
            sel[14] = RangeCallHandler.exerciseAfterKnockOut.selector;
            sel[15] = RangeCallHandler.redeemAfterExpiry.selector;
            // More sales and more time, so knock-outs with a pending floor are common enough to reach.
            sel[16] = RangeCallHandler.warpAndBid.selector;
            sel[17] = RangeCallHandler.warpAndBid.selector;
            sel[18] = RangeCallHandler.warp.selector;
            sel[19] = RangeCallHandler.swap.selector;
        }
        targetSelector(FuzzSelector(address(handler), sel));
    }

    /// V1: every check, after every call of the run (with the floor's F1-F5, F7 and F8; at `floorBps = 0` they
    /// reduce to the checks of the run without a floor).
    function invariant_V1_I3_I6_I16_I24_I25() public {
        _checkAll();
    }

    // ------------------------------------------------------------------------------------------------
    // Checks
    // ------------------------------------------------------------------------------------------------

    function _checkAll() internal {
        assertFalse(handler.ghostFailed(), handler.failure());
        uint256 n = handler.lastId();
        uint256 sumB;
        uint256 sumQ;
        uint256 active;
        for (uint256 i = 1; i <= n; ++i) {
            RangeCallHook.Series memory s = hook.harnessSeries(i);
            _checkLedger(i, s);
            _checkWriteOnce(i, s);
            _checkBounds(i, s);
            _checkFloor(i, s);
            _checkFloorReach(i, s);
            sumB += uint256(s.unpaidBase) + s.escrow;
            sumQ += s.unpaidQuote;
            if (s.status == IRangeCall.Status.PreSale || s.status == IRangeCall.Status.Live) ++active;
        }
        assertLe(active, 2, "I16: at most two series in PreSale or Live");
        // F1 (and I3 for base): the hook's base claims are the series' escrows plus their unpaid base.
        assertEq(_claims(base), sumB + handler.donatedClaimsBase(), "F1/I3 base claims == escrow + ledgers + donations");
        assertEq(_claims(quoteC), sumQ + handler.donatedClaimsQuote(), "I3 quote claims == ledgers + donations");
        assertEq(_erc20(base, address(hook)), handler.donatedErc20Base(), "I3 base ERC-20 == donations");
        assertEq(_erc20(quoteC, address(hook)), handler.donatedErc20Quote(), "I3 quote ERC-20 == donations");
    }

    /// @dev I24 for one series: the ledger equals the ghost ledger and covers what its LPs and holder are owed
    ///      within `n` wei per pot, `n` the LPs it ever had.
    function _checkLedger(uint256 i, RangeCallHook.Series memory s) internal view {
        assertEq(s.unpaidBase, handler.ghostBase(i), "I24 base ledger == ghost");
        assertEq(s.escrow, handler.ghostEscrow(i), "F1 escrow == ghost escrow");
        assertEq(s.unpaidQuote, handler.ghostQuote(i), "I24 quote ledger == ghost");
        uint256 owedB;
        uint256 owedQ;
        address[2] memory lps = handler.lpList();
        if (s.liquidity != 0) {
            for (uint256 j; j < 2; ++j) {
                (uint128 sh, bool claimed) = hook.sharesOf(i, lps[j]);
                if (sh == 0) continue;
                owedB += FullMath.mulDiv(s.lpBase, sh, s.liquidity);
                owedQ += FullMath.mulDiv(s.lpQuote, sh, s.liquidity);
                if (!claimed) owedQ += FullMath.mulDiv(s.premium, sh, s.liquidity);
            }
        }
        if (s.status == IRangeCall.Status.KnockedOut && !s.claimPaid) owedQ += s.claimFunded;
        uint256 nLp = handler.lpCount(i);
        assertGe(s.unpaidQuote, owedQ, "I24 quote covers what is owed");
        assertLe(s.unpaidQuote - owedQ, 2 * nLp, "I24 quote dust <= 2n");
        assertGe(s.unpaidBase, owedB, "I24 base covers what is owed");
        assertLe(s.unpaidBase - owedB, nLp, "I24 base dust <= n");
    }

    /// @dev I25 for one series: liquidity from `auctionStart` on, the sale fields and the closure fields never
    ///      change after they are fixed.
    function _checkWriteOnce(uint256 i, RangeCallHook.Series memory s) internal view {
        if (handler.liquidityFrozen(i)) assertEq(s.liquidity, handler.frozenLiquidity(i), "I25 liquidity");
        bytes32 sale = handler.saleHash(i);
        if (sale != bytes32(0)) {
            assertEq(keccak256(abi.encode(s.base0, s.notionalQuote, s.premium)), sale, "I25 sale fields");
        }
        bytes32 closure = handler.closureHash(i);
        if (closure != bytes32(0)) assertEq(handler.closureOf(s), closure, "I25 closure fields");
    }

    /// @dev I16 (the limits of §8 and the lot under `maxBase`) and I6 (no live series at or beyond its cap).
    function _checkBounds(uint256 i, RangeCallHook.Series memory s) internal view {
        int256 width = int256(s.tickUpper) - int256(s.tickLower);
        assertTrue(width >= 480 && width <= 960 && width % 10 == 0, "I16 width");
        assertTrue(s.auctionEnd - s.auctionStart >= 10 minutes && s.auctionEnd - s.auctionStart <= 2 hours, "I16 auction");
        assertTrue(s.expiry > s.auctionEnd && s.expiry - s.auctionStart <= 7 days, "I16 term");
        assertTrue(s.reserveBps >= 10 && s.reserveBps <= 200, "I16 reserve");
        assertLe(_baseOut(s.tickLower, s.tickUpper, s.liquidity), s.maxBase, "I16 baseOf(liquidity) <= maxBase");
        if (hook.phase(i) == IRangeCall.Phase.Live) {
            assertFalse(_filled(_tick(), s.tickLower, s.tickUpper), "I6: no live series at or beyond its cap");
        }
    }

    /// @dev F2, F3, F7, F8 for one series: what the series ever held in base (`x` of its closing removal, the base
    ///      fees and the escrow at sale) is what the holder bought plus the LP pot plus the floor still pending;
    ///      the holder never buys more than `x` plus the floor (only the floor after a knock-out), at the strike;
    ///      and a series without liquidity or without shares holds no escrow.
    function _checkFloor(uint256 i, RangeCallHook.Series memory s) internal view {
        uint256 e = handler.escrowAtSale(i);
        if (s.status == IRangeCall.Status.Live) assertEq(s.escrow, e, "F2 escrow fixed after the sale");
        if (s.status >= IRangeCall.Status.Exercised) {
            uint256 x = handler.ghostX(i);
            assertEq(
                x + s.feeBase + e, s.baseBought + s.lpBase + s.escrow, "F2 x + feeBase + escrowAtSale == bought + lpBase + escrow"
            );
            assertLe(s.baseBought, x + e, "F3 bought <= x + escrowAtSale");
            if (s.status == IRangeCall.Status.KnockedOut) assertLe(s.baseBought, e, "F3 bought <= escrowAtSale after a latch");
            assertEq(s.strikePaid, _strikeQuote(s.tickLower, s.tickUpper, s.baseBought), "F3 strike == strikeQuote(bought)");
            if (s.status != IRangeCall.Status.KnockedOut) assertEq(s.escrow, 0, "F2 no escrow after an exercise or a closure");
        }
        address[2] memory lps = handler.lpList();
        (uint128 sh0,) = hook.sharesOf(i, lps[0]);
        (uint128 sh1,) = hook.sharesOf(i, lps[1]);
        if (s.liquidity == 0 || sh0 + sh1 == 0) assertEq(s.escrow, 0, "F7 no escrow once every LP left");
        // F8: nothing leaves the range before the sale (or ever, on an unsold series), and the sale moves
        // exactly the floor's liquidity. The position holds the LP shares less that liquidity while the
        // series is open or live, and nothing once it is closed.
        if (s.status == IRangeCall.Status.PreSale || s.status == IRangeCall.Status.Unsold) {
            assertEq(s.escrow, 0, "F8 no escrow without a sale");
            assertEq(s.floorLiquidity, 0, "F8 no floor liquidity without a sale");
        } else if (s.status != IRangeCall.Status.None) {
            uint256 f = hook.floorBps();
            assertEq(s.floorLiquidity, uint256(s.liquidity) * f / (10_000 + f), "F8 floor liquidity fixed by the sale");
        }
        assertEq(
            _positionLiquidity(i),
            s.status >= IRangeCall.Status.Exercised ? 0 : s.liquidity - s.floorLiquidity,
            "F8 position == shares - floor liquidity until the closure"
        );
    }

    /// @dev F4 and F5 for one series, by calls that revert: before expiry, the holder's
    ///      `exerciseWithMinBase(id, max, escrowAtSale, ...)` succeeds on a live series and, on a knocked-out one
    ///      with its floor pending, delivers exactly the floor at `strikeQuote(escrowAtSale)` plus the funded
    ///      claim; at or after expiry, or with no floor, the knocked-out right cannot be exercised; and no LP can
    ///      redeem while the floor is pending before expiry.
    function _checkFloorReach(uint256 i, RangeCallHook.Series memory s) internal {
        uint256 e = handler.escrowAtSale(i);
        if (hook.balanceOf(address(handler.buyer()), i) != 0) {
            if (s.status == IRangeCall.Status.Live && block.timestamp < s.expiry && e != 0) {
                (bool ok, bytes memory err, uint256 bb,,,) = _probe(i, uint128(e), 0, type(uint256).max);
                assertTrue(ok, string.concat("F4 live exercise with minBase = escrowAtSale: ", vm.toString(err)));
                assertGe(bb, e, "F4 live: at least the floor");
            } else if (s.status == IRangeCall.Status.KnockedOut && !s.claimPaid) {
                if (s.escrow != 0 && block.timestamp < s.expiry) {
                    uint256 k = _strikeQuote(s.tickLower, s.tickUpper, e);
                    (bool ok, bytes memory err, uint256 bb, uint256 sp, uint256 cl, uint256 got) =
                        _probe(i, uint128(e), s.claimFunded, k);
                    assertTrue(ok, string.concat("F4 latched exercise with minBase = escrowAtSale: ", vm.toString(err)));
                    assertEq(bb, e, "F4 the whole floor");
                    assertEq(got, e, "F4 the holder received the floor");
                    assertEq(sp, k, "F4 at strikeQuote(escrowAtSale)");
                    assertEq(cl, s.claimFunded, "F4 plus the funded claim");
                } else {
                    (bool ok, bytes memory err,,,,) = _probe(i, 0, 0, type(uint256).max);
                    assertFalse(ok, "F4 no latched exercise without a floor or after expiry");
                    assertEq(err, _wrongPhase(IRangeCall.Phase.KnockedOut), "F4 WrongPhase(KnockedOut)");
                }
            }
        }
        if (s.status == IRangeCall.Status.KnockedOut && s.escrow != 0 && block.timestamp < s.expiry) {
            address[2] memory lps = handler.lpList();
            for (uint256 j; j < 2; ++j) {
                (uint128 sh,) = hook.sharesOf(i, lps[j]);
                if (sh == 0) continue;
                vm.prank(lps[j]);
                try hook.redeem(i) {
                    assertTrue(false, "F5 redeem succeeded while the floor is pending");
                } catch (bytes memory err) {
                    assertEq(err, abi.encodeWithSelector(IRangeCall.FloorPending.selector), "F5 FloorPending");
                }
            }
        }
    }

    function _probe(uint256 i, uint128 minBase, uint256 minClaim, uint256 maxStrike)
        internal
        returns (bool ok, bytes memory err, uint256 bb, uint256 sp, uint256 cl, uint256 got)
    {
        try handler.probeExercise(i, minBase, minClaim, maxStrike) {
            revert("probe returned");
        } catch (bytes memory raw) {
            (ok, err, bb, sp, cl, got) = abi.decode(raw, (bool, bytes, uint256, uint256, uint256, uint256));
        }
    }

    // ------------------------------------------------------------------------------------------------
    // V2: the deterministic walk
    // ------------------------------------------------------------------------------------------------

    function _doc() internal view returns (int256) {
        return b0 ? int256(_tick()) : -int256(_tick());
    }

    /// @dev Seed for `open`: strike at document tick `strikeDoc` (a multiple of 10, 100 to 599 ticks above the
    ///      price), width `480 + 10 * widthIdx`, `auctionStart = now + 31 minutes`, an 80-minute auction and
    ///      `expiry = auctionEnd + 1 hours + termExtra`.
    function _openSeed(int256 strikeDoc, uint256 widthIdx, uint256 termExtra) internal view returns (uint256) {
        uint256 f0 = uint256(strikeDoc - _doc() - 100);
        assertLt(f0, 500, "strike offset");
        return f0 | (widthIdx << 32) | (uint256(50 minutes) << 96) | (termExtra << 128) | (uint256(10) << 160);
    }

    function _slotOf(uint256 sid) internal view returns (uint256) {
        (uint256 a0,) = hook.activeSeries();
        return a0 == sid ? 0 : 1;
    }

    function _warpTo(uint256 ts) internal {
        while (block.timestamp < ts) {
            uint256 d = ts - block.timestamp;
            // `warp(seed)` adds `60 + (seed >> 8) % 20 minutes` for an odd seed not divisible by 8.
            uint256 step = d > 20 minutes ? 20 minutes - 1 : d < 60 ? 0 : d - 60;
            handler.warp((step << 8) | 1);
            _checkAll();
        }
    }

    function _swapTo(int256 doc) internal {
        handler.swap(uint256(doc + 1500));
        _checkAll();
    }

    function _openPair(int256 s1, int256 s2, uint256 termExtra) internal returns (uint256 x, uint256 y) {
        handler.open(_openSeed(s1, 1, termExtra));
        x = handler.lastId();
        handler.open(_openSeed(s2, 1, termExtra));
        y = handler.lastId();
        assertEq(y, x + 1, "both opened");
        _checkAll();
    }

    function _fund(uint256 sid, uint256 lpIdx, uint256 tokens) internal {
        handler.deposit(lpIdx, _slotOf(sid), tokens - 1200e18);
        _checkAll();
    }

    function _sellBoth(uint256 x, uint256 y) internal {
        _warpTo(hook.harnessSeries(x).auctionStart + 30 minutes);
        handler.bid(_slotOf(x));
        handler.bid(_slotOf(y));
        assertEq(_phaseOf(x), uint8(IRangeCall.Phase.Live), "x sold");
        assertEq(_phaseOf(y), uint8(IRangeCall.Phase.Live), "y sold");
        _checkAll();
    }

    function _exercise(uint256 sid, uint256 mode, uint256 targetSeed) internal {
        handler.exercise(mode, _slotOf(sid), targetSeed);
        IRangeCall.Status st = _status(sid);
        assertTrue(st == IRangeCall.Status.Exercised, "exercised");
        _checkAll();
    }

    function _payLps(uint256 sid) internal {
        handler.claimPremium(1, sid - 1);
        handler.redeem(0, sid - 1);
        handler.redeem(1, sid - 1);
        _checkAll();
    }

    /// V2: a full life cycle through the handler: two series exercised cash-only and partially, two more
    /// where one exercise's nested swap latches the other (then claimed), two exercised with the full purchase
    /// from the balance and selling into the pool, one void and one lapsed series closed; deposits,
    /// withdrawals, donations, swaps both ways, premiums and redemptions. Every check of V1 after every call,
    /// and every action counter is non-zero at the end.
    function test_V2_deterministicWalk_everyActionSucceeds() public {
        // Round A: [200, 690] and [300, 800]; cash-only and partial at +400.
        (uint256 s1, uint256 s2) = _openPair(200, 300, 1 days);
        _fund(s1, 0, 1200e18);
        _fund(s1, 1, 1200e18);
        _fund(s2, 0, 1200e18);
        _fund(s2, 1, 1200e18);
        handler.withdraw(1, _slotOf(s1), 1e20);
        for (uint256 k; k < 4; ++k) {
            handler.donate(k | (uint256(1e15) << 8));
        }
        _checkAll();
        _sellBoth(s1, s2);
        handler.claimPremium(0, s1 - 1);
        _swapTo(400);
        _swapTo(350);
        _swapTo(400);
        _exercise(s1, 0, 0);
        _exercise(s2, 1, 0);
        _payLps(s1);
        _payLps(s2);

        // Round B: [500, 990] and [600, 1090]; the first is exercised with a swap to +1100 inside the callback,
        // which latches the second; its holder claims.
        (uint256 s3, uint256 s4) = _openPair(500, 600, 1 days);
        _fund(s3, 0, 1200e18);
        _fund(s4, 1, 1200e18);
        _sellBoth(s3, s4);
        _swapTo(700);
        _exercise(s3, 3, uint256(1100 - _doc() - 50));
        assertEq(uint8(_status(s4)), uint8(IRangeCall.Status.KnockedOut), "nested latch");
        handler.claim(s4 - 1);
        _checkAll();
        _payLps(s3);
        _payLps(s4);

        // Round C: full purchase from the balance, and selling into the pool inside the callback.
        int256 d = _doc();
        (uint256 s5, uint256 s6) = _openPair(d + 100, d + 200, 1 days);
        _fund(s5, 0, 1200e18);
        _fund(s6, 1, 1200e18);
        _sellBoth(s5, s6);
        _swapTo(d + 300);
        _exercise(s5, 2, 0);
        _exercise(s6, 4, 0);
        _payLps(s5);
        _payLps(s6);

        // Round D: one series is never bid (void, closed), the other is sold and lapses (closed).
        d = _doc();
        (uint256 s7, uint256 s8) = _openPair(d + 110 - (d % 10 + 10) % 10, d + 210 - (d % 10 + 10) % 10, 0);
        _fund(s7, 0, 1200e18);
        _fund(s8, 1, 1200e18);
        _warpTo(hook.harnessSeries(s8).auctionStart + 30 minutes);
        handler.bid(_slotOf(s8));
        _warpTo(hook.harnessSeries(s7).auctionEnd);
        handler.close(_slotOf(s7));
        assertEq(uint8(_status(s7)), uint8(IRangeCall.Status.Unsold), "void series closed");
        _warpTo(hook.harnessSeries(s8).expiry);
        handler.close(_slotOf(s8));
        assertEq(uint8(_status(s8)), uint8(IRangeCall.Status.Expired), "lapsed series closed");
        _checkAll();
        _payLps(s7);
        _payLps(s8);

        for (uint256 a; a < handler.ACTIONS(); ++a) {
            assertGt(handler.counts(a), 0, string(abi.encodePacked("action ", vm.toString(a), " succeeded")));
        }
        _checkAll();
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallStatefulBase0Test is RangeCallStatefulTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallStatefulBase1Test is RangeCallStatefulTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
