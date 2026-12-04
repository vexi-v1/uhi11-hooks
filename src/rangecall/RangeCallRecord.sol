// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "./IRangeCall.sol";
import {RangeCallReceipts} from "./RangeCallExerciseLens.sol";

/// @title RangeCallRecord
/// @notice A curator's track record, kept on chain. Each RangeCall hook has one curator; this contract adds
///         up the series of that hook that someone has counted: how many sold, how each ended, the premiums
///         taken, the claims funded, the base sold at the strike, and an estimate of the LPs' result against
///         the same range without the right.
/// @dev    Nothing is reported to this contract and the hook never calls it. `count` reads the series from
///         the hook's own storage (`seriesSlots`), anyone may call it, and each series counts once, only
///         when its figures can no longer change.
///
///         What the record does not prove:
///         - It is as trustworthy as the code at the hook address it is read for. A contract that lies about
///           its slots gets a record of its lies, under its own address only.
///         - It is complete only up to `completeUpTo`. Anyone may count any final series, so a caller could
///           count only the good ones; anyone else can add the rest.
///         - Counts and premiums cost little to manufacture: a curator who is also the only LP and the only
///           bidder can run series against itself for gas and fees.
///         - `cumVsPlain` is an estimate at one spot price. It values the base bought at the pool price
///           stored when the series closed, which the closing transaction's sender can move. A knock-out
///           swap that overshoots the cap lowers it; an exercise after pushing the price down raises it.
///           The other sums do not depend on a price: `cumPremium + cumStrikePaid - cumClaimFunded` is the
///           quote the LPs took in, for `cumBaseBought` of base sold.
contract RangeCallRecord {
    /// @notice Totals over the counted series of one hook.
    struct Record {
        uint32 sold;
        uint32 unsold;
        uint32 exercised;
        uint32 knockedOut;
        uint32 lapsed;
        uint256 cumNotionalQuote;
        uint256 cumPremium;
        uint256 cumClaimFunded;
        uint256 cumBaseBought;
        uint256 cumStrikePaid;
        /// @dev Sum of the receipts' `lpVsPlain`: an estimate, at the closing spot price, of the LPs' result
        ///      against the same range without the right. With a floor it is not like for like (SPEC §6.7).
        int256 cumVsPlain;
    }

    /// @notice A series was added to its hook's record.
    event Counted(address indexed hook, uint256 indexed id, IRangeCall.Status status, int256 lpVsPlain);

    /// @notice The series can still change, or does not exist.
    error NotFinal();
    /// @notice The series is already in the record.
    error AlreadyCounted();

    mapping(IRangeCall hook => Record) internal _records;
    /// @notice Whether series `id` of `hook` is in the record.
    mapping(IRangeCall hook => mapping(uint256 id => bool)) public counted;
    /// @notice The highest series id of `hook` in the record.
    mapping(IRangeCall hook => uint256) public highestCounted;

    /// @notice The record of `hook`.
    function record(IRangeCall hook) external view returns (Record memory) {
        return _records[hook];
    }

    /// @notice Whether the record holds every series of `hook` up to an id, and that id.
    /// @dev    The hook numbers its series 1, 2, 3, … with no gaps, so the record is complete up to the highest
    ///         counted id exactly when it holds that many series. Series opened later, or not yet final, are
    ///         beyond it.
    /// @return id The highest counted id.
    /// @return complete Whether every id from 1 to `id` is counted.
    function completeUpTo(IRangeCall hook) external view returns (uint256 id, bool complete) {
        Record storage t = _records[hook];
        id = highestCounted[hook];
        complete = uint256(t.sold) + t.unsold == id;
    }

    /// @notice Whether the figures of series `id` can no longer change.
    /// @dev    `Unsold`, `Expired` and `Exercised` are closed. `KnockedOut` is final once the floor is settled
    ///         (`escrow == 0`) or the time is at or after expiry, because until then the holder may still buy
    ///         the floor.
    function isFinal(IRangeCall hook, uint256 id) public view returns (bool) {
        return _final(RangeCallReceipts.read(hook, id));
    }

    /// @notice Adds series `id` of `hook` to the record. Anyone may call it.
    function count(IRangeCall hook, uint256 id) external {
        if (counted[hook][id]) revert AlreadyCounted();
        IRangeCall.Receipt memory r = RangeCallReceipts.read(hook, id);
        if (!_final(r)) revert NotFinal();
        _add(hook, id, r);
    }

    /// @notice Adds every series in `ids` that is final and not yet counted; skips the rest.
    /// @return added How many were added.
    function countMany(IRangeCall hook, uint256[] calldata ids) external returns (uint256 added) {
        for (uint256 i; i < ids.length; ++i) {
            if (counted[hook][ids[i]]) continue;
            IRangeCall.Receipt memory r = RangeCallReceipts.read(hook, ids[i]);
            if (!_final(r)) continue;
            _add(hook, ids[i], r);
            ++added;
        }
    }

    function _final(IRangeCall.Receipt memory r) internal view returns (bool) {
        IRangeCall.Status s = r.status;
        if (s == IRangeCall.Status.KnockedOut) return r.escrow == 0 || block.timestamp >= r.expiry;
        return s == IRangeCall.Status.Exercised || s == IRangeCall.Status.Expired || s == IRangeCall.Status.Unsold;
    }

    function _add(IRangeCall hook, uint256 id, IRangeCall.Receipt memory r) internal {
        counted[hook][id] = true;
        if (id > highestCounted[hook]) highestCounted[hook] = id;
        Record storage t = _records[hook];
        if (r.status == IRangeCall.Status.Unsold) {
            ++t.unsold;
        } else {
            ++t.sold;
            if (r.status == IRangeCall.Status.Exercised) ++t.exercised;
            else if (r.status == IRangeCall.Status.KnockedOut) ++t.knockedOut;
            else ++t.lapsed;
            t.cumNotionalQuote += r.notionalQuote;
            t.cumPremium += r.premium;
            t.cumClaimFunded += r.claimFunded;
            t.cumBaseBought += r.baseBought;
            t.cumStrikePaid += r.strikePaid;
            t.cumVsPlain += r.lpVsPlain;
        }
        emit Counted(address(hook), id, r.status, r.lpVsPlain);
    }
}
