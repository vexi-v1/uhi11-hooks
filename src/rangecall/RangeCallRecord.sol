// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "./IRangeCall.sol";
import {RangeCallReceipts} from "./RangeCallExerciseLens.sol";

/// @title RangeCallRecord
/// @notice A curator's track record, kept on chain. Each RangeCall hook has one curator; this contract adds
///         up that hook's finished series: how many sold, how each ended, the premiums taken, the claims paid,
///         the base sold at the strike, and the LPs' result against the same range without the right.
/// @dev    Nothing is reported to this contract. `count` reads the series from the hook's own storage
///         (`seriesSlots`), anyone may call it, and each series counts once, only when its figures can no
///         longer change. The hook is not involved and stores no record. A record is as trustworthy as the
///         code at the hook address it is read for.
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
        /// @dev Sum of the receipts' `lpVsPlain`: what the LPs made against the same range without the right.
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

    /// @notice The record of `hook`.
    function record(IRangeCall hook) external view returns (Record memory) {
        return _records[hook];
    }

    /// @notice Whether the figures of series `id` can no longer change.
    /// @dev    `Unsold`, `Expired` and `Exercised` are closed. `KnockedOut` is final once the floor is settled
    ///         (`escrow == 0`) or expiry has passed, because until then the holder may still buy the floor.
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
