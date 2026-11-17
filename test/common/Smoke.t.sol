// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {HookTest} from "./HookTest.sol";
import {BaseHook} from "../../src/common/BaseHook.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";

/// @notice Counts swaps. Only used to prove the toolchain and the fixture work.
contract CountingHook is BaseHook {
    uint256 public swaps;

    constructor(IPoolManager _poolManager) BaseHook(_poolManager) {}

    function getHookPermissions() public pure override returns (Hooks.Permissions memory p) {
        p.afterSwap = true;
    }

    function afterSwap(address, PoolKey calldata, SwapParams calldata, BalanceDelta, bytes calldata)
        external
        override
        onlyPoolManager
        returns (bytes4, int128)
    {
        swaps++;
        return (IHooks.afterSwap.selector, 0);
    }
}

contract SmokeTest is HookTest {
    CountingHook internal hook;

    function setUp() public {
        _deployCore();
        hook = CountingHook(
            _deployHook("Smoke.t.sol:CountingHook", abi.encode(manager), Hooks.AFTER_SWAP_FLAG, 1)
        );
        (key,) = initPoolAndAddLiquidity(currency0, currency1, IHooks(address(hook)), 3000, SQRT_PRICE_1_1);
    }

    function test_swapCallsTheHook() public {
        swap(key, true, -1e15, ZERO_BYTES);
        assertEq(hook.swaps(), 1);
    }

    function test_callbackRejectsOtherCallers() public {
        SwapParams memory params;
        vm.expectRevert(BaseHook.NotPoolManager.selector);
        hook.afterSwap(address(this), key, params, BalanceDelta.wrap(0), ZERO_BYTES);
    }

    function test_unimplementedCallbackReverts() public {
        vm.prank(address(manager));
        vm.expectRevert(BaseHook.HookNotImplemented.selector);
        hook.beforeDonate(address(this), key, 0, 0, ZERO_BYTES);
    }
}
