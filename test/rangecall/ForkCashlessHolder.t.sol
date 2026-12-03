// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {ForkCashlessHolder} from "./ForkCashlessHolder.sol";
import {RangeCallSoldFixture} from "./RangeCallSoldFixture.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";
import {StateLibrary} from "v4-core/src/libraries/StateLibrary.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";
import {ModifyLiquidityParams} from "v4-core/src/types/PoolOperation.sol";
import {Currency} from "v4-core/src/types/Currency.sol";
import {IV4Quoter} from "v4-periphery/src/interfaces/IV4Quoter.sol";
import {V4Quoter} from "v4-periphery/src/lens/V4Quoter.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

contract CashlessTestWallet {
    address private immutable controller = msg.sender;

    function exit(ForkCashlessHolder actor, uint256 id, uint128 base, uint256 claim, uint256 strike, uint256 minimum)
        external
    {
        require(msg.sender == controller);
        actor.exit(id, base, claim, strike, minimum);
    }
}

abstract contract ForkCashlessHolderTest is RangeCallSoldFixture {
    using PoolIdLibrary for PoolKey;
    using StateLibrary for IPoolManager;

    CashlessTestWallet private wallet;
    ForkCashlessHolder private actor;
    PoolKey private ordinary;
    uint128 private quantity;
    uint256 private claim;
    uint256 private strike;
    uint256 private net;

    function setUp() public override {
        super.setUp();
        wallet = new CashlessTestWallet();
        actor = new ForkCashlessHolder(address(wallet), hook);
        vm.prank(holder);
        hook.transfer(address(actor), id, 1);

        ordinary = _twinKey();
        manager.initialize(ordinary, SQRT_PRICE_1_1);
        _addBackground(ordinary, 20 * liq);
        modifyLiquidityRouter.modifyLiquidity(
            ordinary, ModifyLiquidityParams(lo, hi, int256(uint256(liq)), bytes32(id)), ""
        );
        _toInside(400);
        _swapToPrice(ordinary, _sqrtPrice());

        uint256 available;
        (, claim, available, strike,) = hook.quote(id);
        quantity = uint128(available);
        assertEq(quantity, available);
        assertGt(strike, claim);
        (uint256 proceeds,) =
            new V4Quoter(manager).quoteExactInputSingle(IV4Quoter.QuoteExactSingleParams(ordinary, b0, quantity, ""));
        net = proceeds - (strike - claim);
        assertGt(net, 0);
    }

    function _checkBalances(uint256 walletQuote, uint256 actorBase, uint256 actorQuote) private view {
        assertEq(_erc20(base, address(wallet)), 0);
        assertEq(_erc20(quoteC, address(wallet)), walletQuote);
        assertEq(_erc20(base, address(actor)), actorBase);
        assertEq(_erc20(quoteC, address(actor)), actorQuote);
        assertEq(MockERC20(Currency.unwrap(quoteC)).allowance(address(actor), address(hook)), 0);
    }

    function test_zeroTokenExitPaysTheQuotedNetToTheWallet() public {
        _checkBalances(0, 0, 0);
        Ex memory expected = _expectExercise(id, quantity);
        wallet.exit(actor, id, quantity, claim, strike, net);
        _checkBalances(net, 0, 0);
        assertEq(hook.balanceOf(address(actor), id), 0);
        _assertExercised(id, expected);
        _assertCustody(id);
    }

    function test_oneAtomHigherMinimumRollsBackAndTheOwnerCanRetry() public {
        (uint160 priceBefore,,,) = manager.getSlot0(ordinary.toId());
        vm.expectRevert(abi.encodeWithSelector(ForkCashlessHolder.MinimumNetQuote.selector, net + 1, net));
        wallet.exit(actor, id, quantity, claim, strike, net + 1);

        (uint160 priceAfter,,,) = manager.getSlot0(ordinary.toId());
        assertEq(priceAfter, priceBefore);
        assertEq(_sqrtPrice(), priceBefore);
        assertEq(_positionLiquidity(id), liq);
        assertEq(_phaseOf(id), uint8(IRangeCall.Phase.Live));
        assertEq(hook.balanceOf(address(actor), id), 1);
        _checkBalances(0, 0, 0);
        wallet.exit(actor, id, quantity, claim, strike, net);
        _checkBalances(net, 0, 0);
    }

    function test_onlyOwnerExitsAndPreservesUnrelatedTokens() public {
        MockERC20(Currency.unwrap(base)).mint(address(actor), 7);
        MockERC20(Currency.unwrap(quoteC)).mint(address(actor), 11);
        MockERC20(Currency.unwrap(quoteC)).mint(address(wallet), 13);
        vm.prank(stranger);
        vm.expectRevert();
        actor.exit(id, quantity, claim, strike, net);
        assertEq(hook.balanceOf(address(actor), id), 1);
        _checkBalances(13, 7, 11);

        wallet.exit(actor, id, quantity, claim, strike, net);
        _checkBalances(13 + net, 7, 11);
    }
}

contract ForkCashlessHolderBase0Test is ForkCashlessHolderTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract ForkCashlessHolderBase1Test is ForkCashlessHolderTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
