// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

interface IQuote {
    function approve(address target, uint256 amount) external returns (bool);
}

interface IRangeCall {
    function exerciseWithMinBase(
        uint256 series,
        uint128 requested,
        uint128 minimumBase,
        uint256 minimumCash,
        uint256 maximumStrike,
        bytes calldata data
    ) external returns (uint256 bought, uint256 paid, uint256 claim);
}

interface ISpot {
    struct Key {
        address currency0;
        address currency1;
        uint24 fee;
        int24 tickSpacing;
        address hooks;
    }

    struct Swap {
        bool zeroForOne;
        int256 amountSpecified;
        uint160 sqrtPriceLimitX96;
    }

    struct Settings {
        bool takeClaims;
        bool settleUsingBurn;
    }

    function swap(Key calldata key, Swap calldata params, Settings calldata cfg, bytes calldata data)
        external
        payable
        returns (int256 delta);
}

/// @notice Local fixture for series 1 and one preconfigured hookless pool. Two fixed spending permissions.
contract HolderDecision {
    address immutable owner;
    address immutable base;
    IQuote immutable quote;
    IRangeCall immutable hook;
    ISpot immutable router;
    uint128 constant AMOUNT = 100 ether;
    uint160 constant MAX_SQRT_PRICE_MINUS_ONE = 1461446703485210103287273052203988822378723970341;

    constructor(address base_, IQuote quote_, IRangeCall hook_, ISpot router_) {
        owner = msg.sender;
        base = base_;
        quote = quote_;
        hook = hook_;
        router = router_;
    }

    modifier onlyOwner() {
        require(msg.sender == owner);
        _;
    }

    function approveHook() external onlyOwner {
        require(quote.approve(address(hook), type(uint256).max));
    }

    function approveRouter() external onlyOwner {
        require(quote.approve(address(router), type(uint256).max));
    }

    function exercise(bool physical, uint256 minClaim, uint256 maxQuote) external onlyOwner {
        if (physical) {
            hook.exerciseWithMinBase(1, AMOUNT, AMOUNT, minClaim, maxQuote, "");
        } else {
            hook.exerciseWithMinBase(1, 0, 0, minClaim, 0, "");
            int256 delta = router.swap(
                ISpot.Key(base, address(quote), 500, 10, address(0)),
                ISpot.Swap(false, int256(uint256(AMOUNT)), MAX_SQRT_PRICE_MINUS_ONE),
                ISpot.Settings(false, false),
                ""
            );
            int128 output = int128(delta >> 128);
            int128 input = int128(delta);
            require(output == int128(AMOUNT) && input < 0 && uint256(-int256(input)) <= maxQuote);
        }
    }
}
