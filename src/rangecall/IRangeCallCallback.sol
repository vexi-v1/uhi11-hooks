// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

/// @title IRangeCallCallback
/// @notice Implemented by a holder contract that wants to be called during its own exercise, after the hook
///         delivered the tokens and before the hook collects the strike payment.
interface IRangeCallCallback {
    /// @notice Called on the exercising holder inside the hook's unlock of the PoolManager.
    /// @dev On return the holder must own `quoteOwed` quote tokens and have approved the hook for them, and
    ///      every PoolManager delta the holder opened itself must be settled.
    /// @param id Series id.
    /// @param baseBought Base delivered to the holder.
    /// @param quoteOwed Quote the hook collects after this call returns.
    /// @param claimAmount Cash claim of the exercise.
    /// @param data The data passed to `exercise`.
    function onExercise(uint256 id, uint256 baseBought, uint256 quoteOwed, uint256 claimAmount, bytes calldata data)
        external;
}
