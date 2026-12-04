// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {IRangeCall} from "./IRangeCall.sol";
import {RangeCallHook} from "./RangeCallHook.sol";
import {RangeCallMath} from "./RangeCallMath.sol";

/// @notice Prepares a direct call from a RangeCall right holder to the hook, and reads a series' receipt.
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
    /// @param id Series id: `Live`, or `KnockedOut` with its floor still pending (escrow left, claim unpaid,
    ///        before expiry). On a pending knocked-out series the quote is the cash claim funded at the knock-out
    ///        plus up to the escrowed floor at the strike.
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
        uint256 claimNow;
        uint256 baseNow;
        uint256 strikeForAll;
        if (current == IRangeCall.Phase.Live) {
            (, claimNow, baseNow, strikeForAll,) = hook.quote(id);
        } else if (current == IRangeCall.Phase.KnockedOut) {
            // A knocked-out series whose floor is pending: the holder can still buy the floor at the strike,
            // and the exercise pays the cash claim funded at the knock-out (the hook's latched path).
            IRangeCall.Receipt memory r = RangeCallReceipts.read(IRangeCall(address(hook)), id);
            if (r.escrow == 0 || r.claimPaid || block.timestamp >= r.expiry) revert IRangeCall.WrongPhase(current);
            claimNow = r.claimFunded;
            baseNow = r.escrow;
            strikeForAll = _strike(hook, r, baseNow);
        } else {
            revert IRangeCall.WrongPhase(current);
        }

        q.claimAmount = claimNow;
        q.baseBought = baseToBuy < baseNow ? baseToBuy : baseNow;
        if (q.baseBought == 0 && claimNow == 0) revert IRangeCall.NothingToExercise();
        if (q.baseBought == baseNow) {
            q.strikePaid = strikeForAll;
        } else if (q.baseBought > 0) {
            q.strikePaid = _strike(hook, RangeCallReceipts.read(IRangeCall(address(hook)), id), q.baseBought);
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

    function _strike(RangeCallHook hook, IRangeCall.Receipt memory r, uint256 baseBought)
        private
        view
        returns (uint256)
    {
        return RangeCallMath.strikeQuote(
            baseBought,
            TickMath.getSqrtPriceAtTick(r.tickLower),
            TickMath.getSqrtPriceAtTick(r.tickUpper),
            hook.baseIsCurrency0()
        );
    }

    /// @notice The receipt of a series, decoded from the hook's raw series slots (`seriesSlots`), with the
    ///         LPs' result against the same range without the right (§6.7) computed here.
    /// @param hook The hook.
    /// @param id Series id.
    /// @return The receipt.
    function receipt(IRangeCall hook, uint256 id) public view returns (IRangeCall.Receipt memory) {
        return RangeCallReceipts.read(hook, id);
    }
}

/// @notice Reads a RangeCall series' receipt off the hook's raw slots; used by the lens and by scripts.
library RangeCallReceipts {
    /// @notice The receipt of a series, decoded from the hook's raw series slots (`seriesSlots`), with the
    ///         LPs' result against the same range without the right (§6.7) computed here.
    /// @dev The slot layout is the hook's `Series` struct: s0 curator | tickLower | tickUpper | auctionStart,
    ///      s1 auctionEnd | expiry | reserveBps | status | claimPaid | maxBase, s2 liquidity | base0,
    ///      s3-s7 notionalQuote, premium, claimFunded, baseBought, strikePaid, s8 lpBase | unpaidBase,
    ///      s9 lpQuote, s10 feeBase | feeQuote, s11 unpaidQuote, s12 closeSqrtPriceX96 | closedAt, s13 escrow | floorLiquidity.
    ///      `liquidity` is the total of the LP shares; after the sale the position in the pool holds
    ///      `liquidity - floorLiquidity`.
    /// @param hook The hook.
    /// @param id Series id.
    /// @return r The receipt.
    function read(IRangeCall hook, uint256 id) internal view returns (IRangeCall.Receipt memory r) {
        bytes32[14] memory w = hook.seriesSlots(id);
        uint256 v = uint256(w[0]);
        r.curator = address(uint160(v));
        r.tickLower = int24(uint24(v >> 160));
        r.tickUpper = int24(uint24(v >> 184));
        v = uint256(w[1]);
        r.expiry = uint40(v >> 40);
        r.status = IRangeCall.Status(uint8(v >> 96));
        r.claimPaid = uint8(v >> 104) != 0;
        v = uint256(w[2]);
        r.liquidity = uint128(v);
        r.base0 = v >> 128;
        r.notionalQuote = uint256(w[3]);
        r.premium = uint256(w[4]);
        r.claimFunded = uint256(w[5]);
        r.baseBought = uint256(w[6]);
        r.strikePaid = uint256(w[7]);
        r.lpBase = uint128(uint256(w[8]));
        r.lpQuote = uint256(w[9]);
        v = uint256(w[10]);
        r.feeBase = uint128(v);
        r.feeQuote = v >> 128;
        v = uint256(w[12]);
        r.closeSqrtPriceX96 = uint160(v);
        r.closedAt = uint40(v >> 160);
        v = uint256(w[13]);
        r.escrow = uint128(v);
        r.floorLiquidity = uint128(v >> 128);
        uint256 value = r.baseBought == 0
            ? 0
            : RangeCallMath.valueQuote(r.closeSqrtPriceX96, r.baseBought, RangeCallHook(address(hook)).baseIsCurrency0());
        r.lpVsPlain = int256(r.premium) - int256(r.claimFunded) - (int256(value) - int256(r.strikePaid));
    }
}
