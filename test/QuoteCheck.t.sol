// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {V4Quoter} from "v4-periphery/src/lens/V4Quoter.sol";
import {IV4Quoter} from "v4-periphery/src/interfaces/IV4Quoter.sol";
import {RangeCallSoldFixture} from "./rangecall/RangeCallSoldFixture.sol";
import {FloorRangeFixture} from "./floorrange/FloorRangeFixture.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {IPoolManager} from "v4-core/src/interfaces/IPoolManager.sol";

abstract contract QuoteCheck {
    function _checkQuotes(PoolKey memory poolKey, IPoolManager poolManager) internal {
        V4Quoter quoter = new V4Quoter(poolManager);
        for (uint256 i; i < 2; ++i) {
            IV4Quoter.QuoteExactSingleParams memory params = IV4Quoter.QuoteExactSingleParams(poolKey, i == 0, 1e15, "");
            (uint256 outAmount,) = quoter.quoteExactInputSingle(params);
            require(outAmount > 0, "no output");
            (uint256 inAmount,) = quoter.quoteExactOutputSingle(params);
            require(inAmount > 0, "no input");
        }
    }
}

contract RangeCallQuoteCheck is RangeCallSoldFixture, QuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function test_officialQuoter() public {
        _checkQuotes(key, manager);
    }
}

contract FloorRangeQuoteCheck is FloorRangeFixture, QuoteCheck {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }

    function test_officialQuoter() public {
        _liveTerm(1e23, 1e23);
        _checkQuotes(key, manager);
    }
}
