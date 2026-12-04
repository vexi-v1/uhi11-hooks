// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {FloorRangeFixture} from "./FloorRangeFixture.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";

/// @notice One representative lifecycle of every user function, for gas measurement. Accurate numbers
///         need each call in its own transaction (otherwise storage written earlier in the test is priced
///         as a warm re-write):
///         FOUNDRY_PROFILE=floorrange forge test --match-test test_gas_lifecycle --isolate -vv
abstract contract GasTest is FloorRangeFixture {
    /// @notice Logs the gas of every user function over one representative term.
    function test_gas_lifecycle() public {
        uint256 termId = _open();
        _gas("openTerm");
        _deposit(lpA, termId, 1000e18);
        _gas("deposit (first of the term)");
        _churn(1);
        _deposit(lpB, termId, 500e18);
        _gas("deposit (collects fees)");
        _deposit(lpC, termId, 100e18);
        vm.prank(lpC);
        hook.withdraw(termId);
        _gas("withdraw (Deposit phase)");
        vm.warp(depositEnd + 600);
        _underwrite(uw1, termId);
        _gas("underwrite (fill and activate)");
        _churn(1);
        _moveBase(1200);
        _gas("swap through the range, record written (router call)");
        vm.prank(lpB);
        hook.exercise(termId, 200e18, 0);
        _gas("exercise above the range (no base)");
        vm.prank(stranger);
        hook.releaseEscrow(termId);
        _gas("releaseEscrow");
        _moveBase(-1200);
        vm.prank(lpA);
        hook.exercise(termId, 400e18, 0);
        _gas("exercise below the floor");
        _moveTo(key, SQRT_PRICE_1_1);
        vm.prank(lpB);
        hook.exercise(termId, 100e18, 0);
        _gas("exercise inside the range");
        _churn(1);
        vm.warp(expiry);
        hook.settleTerm(termId);
        _gas("settleTerm (removes the rest)");
        vm.prank(lpA);
        hook.withdraw(termId);
        _gas("withdraw (Settled phase)");
        vm.prank(lpB);
        hook.withdraw(termId);
        vm.prank(uw1);
        hook.claim(termId);
        _gas("claim");
        _assertPhase(termId, IFloorRangeHook.Phase.Settled);
        assertTrue(hook.getTerm(termId).underwriterClaimed);
        assertEq(hook.getTerm(termId).sharesExercised, 700e18);
    }

    function test_gas_underwritingAtQuotedSpot() public {
        uint256 id = _open();
        _deposit(lpA, id, 1000e18);
        vm.warp(depositEnd + 1980);
        _moveBase(300);
        uint256 spot = _floorPriceX96(_poolTick(300), _poolTick(300));
        uint256 snapshot = vm.snapshotState();
        _underwrite(uw1, id);
        _gas("unguarded underwriting");
        assertTrue(vm.revertToState(snapshot));
        vm.prank(uw1);
        (bool filled, bytes memory reason) = address(hook).call(
            abi.encodeCall(IFloorRangeHook.underwriteWithMinPrice, (id, block.timestamp, spot + 1))
        );
        _gas("guarded underwriting, spot below minimum");
        assertFalse(filled);
        assertEq(reason, abi.encodeWithSelector(IFloorRangeHook.SlippageExceeded.selector));
        vm.prank(uw1);
        hook.underwriteWithMinPrice(id, block.timestamp, spot);
        _gas("guarded underwriting, exact minimum");
    }

    function test_gas_optionalPurchasedBase() public {
        uint256 id = _liveTermChecked(1000e18, 600e18);
        uint256 openingBase = _bal(base, uw1);
        vm.prank(uw1);
        MockERC20(Currency.unwrap(base)).transfer(uw2, openingBase);
        _moveBase(-1200);
        vm.prank(lpA);
        hook.exercise(id, 480e18, 0);
        vm.prank(uw1);
        hook.claimPurchasedBase(id);
        _gas("claimPurchasedBase (first claim, empty wallet)");
        vm.prank(lpA);
        hook.exercise(id, 520e18, 0);
        vm.prank(uw1);
        hook.claimPurchasedBase(id);
        _gas("claimPurchasedBase (later claim, funded wallet)");
    }

    /// @dev Logs `gasTotalUsed` of the last call. The cheatcode is read with a raw static call because the
    ///      installed forge-std declares a longer `Gas` struct than this forge binary returns; the first
    ///      two words (gasLimit, gasTotalUsed) are the same in both.
    function _gas(string memory what) internal {
        (bool ok, bytes memory ret) = address(vm).staticcall(abi.encodeWithSignature("lastCallGas()"));
        require(ok, "lastCallGas");
        (, uint256 used) = abi.decode(ret, (uint256, uint256));
        emit log_named_uint(string.concat("gas: ", what), used);
    }
}

contract GasTest_Base0 is GasTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract GasTest_Base1 is GasTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
