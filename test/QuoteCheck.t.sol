// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {V4Quoter} from "v4-periphery/src/lens/V4Quoter.sol";
import {IV4Quoter} from "v4-periphery/src/interfaces/IV4Quoter.sol";
import {RangeCallSoldFixture} from "./rangecall/RangeCallSoldFixture.sol";
import {FloorRangeFixture} from "./floorrange/FloorRangeFixture.sol";
import {HookTest} from "./common/HookTest.sol";
import {IRangeCall} from "../src/rangecall/IRangeCall.sol";
import {BalanceDelta} from "v4-core/src/types/BalanceDelta.sol";

abstract contract QuoteCheck is HookTest {
    function _checkQuotes() internal {
        V4Quoter quoter = new V4Quoter(manager);
        _checkDirection(quoter, true);
        _checkDirection(quoter, false);
    }

    function _checkDirection(V4Quoter quoter, bool zeroForOne) private {
        uint128 amount = 1e15;
        IV4Quoter.QuoteExactSingleParams memory params = IV4Quoter.QuoteExactSingleParams(key, zeroForOne, amount, "");
        (uint256 quotedOut,) = quoter.quoteExactInputSingle(params);
        BalanceDelta fill = swap(key, zeroForOne, -int256(uint256(amount)), "");
        assertGt(quotedOut, 0);
        assertEq(int256(quotedOut), int256(zeroForOne ? fill.amount1() : fill.amount0()), "exact input: output");

        (uint256 quotedIn,) = quoter.quoteExactOutputSingle(params);
        fill = swap(key, zeroForOne, int256(uint256(amount)), "");
        assertGt(quotedIn, 0);
        assertEq(int256(quotedIn), -int256(zeroForOne ? fill.amount0() : fill.amount1()), "exact output: input");
    }
}

abstract contract RangeCallQuoteCheck is RangeCallSoldFixture, QuoteCheck {
    function test_officialQuoter() public {
        _checkQuotes();
    }

    function test_officialQuoter_acrossLiveCap() public {
        bool zeroForOne = _upIsZeroForOne();
        // Measure the input required to pass the cap using the pool, then rewind to the seller's live position.
        uint256 snap = vm.snapshotState();
        BalanceDelta crossed = _swapToDocTick(CAP + 100);
        uint128 amountIn = uint128(-(zeroForOne ? crossed.amount0() : crossed.amount1()));
        assertTrue(vm.revertToState(snap));

        V4Quoter quoter = new V4Quoter(manager);
        (uint256 quotedOut,) =
            quoter.quoteExactInputSingle(IV4Quoter.QuoteExactSingleParams(key, zeroForOne, amountIn, ""));
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.Live), "quote left series live");
        BalanceDelta fill = swap(key, zeroForOne, -int256(uint256(amountIn)), "");
        assertGt(quotedOut, 0);
        assertEq(int256(quotedOut), int256(zeroForOne ? fill.amount1() : fill.amount0()), "cap crossing fill");
        assertEq(uint8(hook.phase(id)), uint8(IRangeCall.Phase.KnockedOut), "execution closed the series");
    }
}

contract RangeCallQuoteBase0 is RangeCallQuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallQuoteBase1 is RangeCallQuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}

abstract contract FloorRangeQuoteCheck is FloorRangeFixture, QuoteCheck {
    function test_officialQuoter() public {
        _liveTerm(1e23, 1e23);
        _checkQuotes();
    }
}

contract FloorRangeQuoteBase0 is FloorRangeQuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract FloorRangeQuoteBase1 is FloorRangeQuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
