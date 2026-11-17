// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {Deployers} from "v4-core/test/utils/Deployers.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @title HookTest
/// @notice Shared test fixture: a real PoolManager, the official test routers and two mock tokens.
/// @dev Hooks are deployed with `deployCodeTo` at an address whose low 14 bits equal the hook's
///      permission flags, which is what the PoolManager checks. A real deployment mines a CREATE2 salt.
abstract contract HookTest is Deployers {
    /// @dev High bits used for test hook addresses, so they never collide with precompiles.
    uint160 internal constant HOOK_NAMESPACE = uint160(0x4444) << 144;

    /// @notice Deploys the PoolManager, the routers and two approved 18-decimal tokens.
    function _deployCore() internal {
        deployFreshManagerAndRouters();
        (currency0, currency1) = deployMintAndApprove2Currencies();
    }

    /// @notice Deploys `artifact` at an address that encodes `flags`.
    /// @param artifact Foundry artifact, for example "Hook.sol:Hook".
    /// @param constructorArgs ABI-encoded constructor arguments.
    /// @param flags Hook permission flags (low 14 bits of the address).
    /// @param slot Distinguishes several hooks with the same flags in one test.
    function _deployHook(string memory artifact, bytes memory constructorArgs, uint160 flags, uint160 slot)
        internal
        returns (address hook)
    {
        hook = address(HOOK_NAMESPACE | (slot << 16) | flags);
        deployCodeTo(artifact, constructorArgs, hook);
    }

    /// @notice Mints `amount` of `currency` to `to` and approves `spender` for it.
    function _fund(Currency currency, address to, uint256 amount, address spender) internal {
        MockERC20 token = MockERC20(Currency.unwrap(currency));
        token.mint(to, amount);
        vm.prank(to);
        token.approve(spender, type(uint256).max);
    }
}
