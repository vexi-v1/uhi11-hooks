// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

import {HolderDecision, IQuote, IRangeCall, ISpot} from "../rangecall-wallet/HolderDecision.sol";

/// @notice Research fixture extending the series-1 wallet for its existing 100 BASE target and ordinary pool.
contract TopupWallet is HolderDecision {
    constructor(address base_, IQuote quote_, IRangeCall hook_, ISpot router_)
        HolderDecision(base_, quote_, hook_, router_)
    {}

    /// @param atStrike Exact part of the 100 BASE to take from the range.
    /// @param maxSpot Maximum QUOTE the wallet may spend on the remainder in the ordinary pool.
    function fill(uint128 atStrike, uint256 minClaim, uint256 maxStrike, uint256 maxSpot) external onlyOwner {
        require(atStrike > 0 && atStrike <= AMOUNT, "strike quantity");
        (uint256 bought,,) = hook.exerciseWithMinBase(1, atStrike, atStrike, minClaim, maxStrike, "");
        require(bought == atStrike, "exercise quantity");

        uint128 remainder = AMOUNT - atStrike;
        if (remainder == 0) return;
        int256 delta = router.swap(
            ISpot.Key(base, address(quote), 500, 10, address(0)),
            ISpot.Swap(false, int256(uint256(remainder)), MAX_SQRT_PRICE_MINUS_ONE),
            ISpot.Settings(false, false),
            ""
        );
        int128 received = int128(delta >> 128);
        int128 paid = int128(delta);
        require(received == int128(remainder) && paid < 0 && uint256(-int256(paid)) <= maxSpot, "spot limit");
    }
}
