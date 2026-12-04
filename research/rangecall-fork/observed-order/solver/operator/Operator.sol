// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

/// @notice Disposable gas benchmark. The same operating key controls bidding, sourcing and settlement.
contract Operator {
    struct Call {
        address target;
        bytes data;
    }

    address public immutable operator = msg.sender;

    error Unauthorized();

    function execute(Call[] calldata calls) external {
        if (msg.sender != operator) revert Unauthorized();
        _execute(calls);
    }

    function solve(address settlement, bytes calldata solution) external {
        if (msg.sender != operator) revert Unauthorized();
        assembly {
            tstore(0, settlement)
        }
        _call(settlement, solution);
        assembly {
            tstore(0, 0)
        }
    }

    /// @dev GPv2 calls this once in its pre-interaction phase, before collecting the customer's USDC.
    function provide(Call[] calldata calls) external {
        address settlement;
        assembly {
            settlement := tload(0)
        }
        if (msg.sender != settlement) revert Unauthorized();
        assembly {
            tstore(0, 0)
        }
        _execute(calls);
    }

    function _execute(Call[] calldata calls) private {
        for (uint256 i; i < calls.length; ++i) {
            _call(calls[i].target, calls[i].data);
        }
    }

    function _call(address target, bytes calldata data) private {
        (bool ok, bytes memory reason) = target.call(data);
        if (!ok) {
            assembly {
                revert(add(reason, 32), mload(reason))
            }
        }
    }
}
