// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

abstract contract SettleAndClaimTest is FloorRangeFixture {
    function _outcome(uint256 id) private view returns (bytes32) {
        return keccak256(
            abi.encode(
                hook.getTerm(id),
                hook.termRecord(id),
                hook.lpAccount(id, lpA),
                hook.lpAccount(id, lpB),
                _bal(base, uw1),
                _bal(quote, uw1),
                _bal(base, address(hook)),
                _bal(quote, address(hook))
            )
        );
    }

    function _close(uint256 id, bool combined) private returns (uint256[4] memory payout) {
        if (!combined) hook.settleTerm(id);
        vm.prank(uw1);
        if (combined) (payout[0], payout[1], payout[2], payout[3]) = hook.settleAndClaim(id);
        else (payout[0], payout[1], payout[2], payout[3]) = hook.claim(id);
    }

    function _matchSeparate(uint256 id) private returns (uint256[4] memory payout) {
        uint256 snap = vm.snapshotState();
        uint256[4] memory separate = _close(id, false);
        bytes32 state = _outcome(id);
        assertTrue(vm.revertToState(snap));
        payout = _close(id, true);
        assertEq(abi.encode(payout), abi.encode(separate));
        assertEq(_outcome(id), state);
    }

    function test_expiredWithoutExercise_preservesLpWithdrawalAndFees() public {
        uint256 id = _liveTermChecked(1000e18, 600e18);
        _churn(3);
        vm.warp(expiry);
        uint256 snap = vm.snapshotState();
        _close(id, false);
        bytes32 expected = _withdrawBoth(id);
        assertTrue(vm.revertToState(snap));
        uint256[4] memory payout = _matchSeparate(id);
        assertEq(payout[1], 0);
        assertGt(payout[0], 0);
        assertGt(payout[2] + payout[3], 0);
        assertEq(_withdrawBoth(id), expected);
    }

    function _withdrawBoth(uint256 id) private returns (bytes32) {
        vm.prank(lpA);
        hook.withdraw(id);
        vm.prank(lpB);
        hook.withdraw(id);
        return keccak256(abi.encode(_bal(base, lpA), _bal(quote, lpA), _bal(base, lpB), _bal(quote, lpB)));
    }

    function test_fullEarlyExercise_afterPurchasedBaseAndEscrowRelease() public {
        uint256 id = _liveTermChecked(1000e18, 600e18);
        _moveBase(-1200);
        (uint256 first,) = _exerciseChecked(lpA, id, 480e18);
        vm.prank(uw1);
        assertEq(hook.claimPurchasedBase(id), first);
        _moveBase(1200);
        _exerciseChecked(lpB, id, 600e18);
        assertGt(hook.releaseEscrow(id), 0);
        _moveBase(-1200);
        (uint256 later,) = _exerciseChecked(lpA, id, 520e18);
        uint256[4] memory payout = _matchSeparate(id);
        assertEq(payout[1], later);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.claim(id);
    }

    function test_otherSettlerWinsRace_writerStillCollectsOnce() public {
        uint256 id = _liveTermChecked(1000e18, 600e18);
        vm.warp(expiry);
        bytes32 beforeSettlement = _outcome(id);
        vm.prank(lpA);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.settleAndClaim(id);
        assertEq(_outcome(id), beforeSettlement);
        vm.prank(stranger);
        hook.settleTerm(id);
        vm.prank(uw1);
        (uint256 escrow,,,) = hook.settleAndClaim(id);
        assertEq(escrow, hook.getTerm(id).escrowTotal);
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.settleAndClaim(id);
    }

    function test_ineligibleBeforeFundingAndWhileSharesRemain() public {
        uint256 id = _open();
        vm.prank(uw1);
        vm.expectRevert(IFloorRangeHook.NothingToClaim.selector);
        hook.settleAndClaim(id);
        _depositChecked(lpA, id, 1000e18);
        vm.warp(depositEnd);
        _underwriteChecked(uw1, id);
        bytes32 beforeAttempt = _outcome(id);
        vm.prank(uw1);
        vm.expectRevert(abi.encodeWithSelector(IFloorRangeHook.WrongPhase.selector, IFloorRangeHook.Phase.Live));
        hook.settleAndClaim(id);
        assertEq(_outcome(id), beforeAttempt);
    }
}

contract SettleAndClaimTest_Base0 is SettleAndClaimTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract SettleAndClaimTest_Base1 is SettleAndClaimTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
