// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "./IRangeCall.sol";

/// @title RangeCallRight
/// @notice ERC-6909 token of supply one per id: the purchase right of a RangeCall series.
/// @dev The inheriting hook decides when a right may move (`_rightTransferable`) and mints and burns it.
abstract contract RangeCallRight is IRangeCall {
    /// @dev The single owner of right `id`, zero when it does not exist.
    mapping(uint256 id => address) internal holderOf;

    /// @inheritdoc IRangeCall
    mapping(address owner => mapping(address spender => bool)) public isOperator;

    /// @inheritdoc IRangeCall
    mapping(address owner => mapping(address spender => mapping(uint256 id => uint256))) public allowance;

    /// @dev Whether right `id` may be transferred now.
    function _rightTransferable(uint256 id) internal view virtual returns (bool);

    /// @inheritdoc IRangeCall
    function balanceOf(address owner, uint256 id) external view returns (uint256) {
        return owner != address(0) && holderOf[id] == owner ? 1 : 0;
    }

    /// @inheritdoc IRangeCall
    function transfer(address receiver, uint256 id, uint256 amount) external returns (bool) {
        _move(msg.sender, receiver, id, amount);
        return true;
    }

    /// @inheritdoc IRangeCall
    function transferFrom(address sender, address receiver, uint256 id, uint256 amount) external returns (bool) {
        if (msg.sender != sender && !isOperator[sender][msg.sender]) {
            uint256 allowed = allowance[sender][msg.sender][id];
            if (allowed != type(uint256).max) allowance[sender][msg.sender][id] = allowed - amount;
        }
        _move(sender, receiver, id, amount);
        return true;
    }

    /// @inheritdoc IRangeCall
    function approve(address spender, uint256 id, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender][id] = amount;
        emit Approval(msg.sender, spender, id, amount);
        return true;
    }

    /// @inheritdoc IRangeCall
    function setOperator(address operator, bool approved) external returns (bool) {
        isOperator[msg.sender][operator] = approved;
        emit OperatorSet(msg.sender, operator, approved);
        return true;
    }

    /// @inheritdoc IRangeCall
    function supportsInterface(bytes4 interfaceId) external pure returns (bool) {
        return interfaceId == 0x01ffc9a7 // ERC-165
            || interfaceId == 0x0f632fb3; // ERC-6909
    }

    function _move(address sender, address receiver, uint256 id, uint256 amount) private {
        if (amount != 1) revert InvalidRightAmount();
        if (receiver == address(0)) revert ZeroAddress();
        if (sender == address(0) || holderOf[id] != sender) revert NotHolder();
        if (!_rightTransferable(id)) revert RightNotTransferable();
        holderOf[id] = receiver;
        emit Transfer(msg.sender, sender, receiver, id, 1);
    }

    /// @dev Creates right `id` owned by `to`.
    function _mintRight(address to, uint256 id) internal {
        holderOf[id] = to;
        emit Transfer(msg.sender, address(0), to, id, 1);
    }

    /// @dev Destroys right `id`.
    function _burnRight(uint256 id) internal {
        address owner = holderOf[id];
        delete holderOf[id];
        emit Transfer(msg.sender, owner, address(0), id, 1);
    }
}
