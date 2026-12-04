// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {SafeCast} from "v4-core/src/libraries/SafeCast.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {PoolId} from "v4-core/src/types/PoolId.sol";
import {FloorRangeHook} from "./FloorRangeHook.sol";
import {IFloorRangeHook} from "./interfaces/IFloorRangeHook.sol";
import {FloorMath} from "./libraries/FloorMath.sol";

/// @notice Quotes the proceeds of a live LP exercise, including fees that are still in the v4 pool.
contract FloorRangeLens {
    using StateLibrary for IPoolManager;

    uint256 private constant MAX_POOL_DELTA = uint128(type(int128).max);

    struct ExerciseReceipt {
        uint256 baseDelivered;
        uint256 quotePrincipal;
        uint256 quoteFromEscrow;
        uint256 baseFees;
        uint256 quoteFees;
    }

    /// @notice Quotes an exercise for `lp` at the current block. Principal is for `sharesToExercise`.
    ///         Exercise pays all accrued fees on the LP's pre-exercise balance, even for a partial exit.
    /// @dev The LP receives `baseFees` in base and `quotePrincipal + quoteFromEscrow + quoteFees` in quote.
    ///      The `minQuoteOut` guard applies only to `quotePrincipal + quoteFromEscrow`.
    function previewExercise(FloorRangeHook hook, uint256 termId, address lp, uint128 sharesToExercise)
        external
        view
        returns (ExerciseReceipt memory receipt)
    {
        IFloorRangeHook.Phase phase = hook.phaseOf(termId);
        if (phase != IFloorRangeHook.Phase.Live) revert IFloorRangeHook.WrongPhase(phase);
        if (sharesToExercise == 0) revert IFloorRangeHook.ZeroAmount();
        IFloorRangeHook.LpAccount memory account = hook.lpAccount(termId, lp);
        if (sharesToExercise > account.shares) revert IFloorRangeHook.InsufficientShares();

        (receipt.baseDelivered, receipt.quotePrincipal, receipt.quoteFromEscrow) =
            hook.previewExercise(termId, sharesToExercise);
        IFloorRangeHook.Term memory term = hook.getTerm(termId);
        (uint256 poolFees0, uint256 poolFees1) = _uncollectedFees(hook, termId, term);
        bool baseIs0 = hook.baseIsCurrency0();
        _checkRemovalDelta(receipt.baseDelivered, baseIs0 ? poolFees0 : poolFees1);
        _checkRemovalDelta(receipt.quotePrincipal, baseIs0 ? poolFees1 : poolFees0);
        uint256 fees0 = _lpFees(term, account.shares, poolFees0, term.lpFeeGrowth0X128, account.feeGrowth0LastX128);
        uint256 fees1 = _lpFees(term, account.shares, poolFees1, term.lpFeeGrowth1X128, account.feeGrowth1LastX128);
        (receipt.baseFees, receipt.quoteFees) = baseIs0 ? (fees0, fees1) : (fees1, fees0);
    }

    /// @dev v4 returns principal plus all fees on the position as one signed int128 per currency,
    ///      before FloorRange splits the fees or draws from its own escrow. Both addends are nonnegative.
    function _checkRemovalDelta(uint256 principal, uint256 poolFees) private pure {
        if (principal > MAX_POOL_DELTA || poolFees > MAX_POOL_DELTA - principal) revert SafeCast.SafeCastOverflow();
    }

    function _uncollectedFees(FloorRangeHook hook, uint256 termId, IFloorRangeHook.Term memory term)
        private
        view
        returns (uint256 fees0, uint256 fees1)
    {
        IPoolManager manager = hook.poolManager();
        PoolId poolId = hook.poolId();
        (uint128 liquidity, uint256 last0, uint256 last1) =
            manager.getPositionInfo(poolId, address(hook), term.tickLower, term.tickUpper, bytes32(termId));
        (uint256 inside0, uint256 inside1) = manager.getFeeGrowthInside(poolId, term.tickLower, term.tickUpper);
        fees0 = FloorMath.pendingFees(liquidity, inside0, last0);
        fees1 = FloorMath.pendingFees(liquidity, inside1, last1);
    }

    function _lpFees(IFloorRangeHook.Term memory term, uint128 lpShares, uint256 poolFees, uint256 growth, uint256 last)
        private
        pure
        returns (uint256)
    {
        uint256 lpPortion = poolFees - FloorMath.underwriterFees(poolFees, term.sharePips);
        unchecked {
            growth += FloorMath.feeGrowthX128(lpPortion, term.totalShares);
        }
        return FloorMath.pendingFees(lpShares, growth, last);
    }
}
