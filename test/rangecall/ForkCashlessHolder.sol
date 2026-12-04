// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {IRangeCallCallback} from "../../src/rangecall/IRangeCallCallback.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {IERC20Minimal} from "v4-core/src/interfaces/external/IERC20Minimal.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {CurrencySettler} from "v4-core/test/utils/CurrencySettler.sol";

/// @notice Chain-31337 research actor exercising a right held for one Safe on a specific hook.
contract ForkCashlessHolder is IRangeCallCallback {
    address public immutable owner;
    IRangeCall public immutable hook;
    IPoolManager internal immutable manager;
    bool internal immutable base0;
    Currency internal immutable base;
    Currency internal immutable quote;
    PoolKey internal ordinary;

    error MinimumNetQuote(uint256 minimum, uint256 actual);

    event Sale(uint256 baseSold, uint256 quoteReceived, uint256 exerciseDebt);

    constructor(address safe, RangeCallHook seriesHook) {
        require(block.chainid == 31337 && safe.code.length != 0);
        owner = safe;
        hook = IRangeCall(address(seriesHook));
        manager = seriesHook.poolManager();
        base0 = seriesHook.baseIsCurrency0();
        PoolKey memory key = seriesHook.poolKey();
        (base, quote) = base0 ? (key.currency0, key.currency1) : (key.currency1, key.currency0);
        key.hooks = IHooks(address(0));
        ordinary = key;
    }

    function exit(uint256 id, uint128 amount, uint256 minimumClaim, uint256 maximumStrike, uint256 minimumNet)
        external
    {
        require(msg.sender == owner);
        uint256 beforeQuote = quote.balanceOfSelf();
        bytes memory callback = amount == 0 ? bytes("") : abi.encode(id);
        hook.exerciseWithMinBase(id, amount, amount, minimumClaim, maximumStrike, callback);
        uint256 net = quote.balanceOfSelf() - beforeQuote;
        if (net < minimumNet) revert MinimumNetQuote(minimumNet, net);
        if (net != 0) quote.transfer(owner, net);
    }

    function onExercise(uint256 id, uint256 amount, uint256 owed, uint256, bytes calldata data) external virtual {
        require(msg.sender == address(hook) && abi.decode(data, (uint256)) == id && amount != 0);
        BalanceDelta delta = manager.swap(
            ordinary,
            SwapParams(base0, -int256(amount), base0 ? TickMath.MIN_SQRT_PRICE + 1 : TickMath.MAX_SQRT_PRICE - 1),
            ""
        );
        (int128 paid, int128 received) = base0 ? (delta.amount0(), delta.amount1()) : (delta.amount1(), delta.amount0());
        require(int256(paid) == -int256(amount) && received > 0 && uint128(received) >= owed);
        CurrencySettler.settle(base, manager, address(this), amount, false);
        manager.take(quote, address(this), uint128(received));
        if (owed != 0) require(IERC20Minimal(Currency.unwrap(quote)).approve(address(hook), owed));
        emit Sale(amount, uint128(received), owed);
    }
}
