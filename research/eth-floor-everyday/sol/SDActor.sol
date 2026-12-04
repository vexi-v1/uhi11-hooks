// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IUnlockCallback} from "v4-core/src/interfaces/callback/IUnlockCallback.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolId, PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TransientStateLibrary} from "v4-core/src/libraries/TransientStateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {ModifyLiquidityParams, SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {LiquidityAmounts} from "v4-periphery/src/libraries/LiquidityAmounts.sol";

interface IERC20Min {
    function transfer(address to, uint256 amount) external returns (bool);
    function balanceOf(address a) external view returns (uint256);
}

/// @notice Replay helper, copied unchanged in logic from research/stock-floor-second-driver/sol/SDActor.sol for research/eth-floor-everyday. One contract type plays
///         the trader (price replay across three pools), the background LP and the plain LP. It holds its
///         own tokens and settles every PoolManager delta itself, so its token balance changes are exactly
///         the pool's deltas.
contract SDActor is IUnlockCallback {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;
    using TransientStateLibrary for IPoolManager;

    IPoolManager public immutable manager;
    address public immutable owner;

    // Replay counters, cumulative over the actor's life.
    uint256 public swapsReplayed; // price targets that moved at least one pool
    uint256 public mismatchAB; // targets where hook A's and twin B's BalanceDelta differ
    uint256 public mismatchAP; // targets where hook A's and the plain pool's BalanceDelta differ
    uint256 public firstMismatchAP; // 1-based index of the first A-vs-plain mismatch (0 = none)
    uint256 public offTarget; // targets after which some pool's price is not exactly the target

    uint8 private constant OP_REPLAY = 1;
    uint8 private constant OP_MODIFY = 2;

    constructor(IPoolManager m) {
        manager = m;
        owner = msg.sender;
    }

    function replay(PoolKey[3] calldata keys, uint160[] calldata targets) external {
        require(msg.sender == owner, "owner");
        manager.unlock(abi.encode(OP_REPLAY, abi.encode(keys, targets)));
    }

    function modify(PoolKey calldata key, int24 lo, int24 hi, int256 liquidityDelta) external {
        require(msg.sender == owner, "owner");
        manager.unlock(abi.encode(OP_MODIFY, abi.encode(key, lo, hi, liquidityDelta)));
    }

    function unlockCallback(bytes calldata data) external returns (bytes memory) {
        require(msg.sender == address(manager), "pm");
        (uint8 op, bytes memory inner) = abi.decode(data, (uint8, bytes));
        if (op == OP_REPLAY) {
            (PoolKey[3] memory keys, uint160[] memory targets) = abi.decode(inner, (PoolKey[3], uint160[]));
            _replay(keys, targets);
            _settleAll(keys[0].currency0, keys[0].currency1);
        } else {
            (PoolKey memory key, int24 lo, int24 hi, int256 liq) = abi.decode(inner, (PoolKey, int24, int24, int256));
            manager.modifyLiquidity(key, ModifyLiquidityParams(lo, hi, liq, bytes32(0)), "");
            _settleAll(key.currency0, key.currency1);
        }
        return "";
    }

    function _replay(PoolKey[3] memory keys, uint160[] memory targets) internal {
        uint256 n = targets.length;
        for (uint256 i; i < n; ++i) {
            uint160 t = targets[i];
            int256[3] memory d;
            bool moved;
            for (uint256 k; k < 3; ++k) {
                (uint160 p,,,) = manager.getSlot0(keys[k].toId());
                if (p == t) continue;
                moved = true;
                bool zeroForOne = t < p;
                BalanceDelta bd = manager.swap(keys[k], SwapParams(zeroForOne, -int256(1 << 120), t), "");
                d[k] = BalanceDelta.unwrap(bd);
                (uint160 q,,,) = manager.getSlot0(keys[k].toId());
                if (q != t) ++offTarget;
            }
            if (moved) {
                ++swapsReplayed;
                if (d[0] != d[1]) ++mismatchAB;
                if (d[0] != d[2]) {
                    ++mismatchAP;
                    if (firstMismatchAP == 0) firstMismatchAP = swapsReplayed;
                }
            }
        }
    }

    function _settleAll(Currency c0, Currency c1) internal {
        _settle(c0, manager.currencyDelta(address(this), c0));
        _settle(c1, manager.currencyDelta(address(this), c1));
    }

    function _settle(Currency c, int256 delta) internal {
        if (delta < 0) {
            manager.sync(c);
            IERC20Min(Currency.unwrap(c)).transfer(address(manager), uint256(-delta));
            manager.settle();
        } else if (delta > 0) {
            manager.take(c, address(this), uint256(delta));
        }
    }

    /// @notice The largest liquidity whose single-sided range amount is at most `amount` of the base.
    function liquidityFor(int24 lo, int24 hi, uint256 amount, bool baseIsCurrency0) external pure returns (uint128) {
        uint160 sL = TickMath.getSqrtPriceAtTick(lo);
        uint160 sU = TickMath.getSqrtPriceAtTick(hi);
        return baseIsCurrency0
            ? LiquidityAmounts.getLiquidityForAmount0(sL, sU, amount)
            : LiquidityAmounts.getLiquidityForAmount1(sL, sU, amount);
    }
}
