// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallStatefulTest} from "./RangeCallInvariants.t.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";

/// @notice The stateful run V1 and the walk V2 of `RangeCallStatefulTest` on hooks with a floor (2500 and
///         10000 bps, both token orders), plus V3: a deterministic walk through every way a floor settles.
///         After every call the run checks, besides V1's I3, I6, I16, I24 and I25 (restated: one extra closure
///         update, by the floor's settlement):
///         F1 the hook's base claims equal the escrows plus the unpaid base (plus donations);
///         F2 `x + feeBase + escrowAtSale == baseBought + lpBase + escrow` once a series is closed;
///         F3 `baseBought <= x + escrowAtSale` (`<= escrowAtSale` after a knock-out), at `strikeQuote`;
///         F4 before expiry the holder's `exerciseWithMinBase(id, max, escrowAtSale, ...)` succeeds, on a live
///            series and on a knocked-out one with its floor pending (exactly the floor at
///            `strikeQuote(escrowAtSale)` plus the funded claim); never after expiry or without a floor;
///         F5 `redeem` reverts `FloorPending` while the floor is pending before expiry;
///         F7 no escrow once every LP left;
///         F8 no escrow and no floor liquidity before the sale or on an unsold series; the sale moves exactly
///            `floor(liquidity * floorBps / (10,000 + floorBps))` out of the range, and the pool position
///            holds the LP shares less that liquidity until the series closes.
abstract contract RangeCallInvariantsFloorTest is RangeCallStatefulTest {
    /// Non-vacuity of the fuzzed run, per run: the floor paths that succeeded (shown with -vv).
    function afterInvariant() external view {
        console2.log(
            "floor exercises / claims / redeems:",
            handler.floorExercises(),
            handler.floorClaims(),
            handler.floorRedeems()
        );
        console2.log("series / bids / claims:", handler.lastId(), handler.counts(4), handler.counts(13));
    }

    function _floorOf(uint256 sid) internal view returns (RangeCallHook.Series memory) {
        return hook.harnessSeries(sid);
    }

    /// V3: two series knocked out together, one exercised for its whole floor, the other claimed (forfeiting
    /// it); two more knocked out, one exercised for a third of its floor, the other redeemed after expiry
    /// (releasing it) and then claimed (the cash never lapses, I13); two live series exercised with their
    /// floor, in full and in part. Every check after every call; every floor path succeeds at least once.
    function test_V3_floorWalk_everySettlementPath() public {
        // Round A: [200, 690] and [300, 800], both knocked out at +1200.
        (uint256 s1, uint256 s2) = _openPair(200, 300, 1 days);
        _fund(s1, 0, 1200e18);
        _fund(s1, 1, 1500e18);
        _fund(s2, 0, 1300e18);
        _fund(s2, 1, 1200e18);
        handler.withdraw(1, _slotOf(s1), 1e20);
        _checkAll();
        _sellBoth(s1, s2);
        assertGt(handler.escrowAtSale(s1), 0, "a floor was sold");
        _swapTo(1200);
        assertEq(uint8(_status(s1)), uint8(IRangeCall.Status.KnockedOut), "s1 knocked out");
        assertEq(uint8(_status(s2)), uint8(IRangeCall.Status.KnockedOut), "s2 knocked out");
        assertEq(_floorOf(s1).escrow, handler.escrowAtSale(s1), "the floor survives the knock-out");

        uint256 e1 = handler.escrowAtSale(s1);
        handler.exerciseAfterKnockOut(0, s1 - 1);
        _checkAll();
        assertEq(handler.floorExercises(), 1, "latched exercise");
        assertEq(_floorOf(s1).baseBought, e1, "the whole floor");
        assertEq(uint8(_status(s1)), uint8(IRangeCall.Status.KnockedOut), "status stays KnockedOut");
        assertEq(hook.balanceOf(address(handler.buyer()), s1), 0, "right burned");

        handler.claim(s2 - 1);
        _checkAll();
        assertEq(handler.floorClaims(), 1, "claim forfeits the floor");
        assertEq(_floorOf(s2).escrow, 0);
        _payLps(s1);
        _payLps(s2);

        // Round B: two more, knocked out together; a third of one floor, the other redeemed after expiry.
        int256 d = _doc();
        (uint256 s3, uint256 s4) = _openPair(d + 110 - (d % 10 + 10) % 10, d + 210 - (d % 10 + 10) % 10, 0);
        _fund(s3, 0, 1200e18);
        _fund(s4, 1, 1400e18);
        _sellBoth(s3, s4);
        _swapTo(_doc() + 1000 > 2500 ? int256(2500) : _doc() + 1000);
        assertEq(uint8(_status(s3)), uint8(IRangeCall.Status.KnockedOut), "s3 knocked out");
        assertEq(uint8(_status(s4)), uint8(IRangeCall.Status.KnockedOut), "s4 knocked out");
        handler.exerciseAfterKnockOut(1, s3 - 1);
        _checkAll();
        assertEq(handler.floorExercises(), 2, "partial latched exercise");
        assertEq(_floorOf(s3).baseBought, handler.escrowAtSale(s3) / 3, "a third of the floor");

        handler.redeemAfterExpiry(1, s4 - 1);
        _checkAll();
        assertEq(handler.floorRedeems(), 1, "redeem after expiry releases the floor");
        assertGe(block.timestamp, _floorOf(s4).expiry, "after expiry");
        handler.claim(s4 - 1);
        _checkAll();
        assertTrue(_floorOf(s4).claimPaid, "the cash is still paid after expiry");
        _payLps(s3);
        _payLps(s4);

        // Round C: two live series exercised with their floor, in full and in part.
        d = _doc();
        (uint256 s5, uint256 s6) = _openPair(d + 110 - (d % 10 + 10) % 10, d + 210 - (d % 10 + 10) % 10, 1 days);
        _fund(s5, 0, 1200e18);
        _fund(s6, 1, 1200e18);
        _sellBoth(s5, s6);
        _swapTo(_doc() + 150);
        _exercise(s5, 2, 0);
        assertGe(_floorOf(s5).baseBought, handler.escrowAtSale(s5), "a full live exercise includes the floor");
        _exercise(s6, 1, 0);
        _payLps(s5);
        _payLps(s6);
        _checkAll();
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallInvariantsFloor2500Base0Test is RangeCallInvariantsFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function floorBps() internal pure override returns (uint16) {
        return 2500;
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallInvariantsFloor2500Base1Test is RangeCallInvariantsFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }

    function floorBps() internal pure override returns (uint16) {
        return 2500;
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallInvariantsFloor10000Base0Test is RangeCallInvariantsFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function floorBps() internal pure override returns (uint16) {
        return 10_000;
    }
}

/// forge-config: default.invariant.runs = 64
/// forge-config: default.invariant.depth = 150
/// forge-config: rangecall.invariant.runs = 64
/// forge-config: rangecall.invariant.depth = 150
contract RangeCallInvariantsFloor10000Base1Test is RangeCallInvariantsFloorTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }

    function floorBps() internal pure override returns (uint16) {
        return 10_000;
    }
}
