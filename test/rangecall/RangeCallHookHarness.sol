// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {RangeCallMath} from "../../src/rangecall/RangeCallMath.sol";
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
        uint256 minLotQuote_,
        uint16 floorBps_
    )
        RangeCallHook(
            poolManager_,
            currency0_,
            currency1_,
            fee_,
            tickSpacing_,
            sqrtPriceX96_,
            baseIsCurrency0_,
            curator_,
            minLotQuote_,
            floorBps_
        )
    {}

    /// @notice The receipt of a series: a verbatim copy of the view the hook had before it moved to
    ///         `RangeCallExerciseLens.receipt`, kept as the reference the lens is tested against.
    /// @param id Series id.
    /// @return r The receipt.
    function receipt(uint256 id) external view returns (Receipt memory r) {
        Series storage s = series[id];
        r.status = s.status;
        r.curator = s.curator;
        r.tickLower = s.tickLower;
        r.tickUpper = s.tickUpper;
        r.expiry = s.expiry;
        r.liquidity = s.liquidity;
        r.base0 = s.base0;
        r.notionalQuote = s.notionalQuote;
        r.premium = s.premium;
        r.claimFunded = s.claimFunded;
        r.claimPaid = s.claimPaid;
        r.baseBought = s.baseBought;
        r.strikePaid = s.strikePaid;
        r.lpBase = s.lpBase;
        r.lpQuote = s.lpQuote;
        r.feeBase = s.feeBase;
        r.feeQuote = s.feeQuote;
        r.closeSqrtPriceX96 = s.closeSqrtPriceX96;
        r.closedAt = s.closedAt;
        r.lpVsPlain = _lpVsPlain(s);
    }

    /// @notice The LPs' result against the same range without the right, in quote (the hook's former view).
    /// @param id Series id.
    /// @return The signed difference.
    function lpVsPlain(uint256 id) external view returns (int256) {
        return _lpVsPlain(series[id]);
    }

    function _lpVsPlain(Series storage s) internal view returns (int256) {
        uint256 value =
            s.baseBought == 0 ? 0 : RangeCallMath.valueQuote(s.closeSqrtPriceX96, s.baseBought, baseIsCurrency0);
        return int256(s.premium) - int256(s.claimFunded) - (int256(value) - int256(s.strikePaid));
    }

    /// @notice Moves series `id` from `PreSale` to `Live` without a sale: no premium and no right, but the
    ///         floor leaves the range exactly as a sale would move it.
    /// @param id Series id.
    function harnessGoLive(uint256 id) external {
        _harnessSale(id, 0);
    }

    /// @notice As `harnessGoLive`, with `premium` quote pulled from the caller in the sale's unlock.
    /// @param id Series id.
    /// @param premium Quote the caller pays, in raw units.
    function harnessSale(uint256 id, uint256 premium) external {
        _harnessSale(id, premium);
    }

    function _harnessSale(uint256 id, uint256 premium) private {
        require(series[id].status == Status.PreSale, "not presale");
        (uint256 base0, uint256 notional, uint128 floorLiquidity,) = _lot(series[id]);
        _goLive(id, base0, notional);
        series[id].floorLiquidity = floorLiquidity;
        _unlock(ACTION_BID, id, msg.sender, premium, floorLiquidity);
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
