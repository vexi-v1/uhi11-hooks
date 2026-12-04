// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Script} from "forge-std/Script.sol";
import {console2} from "forge-std/console2.sol";
import {Vm} from "forge-std/Vm.sol";
import {IRangeCall} from "../src/rangecall/IRangeCall.sol";
import {RangeCallReceipts} from "../src/rangecall/RangeCallExerciseLens.sol";

/// @notice Read a funded series on a pinned Foundry fork and preview the hook's own auction prices.
/// @dev All time changes and the reverting zero-budget eligibility probe run locally.
contract RangeCallBidWindow is Script {
    struct Window {
        uint40 start;
        uint40 end;
    }

    struct Plan {
        uint256 observed;
        uint256 first;
        uint256 firstPrice;
        uint256 next;
        uint256 nextPrice;
        uint256 referencePrice;
        uint256 lastPrice;
        bool preAuction;
        bool distancePasses;
        bytes bidData;
    }

    error ObservationBlockMismatch();
    error InvalidOpeningEvent();
    error Unavailable(IRangeCall.Phase phase);
    error NoFundedAuction();
    error UnexpectedProbeResult(bytes result);

    function run(
        IRangeCall hook,
        uint256 id,
        uint256 openingBlock,
        uint256 observationBlock,
        uint256 maxPrice,
        address to
    ) external {
        if (vm.getBlockNumber() != observationBlock || openingBlock > observationBlock) {
            revert ObservationBlockMismatch();
        }
        Window memory window = _openingWindow(hook, id, openingBlock);
        Plan memory p = _plan(hook, id, window, maxPrice, to);
        console2.log("Chain id", block.chainid);
        console2.log("Observation block", observationBlock);
        console2.log("Observation Unix second", p.observed);
        console2.log("Hook / calldata target", address(hook));
        console2.log("Series id", id);
        console2.log("Auction opens (inclusive)", window.start);
        console2.log("Auction ends (exclusive)", window.end);
        console2.log("Budget in raw quote units", maxPrice);
        console2.log("Recipient", to);
        console2.log("Lot can change before auction opens", p.preAuction);
        console2.log("50-tick distance passes in frozen pool", p.distancePasses);
        console2.log("Ask at observation or at open if earlier", p.referencePrice);
        console2.log("Ask at last admissible second", p.lastPrice);
        if (p.first == 0) {
            console2.log("Budget buys no second of this frozen auction.");
            return;
        }
        console2.log("First affordable Unix second", p.first);
        console2.log("Ask at first affordable second", p.firstPrice);
        if (p.next == 0) {
            console2.log("No later admissible timestamp remains after the observed block.");
            return;
        }
        console2.log("First affordable second strictly after observed block", p.next);
        console2.log("Ask at that second", p.nextPrice);
        console2.log("Quote units saved from reference until that second", p.referencePrice - p.nextPrice);
        console2.log("Additional possible savings at final second", p.nextPrice - p.lastPrice);
        console2.log("Calldata for the exact requested maxPrice");
        console2.logBytes(p.bidData);
    }

    function _openingWindow(IRangeCall hook, uint256 id, uint256 openingBlock)
        internal
        view
        returns (Window memory w)
    {
        bytes32[] memory topics = new bytes32[](2);
        topics[0] = IRangeCall.SeriesOpened.selector;
        topics[1] = bytes32(id);
        Vm.EthGetLogs[] memory logs = vm.eth_getLogs(openingBlock, openingBlock, address(hook), topics);
        if (logs.length != 1) revert InvalidOpeningEvent();
        Vm.EthGetLogs memory entry = logs[0];
        if (
            entry.removed || entry.blockNumber != openingBlock || entry.emitter != address(hook)
                || entry.topics.length != 3 || entry.topics[0] != topics[0] || entry.topics[1] != topics[1]
        ) {
            revert InvalidOpeningEvent();
        }
        (int24 lower, int24 upper, uint40 start, uint40 end, uint40 expiry,,) =
            abi.decode(entry.data, (int24, int24, uint40, uint40, uint40, uint16, uint128));
        IRangeCall.Receipt memory receipt = RangeCallReceipts.read(hook, id);
        if (
            entry.topics[2] != bytes32(uint256(uint160(receipt.curator))) || receipt.tickLower != lower
                || receipt.tickUpper != upper || receipt.expiry != expiry || start >= end
        ) revert InvalidOpeningEvent();
        return Window(start, end);
    }

    function _plan(IRangeCall hook, uint256 id, Window memory w, uint256 maxPrice, address to)
        internal
        returns (Plan memory p)
    {
        if (to == address(0)) revert IRangeCall.ZeroAddress();
        IRangeCall.Phase phase = hook.phase(id);
        if (phase != IRangeCall.Phase.Open && phase != IRangeCall.Phase.Auction) revert Unavailable(phase);
        p.observed = vm.getBlockTimestamp();
        p.preAuction = phase == IRangeCall.Phase.Open;

        uint256 referenceTime = p.preAuction ? w.start : p.observed;
        p.referencePrice = _ask(hook, id, referenceTime);
        // A zero maximum must revert before any token or right moves. A low current price can
        // never silently pass this probe: _ask checks the auction phase, untouched flag and positive ask.
        (bool ok, bytes memory result) = address(hook).call(abi.encodeCall(IRangeCall.bid, (id, 0, to)));
        if (ok || result.length != 4) revert UnexpectedProbeResult(result);
        if (bytes4(result) == IRangeCall.PriceAboveMax.selector) p.distancePasses = true;
        else if (bytes4(result) != IRangeCall.TooCloseToStrike.selector) revert UnexpectedProbeResult(result);

        uint256 last = uint256(w.end) - 1;
        p.lastPrice = _ask(hook, id, last);
        if (p.lastPrice <= maxPrice) {
            uint256 low = w.start;
            uint256 high = last;
            while (low < high) {
                uint256 middle = (low + high) / 2;
                if (_ask(hook, id, middle) <= maxPrice) high = middle;
                else low = middle + 1;
            }
            p.first = low;
            p.firstPrice = _ask(hook, id, low);
            uint256 next = low > p.observed ? low : p.observed + 1;
            if (next <= last) {
                p.next = next;
                p.nextPrice = _ask(hook, id, next);
                p.bidData = abi.encodeCall(IRangeCall.bid, (id, maxPrice, to));
            }
        }
        vm.warp(p.observed);
    }

    function _ask(IRangeCall hook, uint256 id, uint256 timestamp) private returns (uint256 price) {
        vm.warp(timestamp);
        bool untouched;
        (price,,,, untouched) = hook.quote(id);
        // quote only returns a nonzero auction price in Phase.Auction. An open lot below the
        // minimum can become eligible after later deposits, but has no funded curve at this snapshot.
        if (price == 0 || !untouched) revert NoFundedAuction();
    }
}
