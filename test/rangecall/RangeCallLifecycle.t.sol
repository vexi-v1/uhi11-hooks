// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {console2} from "forge-std/console2.sol";
import {RangeCallFixture} from "./RangeCallFixture.sol";
import {RangeCallMockBuyer, RangeCallLaggingTrader} from "./RangeCallMocks.sol";
import {IRangeCall} from "../../src/rangecall/IRangeCall.sol";
import {RangeCallHook} from "../../src/rangecall/RangeCallHook.sol";
import {RangeCallExerciseLens} from "../../src/rangecall/RangeCallExerciseLens.sol";
import {RangeCallHookHarness} from "./RangeCallHookHarness.sol";

import {Hooks} from "v4-core/src/libraries/Hooks.sol";
import {PoolKey} from "v4-core/src/types/PoolKey.sol";
import {PoolIdLibrary} from "v4-core/src/types/PoolId.sol";

import {Currency} from "v4-core/src/types/Currency.sol";
import {TickMath} from "v4-core/src/libraries/TickMath.sol";
import {MockERC20} from "solmate/src/test/utils/mocks/MockERC20.sol";

/// @notice C1 (the whole life cycle through `IRangeCall` only) and U10 (known limit 7, measured).
abstract contract RangeCallLifecycleTest is RangeCallFixture {
    using PoolIdLibrary for PoolKey;

    IRangeCall internal rc;
    /// @dev Receipts come from the lens: the hook exposes only its raw series slots.
    RangeCallExerciseLens internal lens;
    address internal bidder = makeAddr("bidder");
    address internal holder2 = makeAddr("holder2");

    function setUp() public virtual override {
        super.setUp();
        rc = IRangeCall(address(hook));
        lens = new RangeCallExerciseLens();
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
    }

    function _openVia(int24 strikeDoc, int24 capDoc) internal returns (uint256 sid, uint40 s, uint40 x) {
        (int24 lo, int24 hi) = _range(strikeDoc, capDoc);
        uint40 e;
        (s, e, x) = _schedule();
        vm.prank(curator);
        sid = rc.openSeries(lo, hi, s, e, x, RESERVE_BPS, MAX_BASE);
    }

    function _depositVia(address lp, uint256 sid, uint256 tokens) internal {
        IRangeCall.Receipt memory r = lens.receipt(rc, sid);
        _prepareLp(lp);
        vm.prank(lp);
        rc.deposit(sid, _liquidityFor(r.tickLower, r.tickUpper, tokens), type(uint256).max);
    }

    function _bidVia(uint256 sid, address to) internal returns (uint256) {
        _prepareBidder(bidder);
        vm.prank(bidder);
        return rc.bid(sid, type(uint256).max, to);
    }

    /// C1 (all): open, two deposits, bid, premium claim, swaps, an exercise through the callback by a
    /// zero-balance holder contract that sells into the pool, redemption; a second series knocked out and
    /// claimed; a third lapsed and closed. Everything through `IRangeCall`; the hook ends holding only dust.
    function test_C1_lifecycle_throughTheInterfaceOnly() public {
        vm.recordLogs();
        // Series 1 (exercised through the callback) and series 2 (knocked out later), opened together.
        (uint256 s1, uint40 st1,) = _openVia(STRIKE, CAP);
        _depositVia(lpA, s1, 700e18);
        _depositVia(lpB, s1, 300e18);
        RangeCallMockBuyer buyer = new RangeCallMockBuyer(rc, manager, b0);
        (uint256 s2,,) = _openVia(300, 800);
        _depositVia(lpC, s2, 1200e18);
        vm.warp(st1 + 20 minutes);
        uint256 premiums = _bidVia(s1, address(buyer)) + _bidVia(s2, holder2);
        assertEq(rc.balanceOf(address(buyer), s1), 1);
        vm.prank(lpA);
        assertGt(rc.claimPremium(s1), 0, "premium share");

        _swapToDocTick(450);
        _swapToDocTick(380);
        _swapToDocTick(420);
        _exerciseThroughCallback(buyer, s1);

        // Series 2: knocked out and claimed.
        _swapToDocTick(900);
        assertEq(uint8(rc.phase(s2)), uint8(IRangeCall.Phase.KnockedOut));
        uint256 owed = lens.receipt(rc, s2).claimFunded;
        vm.prank(holder2);
        assertEq(rc.claim(s2), owed);
        vm.prank(lpC);
        rc.redeem(s2);

        // Series 3: sold, lapsed, closed.
        (uint256 s3, uint40 st3, uint40 x3) = _openVia(1000, 1500);
        _depositVia(lpD, s3, 1000e18);
        vm.warp(st3 + 30 minutes);
        premiums += _bidVia(s3, holder2);
        vm.warp(x3);
        assertEq(uint8(rc.phase(s3)), uint8(IRangeCall.Phase.Lapsed));
        rc.close(s3);
        vm.prank(lpD);
        rc.redeem(s3);

        _assertRecord(premiums, [s1, s2, s3]);
        assertLe(_claims(base) + _claims(quoteC), 6, "only rounding dust left in the hook");
        (uint256 a, uint256 b) = rc.activeSeries();
        assertEq(a + b, 0);
    }

    /// @dev The curator's record, rebuilt from the hook's events, against the receipts of the three series.
    function _assertRecord(uint256 premiums, uint256[3] memory ids) internal {
        Tally memory rec = _tally(address(rc), vm.getRecordedLogs());
        assertEq(rec.opened, 3);
        assertEq(rec.sold, 3);
        assertEq(rec.exercised + rec.knockedOut + rec.lapsed, 3);
        assertEq(rec.cumPremium, premiums);
        assertEq(
            rec.cumVsPlain,
            lens.receipt(rc, ids[0]).lpVsPlain + lens.receipt(rc, ids[1]).lpVsPlain + lens.receipt(rc, ids[2]).lpVsPlain,
            "record = sum of receipts"
        );
    }

    function _exerciseThroughCallback(RangeCallMockBuyer buyer, uint256 s1) internal {
        assertEq(uint8(rc.phase(s1)), uint8(IRangeCall.Phase.Live));
        (, uint256 claimNow, uint256 baseNow, uint256 strikeForAll,) = rc.quote(s1);
        (uint256 bought, uint256 paid, uint256 c) = buyer.exercise(
            s1, type(uint128).max, 0, lens.receipt(rc, s1).notionalQuote, abi.encode(RangeCallMockBuyer.Mode.SellPool, 0)
        );
        assertEq(bought, baseNow);
        assertEq(paid, strikeForAll);
        assertEq(c, claimNow);
        assertGt(_erc20(quoteC, address(buyer)), 0, "the zero-capital holder made a profit");
        assertEq(uint8(rc.phase(s1)), uint8(IRangeCall.Phase.Exercised));
        vm.prank(lpA);
        rc.redeem(s1);
        vm.prank(lpB);
        rc.redeem(s1);
    }

    /// I1 for the production contract: `RangeCallHook` itself (not the test harness) is deployed with a real
    /// CREATE2 at a mined address ending in the 0x2040 flags, which the EVM accepts only under the EIP-170 size
    /// limit; it then runs a short life through `IRangeCall`: open, deposit, bid, exercise, redeem.
    function test_I1_productionHook_create2UnderEip170_shortLife() public {
        bytes memory init = abi.encodePacked(
            type(RangeCallHook).creationCode,
            abi.encode(manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, MIN_LOT, floorBps())
        );
        bytes32 h = keccak256(init);
        bytes32 salt;
        address predicted;
        for (uint256 i; i < 200_000; ++i) {
            predicted = address(uint160(uint256(keccak256(abi.encodePacked(bytes1(0xff), address(this), bytes32(i), h)))));
            if (uint160(predicted) & Hooks.ALL_HOOK_MASK == HOOK_FLAGS) {
                salt = bytes32(i);
                break;
            }
        }
        assertEq(uint160(predicted) & Hooks.ALL_HOOK_MASK, HOOK_FLAGS, "mined");
        RangeCallHook prod = new RangeCallHook{salt: salt}(
            manager, currency0, currency1, FEE, SPACING, SQRT_PRICE_1_1, b0, curator, MIN_LOT, floorBps()
        );
        assertEq(address(prod), predicted, "deployed at the mined address");
        assertLe(address(prod).code.length, 24_576, "EIP-170");
        assertLe(address(prod).code.length, 24_476, "at least 100 B under EIP-170");

        hook = RangeCallHookHarness(address(prod)); // only its address is used below: approvals, claims
        rc = IRangeCall(address(prod));
        key = rc.poolKey();
        poolId = key.toId();
        (int24 lo, int24 hi) = _range(STRIKE, CAP);
        _addBackground(key, 20 * _liquidityFor(lo, hi, 1000e18));
        (uint256 sid, uint40 st,) = _openVia(STRIKE, CAP);
        _depositVia(lpA, sid, 1000e18);
        vm.warp(st + 30 minutes);
        uint256 premium = _bidVia(sid, bidder);
        _swapToDocTick(400);
        uint256 notional = lens.receipt(rc, sid).notionalQuote;
        vm.prank(bidder);
        (uint256 bought,, uint256 c) = rc.exercise(sid, type(uint128).max, 0, notional, "");
        assertGt(bought, 0);
        assertGt(c, 0);
        vm.prank(lpA);
        (uint256 ob, uint256 oq) = rc.redeem(sid);
        IRangeCall.Receipt memory r = lens.receipt(rc, sid);
        assertEq(ob, r.lpBase);
        assertEq(oq, r.lpQuote + premium);
        assertEq(_claims(base) + _claims(quoteC), 0, "everything paid");
    }

    /// U10 (I14, known limit 7, measured): the pool lags another market. At the reserve time the tick is 60
    /// ticks outside the range, so every bid check passes; one contract, in one transaction, bids, swaps this
    /// pool to +400 and exercises with the push-proof call. All three succeed; the LPs' receipt is negative.
    function test_I14_U10_laggingPool_bidSwapExerciseInOneTransaction() public {
        (uint256 sid, uint40 st,) = _openVia(STRIKE, CAP);
        _depositVia(lpA, sid, 1000e18);
        _swapToDocTick(140);
        vm.warp(st + 1 hours - 1);
        assertEq(uint8(rc.phase(sid)), uint8(IRangeCall.Phase.Auction), "auction, untouched");
        RangeCallLaggingTrader trader = new RangeCallLaggingTrader();
        MockERC20(Currency.unwrap(base)).mint(address(trader), 1e30);
        MockERC20(Currency.unwrap(quoteC)).mint(address(trader), 1e30);
        uint256 b0bal = _erc20(base, address(trader));
        uint256 q0bal = _erc20(quoteC, address(trader));
        uint256 premium = trader.run(rc, swapRouter, sid, !b0, TickMath.getSqrtPriceAtTick(_poolTick(400)));
        IRangeCall.Receipt memory r = lens.receipt(rc, sid);
        assertEq(uint8(r.status), uint8(IRangeCall.Status.Exercised), "bid, swap and exercise all succeeded");
        assertEq(r.premium, premium);
        assertLt(r.lpVsPlain, 0, "LPs lose against the plain range");
        int256 net = int256(_erc20(quoteC, address(trader))) - int256(q0bal)
            + int256(_valueQuote(r.closeSqrtPriceX96, _erc20(base, address(trader)) - b0bal));
        console2.log("U10 premium (quote wei):            ", premium);
        console2.log("U10 notionalQuote (quote wei):      ", r.notionalQuote);
        console2.log("U10 holder net from the right, -lpVsPlain (quote wei):");
        console2.logInt(-r.lpVsPlain);
        console2.log("U10 trader net over all legs incl. its own swap, base at the moved price (quote wei):");
        console2.logInt(net);
        console2.log("U10 lpVsPlain (quote wei):");
        console2.logInt(r.lpVsPlain);
    }
}

contract RangeCallLifecycleBase0Test is RangeCallLifecycleTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return true;
    }
}

contract RangeCallLifecycleBase1Test is RangeCallLifecycleTest {
    function _baseIsCurrency0() internal pure override returns (bool) {
        return false;
    }
}
