// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

import {FloorRangeHook} from "../../src/floorrange/FloorRangeHook.sol";
import {FloorRangeLens} from "../../src/floorrange/FloorRangeLens.sol";
import {IFloorRangeHook} from "../../src/floorrange/interfaces/IFloorRangeHook.sol";
import {PoolManager} from "v4-core/src/PoolManager.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {IHooks} from "v4-core/src/interfaces/IHooks.sol";
import {PoolSwapTest} from "v4-core/src/test/PoolSwapTest.sol";
import {PoolModifyLiquidityTest} from "v4-core/src/test/PoolModifyLiquidityTest.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";
import {SwapParams} from "v4-core/src/types/PoolOperation.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice Local demonstration driver and comparison assertions. The three participant wallets transact directly.
contract FloorRangeComparison {
    using StateLibrary for IPoolManager;

    uint128 public constant SHARES = 1000e18;
    // floor(sqrt(0.75) * 2**96), with base as currency0 and equal token decimals.
    uint160 public constant FINAL_SQRT = 68613601432514898801242805944;
    FloorRangeHook public immutable hook;
    PoolSwapTest public immutable router;
    PoolModifyLiquidityTest public immutable plainRouter;
    FloorRangeLens public immutable lens;
    address public immutable lp;
    address public immutable plainLp;
    address public immutable underwriter;
    uint256 private startBase;
    uint256 private startQuote;
    uint256 private uwBase;
    uint256 private uwQuote;
    FloorRangeLens.ExerciseReceipt private preview;
    bool public captured;
    bool public verified;
    uint256 public saleQuoteOut;

    constructor(
        FloorRangeHook h,
        PoolSwapTest swaps,
        PoolModifyLiquidityTest liquidity,
        FloorRangeLens l,
        address protectedWallet,
        address plainWallet,
        address writer
    ) {
        require(block.chainid == 31337 && h.baseIsCurrency0(), "local base0 demo");
        hook = h;
        router = swaps;
        plainRouter = liquidity;
        lens = l;
        lp = protectedWallet;
        plainLp = plainWallet;
        underwriter = writer;
        token0().approve(address(swaps), type(uint256).max);
        token1().approve(address(swaps), type(uint256).max);
    }

    function token0() internal view returns (MockERC20) {
        return MockERC20(Currency.unwrap(hook.currency0()));
    }

    function token1() internal view returns (MockERC20) {
        return MockERC20(Currency.unwrap(hook.currency1()));
    }

    function plainKey() internal view returns (PoolKey memory key) {
        key = hook.poolKey();
        key.hooks = IHooks(address(0));
    }

    function moveBoth(uint160 target) private {
        PoolKey memory protected = hook.poolKey();
        PoolKey memory plain = plainKey();
        IPoolManager manager = hook.poolManager();
        (uint160 beforePrice,,,) = manager.getSlot0(protected.toId());
        SwapParams memory params = SwapParams(target < beforePrice, -int256(1e25), target);
        PoolSwapTest.TestSettings memory settings = PoolSwapTest.TestSettings(false, false);
        BalanceDelta protectedDelta = router.swap(protected, params, settings, "");
        BalanceDelta plainDelta = router.swap(plain, params, settings, "");
        (uint160 protectedPrice,,,) = manager.getSlot0(protected.toId());
        (uint160 plainPrice,,,) = manager.getSlot0(plain.toId());
        require(protectedPrice == target && plainPrice == target, "price path mismatch");
        require(BalanceDelta.unwrap(protectedDelta) == BalanceDelta.unwrap(plainDelta), "different swap cashflows");
    }

    function tradeAndSnapshot() external {
        require(!captured && hook.phaseOf(1) == IFloorRangeHook.Phase.Live, "live term");
        require(hook.lpAccount(1, lp).shares == SHARES, "protected shares");
        IFloorRangeHook.TermRecord memory record = hook.termRecord(1);
        require(record.underwriter == underwriter && record.sharePips == 265_000, "auction outcome");
        (uint128 plainShares,,) =
            hook.poolManager().getPositionInfo(plainKey().toId(), address(plainRouter), -840, 840, 0);
        require(plainShares == SHARES, "plain shares");
        startBase = token0().balanceOf(lp);
        startQuote = token1().balanceOf(lp);
        require(
            token0().balanceOf(plainLp) == startBase && token1().balanceOf(plainLp) == startQuote, "deposits differ"
        );
        uwBase = token0().balanceOf(underwriter);
        uwQuote = token1().balanceOf(underwriter);
        moveBoth(TickMath.getSqrtPriceAtTick(300));
        moveBoth(TickMath.getSqrtPriceAtTick(-300));
        moveBoth(FINAL_SQRT);
        preview = lens.previewExercise(hook, 1, lp, SHARES);
        captured = true;
    }

    /// @notice Check observed balances before the underwriter claims. Both LP receipts include the fees actually paid.
    function verifyExits() external {
        require(captured && !verified, "snapshot first");
        IFloorRangeHook.TermRecord memory r = hook.termRecord(1);
        require(r.floorReached && r.sharesExercised == SHARES, "exercise missing");
        require(r.escrowPaid == preview.quoteFromEscrow && r.baseBought == preview.baseDelivered, "escrow mismatch");
        require(r.feesEarned0 > 0 && r.feesEarned1 > 0, "untraded pool");
        uint256 coveredBase = token0().balanceOf(lp) - startBase;
        uint256 coveredQuote = token1().balanceOf(lp) - startQuote;
        uint256 plainBase = token0().balanceOf(plainLp) - startBase;
        uint256 plainQuote = token1().balanceOf(plainLp) - startQuote;
        require(
            coveredBase == preview.baseFees && coveredQuote == preview.quoteFromEscrow + preview.quoteFees
                && preview.quotePrincipal == 0,
            "wallet differs from quote"
        );
        require(plainBase == r.baseBought + r.feesEarned0 && plainQuote == r.feesEarned1, "plain exit incl fees");
        require(coveredQuote + coveredBase * 3 / 4 > plainQuote + plainBase * 3 / 4, "downside comparison");
        require(
            token0().balanceOf(underwriter) == uwBase && token1().balanceOf(underwriter) == uwQuote,
            "deferred writer claim"
        );
        verified = true;
    }

    /// @notice Booked amounts at the checkpoint. The underwriter receives them on its later claim.
    function writerAmounts() external view returns (uint256 baseBought, uint256 baseFee, uint256 quoteFee, uint256 remainingEscrow) {
        IFloorRangeHook.Term memory t = hook.getTerm(1);
        return (t.baseBought, t.feesPaid0, t.feesPaid1, t.escrowTotal - t.escrowPaid - t.escrowReleased);
    }

    /// @notice After both LPs exit, sell one BASE into each pool at the closing market and record net quote received.
    function sellOneBaseInEachPool() external {
        require(verified && saleQuoteOut == 0 && hook.getTerm(1).underwriterClaimed, "settle first");
        IPoolManager manager = hook.poolManager();
        PoolKey memory protected = hook.poolKey();
        PoolKey memory plain = plainKey();
        (uint160 protectedPrice,,,) = manager.getSlot0(protected.toId());
        (uint160 plainPrice,,,) = manager.getSlot0(plain.toId());
        require(protectedPrice == FINAL_SQRT && plainPrice == FINAL_SQRT, "wrong starting mark");
        require(manager.getLiquidity(protected.toId()) == 10 * SHARES, "wrong active background");
        require(manager.getLiquidity(plain.toId()) == 10 * SHARES, "different background");

        uint256 baseBefore = token0().balanceOf(address(this));
        uint256 quoteBefore = token1().balanceOf(address(this));
        SwapParams memory sale = SwapParams(true, -1e18, TickMath.MIN_SQRT_PRICE + 1);
        PoolSwapTest.TestSettings memory settings = PoolSwapTest.TestSettings(false, false);
        BalanceDelta result = router.swap(protected, sale, settings, "");
        BalanceDelta twin = router.swap(plain, sale, settings, "");
        require(result.amount0() == -1e18 && result.amount1() > 0, "incomplete sale");
        require(BalanceDelta.unwrap(result) == BalanceDelta.unwrap(twin), "different execution");
        saleQuoteOut = uint128(result.amount1());
        require(baseBefore - token0().balanceOf(address(this)) == 2e18, "base balance");
        require(token1().balanceOf(address(this)) - quoteBefore == 2 * saleQuoteOut, "quote balance");
    }

    function verifyWriterClaim() external view returns (bool) {
        IFloorRangeHook.Term memory t = hook.getTerm(1);
        require(verified && t.underwriterClaimed, "writer claim missing");
        require(token0().balanceOf(underwriter) - uwBase == t.baseBought + t.feesPaid0, "writer base");
        require(
            token1().balanceOf(underwriter) - uwQuote == t.escrowTotal - t.escrowPaid - t.escrowReleased + t.feesPaid1,
            "writer quote"
        );
        return true;
    }
}
