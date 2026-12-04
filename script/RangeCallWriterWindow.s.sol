// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {IERC20Minimal} from "v4-core/src/interfaces/external/IERC20Minimal.sol";
import {FullMath} from "v4-core/src/libraries/FullMath.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {IRangeCall} from "../src/rangecall/IRangeCall.sol";
import {RangeCallReceipts} from "../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallHook} from "../src/rangecall/RangeCallHook.sol";
import {RangeCallBidWindow} from "./RangeCallBidWindow.s.sol";

/// @notice Compare one LP's share of the premium before and after an optional local deposit.
contract RangeCallWriterWindow is RangeCallBidWindow {
    enum Fit {
        NoShares,
        Unfunded,
        NoEligibleBid,
        BelowMinimum,
        EarlyOnly,
        WholeWindow
    }

    struct Scenario {
        Fit fit;
        uint128 shares;
        uint128 totalLiquidity;
        uint256 next;
        uint256 nextAsk;
        uint256 nextPremium;
        uint256 last;
        uint256 lastAsk;
        uint256 lastPremium;
        uint256 lastQualifying;
    }

    struct Decision {
        uint256 observed;
        uint256 withdrawCutoff;
        bool canWithdrawNow;
        bool canWithdrawNextSecond;
        bool depositsOpen;
        bool depositAttempted;
        bool depositSucceeded;
        uint256 baseIn;
        bytes depositError;
        Scenario current;
        Scenario proposed;
    }

    error SnapshotRestoreFailed();

    function run(
        IRangeCall hook,
        uint256 id,
        uint256 openingBlock,
        uint256 observationBlock,
        address lp,
        uint128 additionalLiquidity,
        uint256 maxBaseIn,
        uint256 minimumPremium
    ) external returns (Decision memory d) {
        if (vm.getBlockNumber() != observationBlock || openingBlock > observationBlock) {
            revert ObservationBlockMismatch();
        }
        Window memory window = _openingWindow(hook, id, openingBlock);
        d = inspect(hook, id, window, lp, additionalLiquidity, maxBaseIn, minimumPremium);

        console2.log("Chain / pinned block", block.chainid, observationBlock);
        console2.log("Observation Unix second", d.observed);
        console2.log("Hook", address(hook));
        console2.log("Series", id);
        console2.log("LP", lp);
        _printFunding(hook, lp);
        console2.log("Requested additional liquidity", uint256(additionalLiquidity));
        console2.log("Maximum additional raw BASE", maxBaseIn);
        console2.log("Personal minimum in raw QUOTE, after share rounding and before gas", minimumPremium);
        console2.log("Withdrawal closes at Unix second (inclusive)", d.withdrawCutoff);
        console2.log("Current shares withdrawable at observation", d.canWithdrawNow);
        console2.log("Current shares still withdrawable at next second", d.canWithdrawNextSecond);
        console2.log("Deposits open at observation", d.depositsOpen);
        console2.log("A later timestamp can still admit a deposit", d.depositsOpen && d.observed + 1 < window.start);
        console2.log("Auction start / exclusive end", uint256(window.start), uint256(window.end));
        _print("Current", d.current);
        if (d.depositAttempted) {
            if (d.depositSucceeded) {
                console2.log("Simulated BASE paid", d.baseIn);
                _print("Proposed", d.proposed);
            } else {
                console2.log("Proposed deposit reverted with data");
                console2.logBytes(d.depositError);
            }
        }
        console2.log("Premium with no buyer: 0 raw QUOTE. The LP minimum is a private decision threshold.");
    }

    function inspect(
        IRangeCall hook,
        uint256 id,
        Window memory window,
        address lp,
        uint128 additionalLiquidity,
        uint256 maxBaseIn,
        uint256 minimumPremium
    ) public returns (Decision memory d) {
        if (lp == address(0)) revert IRangeCall.ZeroAddress();
        IRangeCall.Phase phase = hook.phase(id);
        if (phase != IRangeCall.Phase.Open && phase != IRangeCall.Phase.Auction) revert Unavailable(phase);
        d.observed = vm.getBlockTimestamp();
        d.depositsOpen = phase == IRangeCall.Phase.Open;
        uint256 cutoffDuration = RangeCallHook(address(hook)).WITHDRAW_CUTOFF();
        d.withdrawCutoff = window.start > cutoffDuration ? window.start - cutoffDuration : 0;
        d.current = _scenario(hook, id, window, lp, minimumPremium);
        d.canWithdrawNow = d.depositsOpen && d.current.shares != 0 && d.observed < d.withdrawCutoff;
        d.canWithdrawNextSecond = d.canWithdrawNow && d.observed + 1 < d.withdrawCutoff;
        if (additionalLiquidity == 0) return d;

        d.depositAttempted = true;
        uint256 snapshot = vm.snapshotState();
        vm.prank(lp);
        try hook.deposit(id, additionalLiquidity, maxBaseIn) returns (uint256 paid) {
            d.baseIn = paid;
            d.depositSucceeded = true;
            d.proposed = _scenario(hook, id, window, lp, minimumPremium);
        } catch (bytes memory reason) {
            d.depositError = reason;
        }
        if (!vm.revertToStateAndDelete(snapshot)) revert SnapshotRestoreFailed();
    }

    function _scenario(IRangeCall hook, uint256 id, Window memory w, address lp, uint256 minimum)
        private
        returns (Scenario memory s)
    {
        (s.shares,) = hook.sharesOf(id, lp);
        s.totalLiquidity = RangeCallReceipts.read(hook, id).liquidity;
        if (s.shares == 0) return s;
        // A below-minimum presale lot can become funded by the proposed deposit.
        uint256 now_ = vm.getBlockTimestamp();
        if (now_ < w.start) {
            vm.warp(w.start);
            bool funded = hook.phase(id) == IRangeCall.Phase.Auction;
            vm.warp(now_);
            if (!funded) {
                s.fit = Fit.Unfunded;
                return s;
            }
        }
        Plan memory available = _plan(hook, id, w, type(uint256).max, lp);
        s.last = uint256(w.end) - 1;
        if (!available.distancePasses || available.next == 0) {
            s.fit = Fit.NoEligibleBid;
            return s;
        }
        s.next = available.next;
        s.nextAsk = available.nextPrice;
        s.lastAsk = available.lastPrice;
        s.nextPremium = FullMath.mulDiv(s.nextAsk, s.shares, s.totalLiquidity);
        s.lastPremium = FullMath.mulDiv(s.lastAsk, s.shares, s.totalLiquidity);
        if (s.lastPremium >= minimum) {
            s.fit = Fit.WholeWindow;
            s.lastQualifying = s.last;
        } else if (s.nextPremium < minimum) {
            s.fit = Fit.BelowMinimum;
        } else {
            s.fit = Fit.EarlyOnly;
            // The LP earns at least minimum exactly when the whole-lot ask reaches this integer.
            uint256 minAsk = FullMath.mulDivRoundingUp(minimum, s.totalLiquidity, s.shares);
            Plan memory below = _plan(hook, id, w, minAsk - 1, lp);
            s.lastQualifying = below.first - 1;
        }
    }

    function _printFunding(IRangeCall hook, address lp) private view {
        PoolKey memory key = hook.poolKey();
        bool baseIs0 = RangeCallHook(address(hook)).baseIsCurrency0();
        address base = Currency.unwrap(baseIs0 ? key.currency0 : key.currency1);
        console2.log("BASE", base);
        console2.log("QUOTE", Currency.unwrap(baseIs0 ? key.currency1 : key.currency0));
        console2.log("LP available BASE at observation", IERC20Minimal(base).balanceOf(lp));
        console2.log("LP BASE allowance to hook at observation", IERC20Minimal(base).allowance(lp, address(hook)));
    }

    function _print(string memory label, Scenario memory s) private pure {
        console2.log(string.concat(label, " LP shares"), uint256(s.shares));
        console2.log(string.concat(label, " lot liquidity"), uint256(s.totalLiquidity));
        if (s.fit == Fit.NoShares) {
            console2.log("No LP entitlement in this scenario.");
            return;
        }
        if (s.fit == Fit.Unfunded) {
            console2.log("Lot below the hook minimum for a funded auction.");
            return;
        }
        if (s.fit == Fit.NoEligibleBid) {
            console2.log("No later admissible bid at the pinned pool state.");
            return;
        }

        console2.log(string.concat(label, " next / final possible bid second"), s.next, s.last);
        console2.log(string.concat(label, " whole-lot ask at next / final second"), s.nextAsk, s.lastAsk);
        console2.log(string.concat(label, " LP premium at next second"), s.nextPremium);
        console2.log(string.concat(label, " LP premium at final second"), s.lastPremium);
        if (s.fit == Fit.WholeWindow) console2.log("Any eligible bid in the remaining window meets the LP minimum.");
        else if (s.fit == Fit.EarlyOnly) console2.log("Only an earlier bid can meet the LP minimum.");
        else console2.log("Even the highest remaining bid price falls short of the LP minimum.");
        if (s.lastQualifying != 0) console2.log("Last Unix second meeting the LP minimum", s.lastQualifying);
    }
}
