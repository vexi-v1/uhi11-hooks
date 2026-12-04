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
import {Position} from "v4-core/src/libraries/Position.sol";

interface IERC20Min {
    function transfer(address to, uint256 amount) external returns (bool);
    function balanceOf(address a) external view returns (uint256);
}

/// @notice Copy of research/stock-floor-second-driver/sol/SDActor.sol for research/knockout-real-liquidity.
///         Added (background and replay only): modifyMany (tick-map background), replayAmounts (each real swap by
///         its real input amount and direction, with tick drift against the real post-swap tick), and a
///         knock-out watch that snapshots feeGrowthInside of the lot range in all three pools at the latching swap.
///         Original note: second-driver helper, written for research/stock-floor-second-driver. One contract type plays
///         the trader (price replay across three pools), the background LP and the plain LP. It holds its
///         own tokens and settles every PoolManager delta itself, so its token balance changes are exactly
///         the pool's deltas.
interface IPhase {
    function phase(uint256 id) external view returns (uint8);
}

contract KRActor is IUnlockCallback {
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
    uint8 private constant OP_MANY = 3;
    uint8 private constant OP_AMOUNTS = 4;

    // Amount replay: drift (local tick - real post-swap tick) per pool, cumulative.
    uint256 public amountSwaps; // real swaps replayed by amount
    uint256 public lpOps; // real Mint/Burn segment operations applied (realLp method)
    int256[3] public lastDrift;
    uint256[3] public maxAbsDrift;
    uint256[3] public sumAbsDrift;
    uint256[3] public atPriceLimit; // swaps that ended at the TickMath bound (local liquidity exhausted)

    // Knock-out watch: hook A / twin B phase read after every replayed swap until it is KnockedOut (7).
    address public hookA;
    address public hookB;
    uint256 public idA;
    uint256 public idB;
    int24 public wLo;
    int24 public wHi;
    uint256 public koIndexA; // 1-based index of the replayed move (price target or amount swap) that latched A
    uint256 public koIndexB;
    uint256[2][3] internal koGrowth; // [pool][token] feeGrowthInside of [wLo, wHi] when A latched (B pool: when B latched)
    uint256 internal moves; // replayed moves of either kind

    constructor(IPoolManager m) {
        manager = m;
        owner = msg.sender;
    }

    function replay(PoolKey[3] calldata keys, uint160[] calldata targets) external {
        require(msg.sender == owner, "owner");
        manager.unlock(abi.encode(OP_REPLAY, abi.encode(keys, targets)));
    }

    function setWatch(address a, uint256 ia, address b, uint256 ib, int24 lo, int24 hi) external {
        require(msg.sender == owner, "owner");
        (hookA, idA, hookB, idB, wLo, wHi) = (a, ia, b, ib, lo, hi);
    }

    function koGrowthOf(uint256 k) external view returns (uint256, uint256) {
        return (koGrowth[k][0], koGrowth[k][1]);
    }

    function growthInside(PoolKey calldata key, int24 lo, int24 hi) external view returns (uint256 g0, uint256 g1) {
        return manager.getFeeGrowthInside(key.toId(), lo, hi);
    }

    function poolLiquidity(PoolKey calldata key) external view returns (uint128) {
        return manager.getLiquidity(key.toId());
    }

    function positionLiquidity(PoolKey calldata key, address o, int24 lo, int24 hi, bytes32 salt) external view returns (uint128) {
        return manager.getPositionLiquidity(key.toId(), Position.calculatePositionKey(o, lo, hi, salt));
    }

    /// @notice Storage slots of the PoolManager that background positions [lo[i], hi[i]] (owner `o`, salt 0) will touch
    ///         in a pool that has never held them: 3 TickInfo words per edge tick, the bitmap word of each edge, and
    ///         3 Position.State words per position. Only used to pre-write zeros on a FRESH local pool, so the fork
    ///         does not fetch each empty slot from the archive (speed only; the values are zero on chain).
    function freshSlots(PoolKey calldata key, int24[] calldata lo, int24[] calldata hi, address o)
        external
        pure
        returns (bytes32[] memory out)
    {
        PoolId id = key.toId();
        bytes32 bm = bytes32(uint256(StateLibrary._getPoolStateSlot(id)) + StateLibrary.TICK_BITMAP_OFFSET);
        out = new bytes32[](lo.length * 11);
        uint256 j;
        for (uint256 i; i < lo.length; ++i) {
            j = _edge(id, bm, lo[i], key.tickSpacing, out, j);
            j = _edge(id, bm, hi[i], key.tickSpacing, out, j);
            bytes32 p = StateLibrary._getPositionInfoSlot(id, Position.calculatePositionKey(o, lo[i], hi[i], bytes32(0)));
            out[j++] = p;
            out[j++] = bytes32(uint256(p) + 1);
            out[j++] = bytes32(uint256(p) + 2);
        }
    }

    function _edge(PoolId id, bytes32 bm, int24 t, int24 sp, bytes32[] memory out, uint256 j) internal pure returns (uint256) {
        bytes32 ts = StateLibrary._getTickInfoSlot(id, t);
        out[j] = ts;
        out[j + 1] = bytes32(uint256(ts) + 1);
        out[j + 2] = bytes32(uint256(ts) + 2);
        int24 c = t / sp;
        if (t < 0 && t % sp != 0) c--;
        out[j + 3] = keccak256(abi.encodePacked(int256(int16(c >> 8)), bm));
        return j + 4;
    }

    /// @notice Background positions in one unlock: one modifyLiquidity per (lo[i], hi[i], liq[i]).
    function modifyMany(PoolKey calldata key, int24[] calldata lo, int24[] calldata hi, int256[] calldata liq) external {
        require(msg.sender == owner, "owner");
        manager.unlock(abi.encode(OP_MANY, abi.encode(key, lo, hi, liq)));
    }

    /// @notice Replay real swaps by amount. packed[i]: bits 0-127 input amount, bit 128 zeroForOne,
    ///         bits 129-152 real post-swap tick + 2^23.
    function replayAmounts(PoolKey[3] calldata keys, uint256[] calldata packed) external {
        require(msg.sender == owner, "owner");
        manager.unlock(abi.encode(OP_AMOUNTS, abi.encode(keys, packed)));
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
        } else if (op == OP_MANY) {
            (PoolKey memory key, int24[] memory lo, int24[] memory hi, int256[] memory liq) =
                abi.decode(inner, (PoolKey, int24[], int24[], int256[]));
            for (uint256 i; i < lo.length; ++i) {
                manager.modifyLiquidity(key, ModifyLiquidityParams(lo[i], hi[i], liq[i], bytes32(0)), "");
            }
            _settleAll(key.currency0, key.currency1);
        } else if (op == OP_AMOUNTS) {
            (PoolKey[3] memory keys, uint256[] memory packed) = abi.decode(inner, (PoolKey[3], uint256[]));
            _replayAmounts(keys, packed);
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
                ++moves;
                _watch(keys);
                ++swapsReplayed;
                if (d[0] != d[1]) ++mismatchAB;
                if (d[0] != d[2]) {
                    ++mismatchAP;
                    if (firstMismatchAP == 0) firstMismatchAP = swapsReplayed;
                }
            }
        }
    }

    function _replayAmounts(PoolKey[3] memory keys, uint256[] memory packed) internal {
        for (uint256 i; i < packed.length; ++i) {
            uint256 p = packed[i];
            if (p >> 255 == 1) {
                _lpOp(keys, p);
                continue;
            }
            uint256 amt = p & type(uint128).max;
            bool zeroForOne = (p >> 128) & 1 == 1;
            int256 realTick = int256((p >> 129) & 0xFFFFFF) - int256(1 << 23);
            uint160 lim = zeroForOne ? TickMath.MIN_SQRT_PRICE + 1 : TickMath.MAX_SQRT_PRICE - 1;
            int256[3] memory d;
            for (uint256 k; k < 3; ++k) {
                BalanceDelta bd = manager.swap(keys[k], SwapParams(zeroForOne, -int256(amt), lim), "");
                d[k] = BalanceDelta.unwrap(bd);
                (uint160 q, int24 t,,) = manager.getSlot0(keys[k].toId());
                if (q == lim) ++atPriceLimit[k];
                int256 dr = int256(t) - realTick;
                lastDrift[k] = dr;
                uint256 a = uint256(dr < 0 ? -dr : dr);
                if (a > maxAbsDrift[k]) maxAbsDrift[k] = a;
                sumAbsDrift[k] += a;
            }
            ++amountSwaps;
            ++moves;
            _watch(keys);
            ++swapsReplayed;
            if (d[0] != d[1]) ++mismatchAB;
            if (d[0] != d[2]) {
                ++mismatchAP;
                if (firstMismatchAP == 0) firstMismatchAP = swapsReplayed;
            }
        }
    }

    /// @dev A real Mint/Burn on one elementary segment, applied to all three pools (realLp method).
    ///      bits 0-23 lo + 2^23, 24-47 hi + 2^23, 48-175 |liquidity delta|, bit 176 negative, bit 255 op flag.
    function _lpOp(PoolKey[3] memory keys, uint256 p) internal {
        int24 lo = int24(int256(p & 0xFFFFFF) - int256(1 << 23));
        int24 hi = int24(int256((p >> 24) & 0xFFFFFF) - int256(1 << 23));
        int256 d = int256((p >> 48) & type(uint128).max);
        if ((p >> 176) & 1 == 1) d = -d;
        for (uint256 k; k < 3; ++k) {
            manager.modifyLiquidity(keys[k], ModifyLiquidityParams(lo, hi, d, bytes32(0)), "");
        }
        ++lpOps;
    }

    function _watch(PoolKey[3] memory keys) internal {
        if (hookA != address(0) && koIndexA == 0 && IPhase(hookA).phase(idA) == 7) {
            koIndexA = moves;
            (koGrowth[0][0], koGrowth[0][1]) = manager.getFeeGrowthInside(keys[0].toId(), wLo, wHi);
            (koGrowth[2][0], koGrowth[2][1]) = manager.getFeeGrowthInside(keys[2].toId(), wLo, wHi);
        }
        if (hookB != address(0) && koIndexB == 0 && IPhase(hookB).phase(idB) == 7) {
            koIndexB = moves;
            (koGrowth[1][0], koGrowth[1][1]) = manager.getFeeGrowthInside(keys[1].toId(), wLo, wHi);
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
