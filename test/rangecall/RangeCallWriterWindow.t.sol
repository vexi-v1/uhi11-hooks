// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {RangeCallFixture} from "./RangeCallFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallBidWindow} from "../../script/RangeCallBidWindow.s.sol";
import {RangeCallWriterWindow} from "../../script/RangeCallWriterWindow.s.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

abstract contract RangeCallWriterWindowTest is RangeCallFixture {
    // Chosen before inspecting the auction. The minimum is this LP's share of QUOTE, before gas.
    uint256 internal constant PERSONAL_MINIMUM = 3e18;
    uint128 internal constant A_SHARES = 33_333e18 + 7;
    uint128 internal constant B_SHARES = 66_667e18 + 11;
    uint128 internal constant ADDITION = 12_345e18 + 5;
    uint256 internal id;
    RangeCallBidWindow.Window internal window;
    RangeCallWriterWindow internal planner;

    function setUp() public virtual override {
        super.setUp();
        planner = new RangeCallWriterWindow();
        (window.start, window.end,) = _schedule();
        id = _open(STRIKE, CAP);
        _deposit(lpA, id, A_SHARES);
        _deposit(lpB, id, B_SHARES);
    }

    function _baseToken() internal view returns (MockERC20) {
        return MockERC20(Currency.unwrap(base));
    }

    /// A finite allowance makes its restoration observable even for tokens that leave unlimited approvals intact.
    function _approveBase(address lp, uint256 amount) internal {
        vm.prank(lp);
        _baseToken().approve(address(hook), amount);
    }

    function _accountState(address lp) internal view returns (bytes32) {
        (uint128 shares, bool paid) = hook.sharesOf(id, lp);
        return keccak256(
            abi.encode(
                _erc20(base, lp),
                _erc20(base, address(manager)),
                _baseToken().allowance(lp, address(hook)),
                shares,
                paid,
                hook.receipt(id).liquidity,
                _positionLiquidity(id),
                vm.getBlockTimestamp()
            )
        );
    }

    function _inspect(address lp, uint128 add, uint256 maxBase, uint256 minimum)
        private
        returns (RangeCallWriterWindow.Decision memory)
    {
        return planner.inspect(hook, id, window, lp, add, maxBase, minimum);
    }

    function _claimAndMeasure(address lp) private returns (uint256 amount) {
        uint256 before = _erc20(quoteC, lp);
        vm.prank(lp);
        amount = hook.claimPremium(id);
        assertEq(_erc20(quoteC, lp) - before, amount);
    }

    function test_personalMinimum_andActualTwoLpClaims() public {
        RangeCallWriterWindow.Scenario memory selected = _inspect(lpA, 0, 0, PERSONAL_MINIMUM).current;
        assertEq(uint256(selected.fit), uint256(RangeCallWriterWindow.Fit.EarlyOnly));
        assertEq(selected.next, window.start);
        assertEq(selected.last, uint256(window.end) - 1);
        assertEq(selected.shares, A_SHARES);
        assertEq(selected.totalLiquidity, A_SHARES + B_SHARES);
        assertGe(selected.nextPremium, PERSONAL_MINIMUM);
        assertLt(selected.lastPremium, PERSONAL_MINIMUM);
        assertGe(selected.lastQualifying, selected.next);
        assertLt(selected.lastQualifying, selected.last);

        vm.warp(selected.lastQualifying + 1);
        (uint256 tooLate,,,,) = hook.quote(id);
        assertLt(tooLate * A_SHARES / (A_SHARES + B_SHARES), PERSONAL_MINIMUM);
        vm.warp(selected.lastQualifying);
        (uint256 ask,,,,) = hook.quote(id);
        uint256 paid = _bid(lpC, id, lpC);
        assertEq(paid, ask);
        assertEq(hook.receipt(id).premium, paid);
        uint256 expectedA = (paid * A_SHARES) / (A_SHARES + B_SHARES);
        assertGt(mulmod(paid, A_SHARES, A_SHARES + B_SHARES), 0, "exercise floor division");
        assertGe(expectedA, PERSONAL_MINIMUM);
        assertEq(_claimAndMeasure(lpA), expectedA);
        uint256 expectedB = (paid * B_SHARES) / (A_SHARES + B_SHARES);
        assertEq(_claimAndMeasure(lpB), expectedB);
        assertEq(expectedA + expectedB, paid - 1, "independent floors leave one atom");
        emit log_named_uint("Last qualifying auction offset (seconds)", selected.lastQualifying - window.start);
        emit log_named_uint("Personal PREMIUM actually claimed (raw QUOTE)", expectedA);
        emit log_named_uint("Second LP PREMIUM actually claimed (raw QUOTE)", expectedB);
    }

    function test_flooredThresholds_areInclusiveAtBothEnds() public {
        RangeCallWriterWindow.Scenario memory sample = _inspect(lpA, 0, 0, 0).current;
        assertEq(sample.nextPremium, sample.nextAsk * A_SHARES / (A_SHARES + B_SHARES));
        assertEq(sample.lastPremium, sample.lastAsk * A_SHARES / (A_SHARES + B_SHARES));
        assertGt(sample.nextPremium, sample.lastPremium);
        RangeCallWriterWindow.Scenario memory all = _inspect(lpA, 0, 0, sample.lastPremium).current;
        assertEq(uint256(all.fit), uint256(RangeCallWriterWindow.Fit.WholeWindow));
        assertEq(all.lastQualifying, sample.last);
        RangeCallWriterWindow.Scenario memory onlyStart = _inspect(lpA, 0, 0, sample.nextPremium).current;
        assertEq(uint256(onlyStart.fit), uint256(RangeCallWriterWindow.Fit.EarlyOnly));
        assertEq(onlyStart.lastQualifying, sample.next);
        RangeCallWriterWindow.Scenario memory none = _inspect(lpA, 0, 0, sample.nextPremium + 1).current;
        assertEq(uint256(none.fit), uint256(RangeCallWriterWindow.Fit.BelowMinimum));
        assertEq(none.lastQualifying, 0);
    }

    function test_additionalDeposit_restoresStateAndMatchesActualDepositBidAndClaim() public {
        (int24 lo, int24 hi) = _ticksOf(id);
        uint256 expectedIn = _baseIn(lo, hi, ADDITION);
        _approveBase(lpA, expectedIn + 19);
        bytes32 before = _accountState(lpA);
        RangeCallWriterWindow.Decision memory d = _inspect(lpA, ADDITION, expectedIn, PERSONAL_MINIMUM);
        assertEq(_accountState(lpA), before);
        assertTrue(d.depositAttempted && d.depositSucceeded && d.depositsOpen);
        assertEq(d.baseIn, expectedIn);
        assertEq(d.current.shares, A_SHARES);
        assertEq(d.current.totalLiquidity, A_SHARES + B_SHARES);
        assertEq(d.proposed.shares, A_SHARES + ADDITION);
        assertEq(d.proposed.totalLiquidity, A_SHARES + B_SHARES + ADDITION);
        assertGt(d.proposed.nextPremium, d.current.nextPremium);

        vm.prank(lpA);
        assertEq(hook.deposit(id, ADDITION, expectedIn), d.baseIn);
        assertEq(_baseToken().allowance(lpA, address(hook)), 19);
        vm.warp(d.proposed.next);
        assertEq(_bid(lpC, id, lpC), d.proposed.nextAsk);
        assertEq(_claimAndMeasure(lpA), d.proposed.nextPremium);
    }

    function test_failedDeposit_doesNotUseUnownedBaseOrGrantAllowance() public {
        (int24 lo, int24 hi) = _ticksOf(id);
        uint256 needed = _baseIn(lo, hi, ADDITION);
        _approveBase(lpA, needed - 1);
        bytes32 before = _accountState(lpA);
        RangeCallWriterWindow.Decision memory d = _inspect(lpA, ADDITION, needed, PERSONAL_MINIMUM);
        assertTrue(d.depositAttempted && !d.depositSucceeded);
        assertGt(d.depositError.length, 0);
        assertEq(_accountState(lpA), before);
        assertEq(d.current.shares, A_SHARES);

        _approveBase(lpA, needed);
        before = _accountState(lpA);
        d = _inspect(lpA, ADDITION, needed - 1, PERSONAL_MINIMUM);
        assertTrue(d.depositAttempted && !d.depositSucceeded);
        assertEq(bytes4(d.depositError), IRangeCall.BaseInAboveMax.selector);
        assertEq(_accountState(lpA), before);

        _approveBase(lpD, needed); // lpD still owns no BASE.
        before = _accountState(lpD);
        d = _inspect(lpD, ADDITION, needed, PERSONAL_MINIMUM);
        assertTrue(d.depositAttempted && !d.depositSucceeded);
        assertEq(uint256(d.current.fit), uint256(RangeCallWriterWindow.Fit.NoShares));
        assertEq(_accountState(lpD), before);
    }

    function test_cutoff_oneSecondBefore_exactlyAtCutoff_andAuctionStart() public {
        uint256 cutoff = uint256(window.start) - hook.WITHDRAW_CUTOFF();
        vm.warp(cutoff - 2);
        assertTrue(_inspect(lpA, 0, 0, 0).canWithdrawNextSecond);
        vm.warp(cutoff - 1);
        RangeCallWriterWindow.Decision memory d = _inspect(lpA, 0, 0, PERSONAL_MINIMUM);
        assertEq(d.withdrawCutoff, cutoff);
        assertTrue(d.canWithdrawNow);
        assertFalse(d.canWithdrawNextSecond);
        vm.prank(lpA);
        assertGt(hook.withdraw(id, 1e18), 0);

        vm.warp(cutoff);
        d = _inspect(lpA, ADDITION, type(uint256).max, PERSONAL_MINIMUM);
        assertFalse(d.canWithdrawNow || d.canWithdrawNextSecond);
        assertTrue(d.depositsOpen && d.depositSucceeded);
        vm.expectRevert(IRangeCall.WithdrawClosed.selector);
        vm.prank(lpA);
        hook.withdraw(id, 1e18);
        vm.warp(window.start);
        d = _inspect(lpA, 0, 0, PERSONAL_MINIMUM);
        assertFalse(d.depositsOpen || d.canWithdrawNow);
        assertEq(d.current.next, uint256(window.start) + 1);
    }

    function test_realDepositCanFundAnInitiallySmallLot() public {
        id = _open(STRIKE + 10, CAP + 10);
        _deposit(lpA, id, 1_000e18);
        RangeCallWriterWindow.Decision memory d = _inspect(lpA, 100_000e18, type(uint256).max, 1);
        assertEq(uint256(d.current.fit), uint256(RangeCallWriterWindow.Fit.Unfunded));
        assertTrue(d.depositSucceeded);
        assertEq(uint256(d.proposed.fit), uint256(RangeCallWriterWindow.Fit.WholeWindow));
        assertEq(hook.receipt(id).liquidity, 1_000e18);
    }

    function test_distanceCanPreventASaleAtEveryQuotedPrice() public {
        _addBackground(key, 30_000e18);
        vm.warp(window.start);
        _swapToDocTick(180);
        RangeCallWriterWindow.Decision memory d = _inspect(lpA, 0, 0, 1);
        assertEq(uint256(d.current.fit), uint256(RangeCallWriterWindow.Fit.NoEligibleBid));
        vm.expectRevert(IRangeCall.TooCloseToStrike.selector);
        hook.bid(id, type(uint256).max, lpC);
    }

    function test_noSaleYieldsNoPremium_evenWhenEveryQuotedAskMeetsMinimum() public {
        RangeCallWriterWindow.Scenario memory s = _inspect(lpA, 0, 0, 1).current;
        assertEq(uint256(s.fit), uint256(RangeCallWriterWindow.Fit.WholeWindow));
        vm.warp(window.end - 1);
        s = _inspect(lpA, 0, 0, 1).current;
        assertEq(uint256(s.fit), uint256(RangeCallWriterWindow.Fit.NoEligibleBid));
        vm.warp(window.end);
        hook.close(id);
        vm.prank(lpA);
        (, uint256 quoteOut) = hook.redeem(id);
        assertEq(quoteOut, 0);
        assertEq(hook.receipt(id).premium, 0);
    }
}

contract RangeCallWriterWindowBase0Test is RangeCallWriterWindowTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallWriterWindowBase1Test is RangeCallWriterWindowTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
