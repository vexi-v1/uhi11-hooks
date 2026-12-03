# Compare a RangeCall holder's two exercise choices

For an ordinary wallet that already owns a live right, compare the cost of receiving an **exact** quantity of BASE. Physical exercise delivers BASE and nets the cash claim against the strike. The other route consumes the right with a cash-only exercise and uses an independent, ordinary Uniswap v4 pool to buy the same BASE. A positive `physicalSavingRaw` means physical delivery costs less QUOTE. A negative net cost means the holder receives QUOTE as well as BASE.

## Use a wallet and a block

Requires Python 3.9+, Foundry's `cast`, an existing RangeCallExerciseLens deployment and an HTTP(S) RPC supporting EIP-1898 hash-pinned reads. No key is required. Run from the repository root. Set `UHI_READ_RPC` to your read endpoint and the three address variables and series ID to the deployment you want to inspect.

```sh
python3 tools/rangecall-holder/compare.py \
  --holder "$HOLDER" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --block latest --base 0.08 --spot-fee 500 --spot-spacing 10 --human
```

Drop `--human` for JSON. The series ID and fields ending in `Raw` are decimal strings so wallets can read every token atom exactly. Use `--base-raw` to specify the smallest token units directly. Token decimals are optional ERC-20 metadata. When missing, JSON reports `null` and the wallet summary labels the amount in raw token units. A decimal `--base` request requires BASE decimals. Pass the reported block hash to reproduce the exact observation. Every contract and bytecode read uses that hash with `requireCanonical: true`, and the tool rechecks the canonical block before returning. Use `--chain-id` to require an expected network. For a holder address with code, the output flags that its wallet's own authorization and execution path need separate verification.

On Ethereum the tool uses the canonical PoolManager and V4Quoter. Elsewhere, pass the trusted official `--quoter` deployment for that network. It must report the same immutable PoolManager as the hook. The ordinary PoolKey always uses the hook's two sorted currencies and a zero hook address. Fee and spacing default to the series pool's values. Specify the fee and spacing of the independent ordinary pool you want to compare. Pass its expected bytes32 ID with `--spot-pool-id` to reject a mismatched pair, fee or spacing. The cash-only exercise can remove liquidity from the hooked pool, so its pre-exercise depth cannot price this second route. [Ethereum deployments](https://developers.uniswap.org/docs/protocols/v4/deployments)

## Read the decision

| Output | What the tool checked |
| --- | --- |
| `physical.status = simulated` | The wallet owns one right, the series is Live and the full requested amount is available. The tool asks the exercise lens for zero-tolerance calldata, validates its recipient, selector, series, exact minimum delivery, minimum claim, maximum strike and empty callback, then simulates the call from the holder. Returned amounts match the lens. The JSON includes `from`, `to`, zero `value` and `data` for wallet review. |
| `cashPlusSpot.status = conditional` | The same holder's zero-base exercise simulated successfully. The official Quoter supplied a full single-hop exact-output quote in the correct direction on the ordinary pool. The wallet's QUOTE balance plus the cash claim covers the quoted spot payment. |
| `unavailable` | The route failed a prerequisite or reverted. The output preserves the other route when only one is unavailable. The tool compares costs only when both routes cover the entire request and consume the right. |

The alternate route remains conditional on the wallet's spot router, its allowance or Permit2 authorization, and the price when its second transaction is included. The simulator sends no transactions and supplies no spot swap calldata. Quote and transfer amounts assume the standard ERC-20 behavior supported by RangeCall. The premium is already paid. Comparison amounts exclude gas. The Quoter's internal gas estimate omits wallet settlement and transaction overhead, so the tool does not use it as a buyer fee.

With zero claim a standalone spot buy can still leave the right in the wallet. Cash-only exercise itself would revert. With insufficient remaining inventory a partial exercise cannot satisfy the exact BASE request. In both cases the tool explains the affected route and suppresses the two-route price comparison.

### When a swap has reached the cap

A cap-crossing swap closes the range and funds the holder's QUOTE payout. Physical delivery ends. The tool reads the unpaid amount from the series receipt, simulates `claim(uint256)` from the current holder and quotes an ordinary exact-output swap. The JSON supplies `cashAction`, `cashClaimRaw` and the exact `cashTransaction` even if the spot pool cannot fill the order. The fixed claim remains collectible past the original expiry. A series that lapsed without crossing the cap has no such claim. [Claim and closure](../../src/rangecall/RangeCallHook.sol)

In the cap-crossing local check, an existing holder collects **30.312600414292586395 QUOTE** and spends **108.236620270543036335 QUOTE** to buy 100 BASE on ordinary v4. The net wallet cost is **77.924019856250449940 QUOTE** before gas. The guarded physical purchase is unavailable. Both token orders reproduce the wallet changes.

## Check the result

From a checkout with the pinned submodules and Foundry installed:

```sh
git submodule update --init --recursive
python3 tools/rangecall-holder/check.py
```

The check creates two disposable local Anvil chains using the pinned PoolManager and official V4Quoter bytecode. It places BASE on each side in turn, runs the CLI through HTTP, and executes the returned guarded call and the separate cash-plus-spot route from the same decision parent using local accounts. For the demo's **100 BASE**, both orders produce **97.166638633220006748 QUOTE** for physical delivery and **99.257960590660966169 QUOTE** for cash-only plus spot, a **2.091321957440959421 QUOTE** difference before gas. It also tests short inventory, zero claim, wallet authorization and historical reads. [Local integration check](check.py)

At the November 15 fork's exercise parent the same tool quoted **146.364069 USDC** for physical delivery of **0.083471330007296973 WETH** and **148.804559 USDC** for cash-only plus twin spot. The separately mined routes produced those exact debits. The closing mark and existing Ethereum contracts are historical. The RangeCall series, ordinary twin, wallet, and signed transactions are local to the fork. [Fork setup and receipts](../../research/rangecall-fork/README.md)
