// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallMockBuyer} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";

/// @title RangeCallSoldFixture
/// @notice The default series sold to `holder`: background option A, two LPs (3/4 and 1/4 of the
///         liquidity), the bid at half time, then one day later. Shared by the stage 3 suites.
///         On a hook with a floor the LPs deposit `tot`, the sale moves `flLiq` of it out of the range as
///         the floor, and `liq = tot - flLiq` is what stays in the pool; without a floor `tot == liq`.
abstract contract RangeCallSoldFixture is RangeCallFixture {
    uint256 internal id;
    int24 internal lo;
    int24 internal hi;
    /// @dev All LP shares: the denominator of every pro-rata payout.
    uint128 internal tot;
    /// @dev Liquidity the sale moved out of the range as the floor; 0 without a floor.
    uint128 internal flLiq;
    /// @dev Liquidity of the position in the pool after the sale.
    uint128 internal liq;
    uint128 internal liqA;
    uint128 internal liqB;
    uint40 internal start;
    uint40 internal end;
    uint40 internal expiry;
    uint256 internal premium;

    address internal bidder = makeAddr("bidder");
    address internal holder = makeAddr("holder");
    address internal stranger = makeAddr("stranger");

    /// Background option A, the default series with two LPs (3/4 and 1/4 of the liquidity), sold at half
    /// time with the right sent to `holder`, then one day later. The holder has quote and has approved it.
    function setUp() public virtual override {
        super.setUp();
        (lo, hi) = _range(STRIKE, CAP);
        // The deposit is sized so that 1,000 base stay in the range after the sale, with or without a floor.
        uint256 f = floorBps();
        tot = uint128(uint256(_liquidityFor(lo, hi, 1000e18)) * (10_000 + f) / 10_000);
        flLiq = uint128(uint256(tot) * f / (10_000 + f));
        liq = tot - flLiq;
        liqA = tot * 3 / 4;
        liqB = tot - liqA;
        _background();
        (start, end, expiry) = _schedule();
        id = _open(STRIKE, CAP);
        _deposit(lpA, id, liqA);
        _deposit(lpB, id, liqB);
        vm.warp(start + 30 minutes);
        premium = _bid(bidder, id, holder);
        vm.warp(start + 1 days);
        _fundQuote(holder, 1e30);
    }

    // ------------------------------------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------------------------------------

    /// @dev Background liquidity: option A by default.
    function _background() internal virtual {
        _addBackground(key, 20 * liq);
    }

    /// @dev Moves the pool to document tick `docTick` and checks that the series is live with the tick inside
    ///      its range.
    function _toInside(int24 docTick) internal {
        _swapToDocTick(docTick);
        int24 t = _tick();
        assertTrue(_entered(t, lo, hi) && !_filled(t, lo, hi), "tick inside the range");
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live), "still live");
    }

    function _exerciseAs(address who, uint128 baseToBuy) internal returns (uint256, uint256, uint256) {
        vm.prank(who);
        return hook.exercise(id, baseToBuy, 0, type(uint256).max, "");
    }

    function _buyer() internal returns (RangeCallMockBuyer buyer) {
        buyer = new RangeCallMockBuyer(IRangeCall(address(hook)), manager, b0);
        vm.prank(holder);
        hook.transfer(address(buyer), id, 1);
        assertEq(hook.balanceOf(address(buyer), id), 1, "buyer holds the right");
    }

}
