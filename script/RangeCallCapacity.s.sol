// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Script} from "forge-std/Script.sol";
import {console2} from "forge-std/console2.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {IRangeCall} from "../src/rangecall/IRangeCall.sol";
import {RangeCallReceipts} from "../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallHook} from "../src/rangecall/RangeCallHook.sol";
import {RangeCallMath} from "../src/rangecall/RangeCallMath.sol";

/// @notice Read the physical delivery capacity of an open, auctioning or live RangeCall series.
contract RangeCallCapacity is Script {
    struct Curve {
        uint128 liquidity;
        uint160 lower;
        uint160 upper;
        bool baseIs0;
    }

    struct Capacity {
        IRangeCall.Phase phase;
        bool baseIs0;
        uint256 maxLot;
        uint256 currentBase;
        uint256 stressedBase;
        uint256 auctionPrice;
        uint160 lastDeliverableSqrtPriceX96;
    }

    error ObservationBlockMismatch();
    error Unavailable(IRangeCall.Phase phase);

    /// @param minBase Positive target in raw base units, as accepted by exerciseWithMinBase.
    /// @param stressTick Pool tick: token1/token0 raw price is approximately 1.0001^stressTick.
    function run(uint256 observationBlock, RangeCallHook hook, uint256 id, uint128 minBase, int24 stressTick)
        external
        view
    {
        if (vm.getBlockNumber() != observationBlock) revert ObservationBlockMismatch();
        Capacity memory c = inspect(hook, id, minBase, stressTick);
        console2.log("Chain id", block.chainid);
        console2.log("Observation block", observationBlock);
        console2.log("Hook", address(hook));
        console2.log("Series id", id);
        console2.log("Base is currency0", c.baseIs0);
        if (c.phase == IRangeCall.Phase.Open) console2.log("Phase: Open. Deposits can change the lot before auction.");
        if (c.phase == IRangeCall.Phase.Auction) {
            console2.log("Phase: Auction. Current ask in raw quote", c.auctionPrice);
        }
        if (c.phase == IRangeCall.Phase.Live) console2.log("Phase: Live. The holder can exercise before expiry.");
        console2.log("Maximum base in the funded lot", c.maxLot);
        console2.log("Requested minimum base", minBase);
        console2.log("Current base from hook.quote", c.currentBase);
        console2.log("Current base meets minimum", c.currentBase >= minBase);
        console2.log("Current base shortfall", _shortfall(minBase, c.currentBase));
        console2.log("Stress pool tick (token1/token0)");
        console2.logInt(stressTick);
        console2.log("Base remaining at stress tick", c.stressedBase);
        console2.log("Stressed base meets minimum", c.stressedBase >= minBase);
        console2.log("Stressed base shortfall", _shortfall(minBase, c.stressedBase));
        if (c.lastDeliverableSqrtPriceX96 == 0) {
            console2.log("The funded lot cannot cover this minimum at any price.");
        } else {
            console2.log(
                c.baseIs0 ? "Highest sqrtPriceX96 meeting minimum" : "Lowest sqrtPriceX96 meeting minimum",
                uint256(c.lastDeliverableSqrtPriceX96)
            );
        }
        console2.log(
            "Assumes fixed liquidity and a live right at exercise. Base counts the range plus the floor; before the sale every token is in the range and the figures are the split the sale would make. After it an earlier cap touch ends delivery of the range, while the floor stays deliverable until expiry."
        );
    }

    function inspect(RangeCallHook hook, uint256 id, uint128 minBase, int24 stressTick)
        public
        view
        returns (Capacity memory c)
    {
        if (minBase == 0) revert IRangeCall.ZeroAmount();
        c.phase = hook.phase(id);
        if (c.phase != IRangeCall.Phase.Open && c.phase != IRangeCall.Phase.Auction && c.phase != IRangeCall.Phase.Live)
        {
            revert Unavailable(c.phase);
        }
        IRangeCall.Receipt memory r = RangeCallReceipts.read(hook, id);
        c.baseIs0 = hook.baseIsCurrency0();
        Curve memory curve = Curve(
            r.liquidity, TickMath.getSqrtPriceAtTick(r.tickLower), TickMath.getSqrtPriceAtTick(r.tickUpper), c.baseIs0
        );
        (c.auctionPrice,, c.currentBase,,) = hook.quote(id);
        // The floor is out of the range, where swaps never reach it, only from the sale on. On a live series
        // it is the escrow and the range holds the shares less the liquidity the sale moved out. Before the
        // sale everything is still in the range, and the figures are the split a sale would make: the same
        // liquidity moves out and its base becomes the floor. `quote` counts the floor in both cases.
        uint128 floorLiquidity = r.floorLiquidity;
        uint256 floor = r.escrow;
        if (c.phase != IRangeCall.Phase.Live) {
            uint256 floorBps = hook.floorBps();
            floorLiquidity = uint128(uint256(r.liquidity) * floorBps / (10_000 + floorBps));
            floor = RangeCallMath.baseOf(floorLiquidity, curve.lower, curve.upper, curve.baseIs0);
        }
        curve.liquidity = r.liquidity - floorLiquidity;
        c.maxLot = RangeCallMath.baseOf(curve.liquidity, curve.lower, curve.upper, curve.baseIs0) + floor;
        uint160 spot = TickMath.getSqrtPriceAtTick(stressTick);
        uint160 clamped = spot < curve.lower ? curve.lower : spot > curve.upper ? curve.upper : spot;
        c.stressedBase = _remaining(curve, clamped) + floor;
        if (minBase <= floor) c.lastDeliverableSqrtPriceX96 = c.baseIs0 ? curve.upper : curve.lower;
        else if (minBase <= c.maxLot) c.lastDeliverableSqrtPriceX96 = _boundary(curve, uint128(minBase - floor));
    }

    function _remaining(Curve memory c, uint160 spot) private pure returns (uint256) {
        return c.baseIs0
            ? RangeCallMath.baseOf(c.liquidity, spot, c.upper, true)
            : RangeCallMath.baseOf(c.liquidity, c.lower, spot, false);
    }

    /// @dev Search by integer sqrt-price distance travelled towards the cap. Initially the full-lot
    ///      endpoint passes and the cap endpoint fails. Removal rounding can leave a plateau at the strike.
    function _boundary(Curve memory c, uint128 minBase) private pure returns (uint160) {
        uint160 pass;
        uint160 fail = c.upper - c.lower;
        while (fail - pass > 1) {
            uint160 mid = pass + (fail - pass) / 2;
            uint160 spot = c.baseIs0 ? c.lower + mid : c.upper - mid;
            if (_remaining(c, spot) >= minBase) pass = mid;
            else fail = mid;
        }
        return c.baseIs0 ? c.lower + pass : c.upper - pass;
    }

    function _shortfall(uint128 target, uint256 remaining) private pure returns (uint256) {
        return remaining < target ? target - remaining : 0;
    }
}
