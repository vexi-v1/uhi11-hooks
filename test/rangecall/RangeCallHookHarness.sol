// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {Currency} from "v4-core/src/types/Currency.sol";

/// @title RangeCallHookHarness
/// @notice Test-only hook with white-box access to internal state.
/// @dev Stage 1 has no auction yet, so `harnessGoLive` moves a series to `Live` the way a sale will (it fixes
///      `base0` and `notionalQuote` and arms the latch on the cap tick) without collecting a premium.
contract RangeCallHookHarness is RangeCallHook {
    /// @notice Same arguments as `RangeCallHook`.
    constructor(
        IPoolManager poolManager_,
        Currency currency0_,
        Currency currency1_,
        uint24 fee_,
        int24 tickSpacing_,
        uint160 sqrtPriceX96_,
        bool baseIsCurrency0_,
        address curator_,
        uint256 minLotQuote_
    )
        RangeCallHook(
            poolManager_, currency0_, currency1_, fee_, tickSpacing_, sqrtPriceX96_, baseIsCurrency0_, curator_, minLotQuote_
        )
    {}

    /// @notice Moves series `id` from `PreSale` to `Live` without a sale.
    /// @param id Series id.
    function harnessGoLive(uint256 id) external {
        require(series[id].status == Status.PreSale, "not presale");
        (uint256 base0, uint256 notional) = _lot(series[id]);
        _goLive(id, base0, notional);
    }

    /// @notice Whether fee growth inside the range of series `id` differs from its position's stored value.
    /// @param id Series id.
    /// @return The fee-growth witness of the stale rule.
    function harnessTraded(uint256 id) external view returns (bool) {
        return _traded(id, series[id]);
    }

    /// @notice Overwrites the watch mode of the entry that holds series `id`.
    /// @param id Series id.
    /// @param mode New mode (0 Empty, 1 PreSale, 2 Entered, 3 Live).
    function harnessSetMode(uint256 id, uint8 mode) external {
        (uint256 w, uint256 shift, uint256 e) = _entryOf(id);
        require(uint32(e) == id, "no entry");
        _setEntry(w, shift, (e & ~(uint256(0xff) << 96)) | (uint256(mode) << 96));
    }

    /// @notice Zeroes the watch entry that holds series `id`, as a lost entry would look (test of the strict
    ///         entry lookup only).
    /// @param id Series id.
    function harnessClearEntry(uint256 id) external {
        (uint256 w, uint256 shift,) = _entryOf(id);
        _setEntry(w, shift, 0);
    }

    /// @notice The raw watch word.
    /// @return The watch slot as stored.
    function harnessWatchWord() external view returns (uint256) {
        return watch;
    }

    /// @notice The full storage record of series `id`.
    /// @param id Series id.
    /// @return The series.
    function harnessSeries(uint256 id) external view returns (Series memory) {
        return series[id];
    }

    /// @notice The watch slot, decoded into the `Watch` struct of the specification.
    /// @return v The watch slot.
    function harnessWatch() external view returns (Watch memory v) {
        uint256 w = watch;
        v.id0 = uint32(w);
        v.tick0 = int24(uint24(w >> 32));
        v.expiry0 = uint40(w >> 56);
        v.mode0 = uint8(w >> 96);
        v.id1 = uint32(w >> 104);
        v.tick1 = int24(uint24(w >> 136));
        v.expiry1 = uint40(w >> 160);
        v.mode1 = uint8(w >> 200);
    }
}
