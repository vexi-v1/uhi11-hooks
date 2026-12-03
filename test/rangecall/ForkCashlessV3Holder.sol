// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {ForkCashlessHolder, RangeCallHook, Currency, IERC20Minimal} from "./ForkCashlessHolder.sol";

interface IFixtureV3Router {
    struct Sale {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountIn;
        uint256 amountOutMinimum;
        uint160 sqrtPriceLimitX96;
    }
    function exactInputSingle(Sale calldata params) external payable returns (uint256);
}

/// @notice Private-fork counterpart using the historical v3 0.01% WETH/USDC sale market.
contract ForkCashlessV3Holder is ForkCashlessHolder {
    IFixtureV3Router constant ROUTER = IFixtureV3Router(0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45);

    constructor(address solver, RangeCallHook seriesHook) ForkCashlessHolder(solver, seriesHook) {}

    function onExercise(uint256 id, uint256 amount, uint256 owed, uint256, bytes calldata data)
        external override
    {
        require(msg.sender == address(hook) && abi.decode(data, (uint256)) == id && amount != 0);
        address tokenIn = Currency.unwrap(base);
        address tokenOut = Currency.unwrap(quote);
        require(IERC20Minimal(tokenIn).approve(address(ROUTER), amount));
        uint256 received = ROUTER.exactInputSingle(
            IFixtureV3Router.Sale(tokenIn, tokenOut, 100, address(this), amount, owed, 0)
        );
        if (owed != 0) require(IERC20Minimal(tokenOut).approve(address(hook), owed));
        emit Sale(amount, received, owed);
    }
}
