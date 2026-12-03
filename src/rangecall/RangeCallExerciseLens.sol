// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {IRangeCall} from "./IRangeCall.sol";
import {RangeCallHook} from "./RangeCallHook.sol";
import {RangeCallMath} from "./RangeCallMath.sol";

/// @notice Prepares a direct call from a RangeCall right holder to the hook.
/// @dev All amounts are raw token units. The lens never receives the right, funds or an allowance.
contract RangeCallExerciseLens {
    uint256 private constant BPS = 10_000;

    struct ExerciseQuote {
        uint256 baseBought;
        uint256 claimAmount;
        uint256 strikePaid;
        uint256 quoteDue;
        uint256 quoteReceived;
        uint256 minClaim;
        uint256 maxStrike;
    }

    error InvalidTolerance();

    /// @param hook The hook the holder intends to exercise against.
    /// @param id Live series id.
    /// @param baseToBuy Maximum raw base units to buy. Zero selects cash-only exercise.
    /// @param toleranceBps Maximum relative decrease in claim and increase in gross strike, 0 to 10,000.
    /// @param callbackData Passed verbatim to the holder's exercise callback; use empty bytes for a wallet.
    /// @return q Amounts at the current pool state and the limits encoded in the call.
    /// @return callData Send these bytes directly to the same hook from the account holding the right.
    function prepareExercise(
        RangeCallHook hook,
        uint256 id,
        uint128 baseToBuy,
        uint16 toleranceBps,
        bytes calldata callbackData
    ) external view returns (ExerciseQuote memory q, bytes memory callData) {
        q = _quoteExercise(hook, id, baseToBuy, toleranceBps);
        callData = abi.encodeCall(IRangeCall.exercise, (id, baseToBuy, q.minClaim, q.maxStrike, callbackData));
    }

    /// @notice Prepares a holder call that also enforces a minimum base delivery, in raw base units.
    /// @dev Requires a hook version with exerciseWithMinBase. Use prepareExercise for earlier hooks.
    function prepareExerciseWithMinBase(
        RangeCallHook hook,
        uint256 id,
        uint128 baseToBuy,
        uint128 minBaseBought,
        uint16 toleranceBps,
        bytes calldata callbackData
    ) external view returns (ExerciseQuote memory q, bytes memory callData) {
        q = _quoteExercise(hook, id, baseToBuy, toleranceBps);
        if (q.baseBought < minBaseBought) revert IRangeCall.BaseBelowMin();
        callData = abi.encodeCall(
            IRangeCall.exerciseWithMinBase, (id, baseToBuy, minBaseBought, q.minClaim, q.maxStrike, callbackData)
        );
    }

    function _quoteExercise(RangeCallHook hook, uint256 id, uint128 baseToBuy, uint16 toleranceBps)
        private
        view
        returns (ExerciseQuote memory q)
    {
        if (toleranceBps > BPS) revert InvalidTolerance();
        IRangeCall.Phase current = hook.phase(id);
        if (current != IRangeCall.Phase.Live) revert IRangeCall.WrongPhase(current);

        (, uint256 claimNow, uint256 baseNow, uint256 strikeForAll,) = hook.quote(id);
        q.claimAmount = claimNow;
        q.baseBought = baseToBuy < baseNow ? baseToBuy : baseNow;
        if (q.baseBought == 0 && claimNow == 0) revert IRangeCall.NothingToExercise();
        if (q.baseBought == baseNow) {
            q.strikePaid = strikeForAll;
        } else if (q.baseBought > 0) {
            q.strikePaid = _partialStrike(hook, id, q.baseBought);
        }

        if (q.strikePaid > claimNow) {
            q.quoteDue = q.strikePaid - claimNow;
        } else {
            q.quoteReceived = claimNow - q.strikePaid;
        }
        // Round both protections towards the holder, including for one-wei claims and purchases.
        q.minClaim = FullMath.mulDivRoundingUp(claimNow, BPS - toleranceBps, BPS);
        q.maxStrike = FullMath.mulDiv(q.strikePaid, BPS + toleranceBps, BPS);
    }

    function _partialStrike(RangeCallHook hook, uint256 id, uint256 baseBought) private view returns (uint256) {
        IRangeCall.Receipt memory receipt = hook.receipt(id);
        return RangeCallMath.strikeQuote(
            baseBought,
            TickMath.getSqrtPriceAtTick(receipt.tickLower),
            TickMath.getSqrtPriceAtTick(receipt.tickUpper),
            hook.baseIsCurrency0()
        );
    }
}
