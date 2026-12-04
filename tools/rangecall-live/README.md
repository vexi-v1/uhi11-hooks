# RangeCall live run

One command that takes a RangeCall series through its whole life on Robinhood Chain (4663) with the real
stock token, real USDG and the official v4 PoolManager, in a size of a few dollars.

**It has not been run on the real network.** Every result below is a rehearsal on a local Anvil fork at the
latest block. Running it for real spends real funds and is the wallet owner's decision.

## What it does

| Step | Who | Transaction |
| --- | --- | --- |
| 1 | writer | Deploy `LiveSwapper`, `RangeCallExerciseLens` and `RangeCallHook` (CREATE2, flags `0x2040`) |
| 1b | writer | Optional, `--buy-stock`: buy the stock to deposit (1.26 lots) from the real stock pool with USDG |
| 2 | writer | Approve the stock token, then `openSeries`: a range above the price, the same shape as the fork drivers (center + 200 to + 690 ticks) |
| 3 | writer | `deposit`: 0.05 stock tokens in the range, plus a quarter of that as the escrowed floor |
| 4 | buyer | `bid` at the auction start (`--lead`, 300 s after `openSeries` by default; the script waits for it) |
| 5 | buyer | One swap of USDG for stock through the whole range. The hook knocks the series out inside this swap |
| 6 | buyer | `exerciseWithMinBase`: buys the escrowed floor at the strike and is paid the cash claim, using the lens quote as limits |
| 7 | writer | `redeem` |
| 8 | both | Reset the allowances the run granted |

The hook's pool is new and holds only the writer's deposit, so step 5 does not trade against anyone else's
liquidity. The price in the real stock pool is only read, to place the range. The one exception is
`--buy-stock`: step 1b is an ordinary purchase from the real pool (0.063 stock tokens, at most 3% above the
pool price), so that a wallet holding only USDG and ETH can run everything.

After the last step the script checks eleven things (twelve with `--buy-stock`) and writes one JSON file: the hook has the `0x2040`
flags and fits EIP-170, the right was sold in the auction, the series was knocked out inside the swap and
its claim was funded there, the floor was delivered after the knock-out, the claim paid equals the claim
funded, the lens quote equals the execution, every token that left or entered our accounts is matched by a
transfer in our own transactions, the swapper and the lens hold nothing, and every transaction succeeded.

## Rehearse (spends nothing)

Needs Foundry (`forge`, `cast`, `anvil`) and Python 3. The RPC endpoint is read from the environment
variable `CHAINSTACK_RPC_4663` (set `RL_RPC_VAR` to use another name). It is never printed or written.

```
FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache forge build \
    tools/rangecall-live/sol/LiveSwapper.sol src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol
python3 tools/rangecall-live/run.py rehearse --build <scratch>/out --out <file.json>
python3 tools/rangecall-live/run.py rehearse --build <scratch>/out --out <file.json> --token SPCX
python3 tools/rangecall-live/run.py rehearse --build <scratch>/out --out <file.json> --one-account
python3 tools/rangecall-live/run.py rehearse --build <scratch>/out --out <file.json> --one-account --buy-stock
```

A rehearsal uses Anvil's default accounts, writes their token balances into the fork's storage and moves
the fork's clock instead of waiting. It takes under ten seconds.

## Rehearsal results

Five rehearsals on 2026-12-04, each on a fork of the chain's latest block. Every check passed in each.
Evidence: [`evidence/`](evidence).

| | NVDA, two accounts | NVDA, one account | SPCX, two accounts | NVDA, one account, `--buy-stock` | SPCX, two accounts, `--buy-stock` |
| --- | --- | --- | --- | --- | --- |
| Fork block | 129740303 | 129740400 | 129740493 | 129740568 | 129740647 |
| Stock is | currency1 | currency1 | currency0 | currency1 | currency0 |
| Pool price (USDG) | 144.929450 | 144.929450 | 135.355620 | 144.929450 | 135.355620 |
| Strike / cap (USDG) | 147.991197 / 155.422986 | 147.991197 / 155.422986 | 138.124609 / 145.060920 | 147.991197 / 155.422986 | 138.124609 / 145.060920 |
| Stock bought from the real pool | no | no | no | 0.063 for 9.135145 USDG | 0.063 for 8.531682 USDG |
| Writer deposits (stock) | 0.062499999999999062 | 0.062499999999999062 | 0.062499999999999335 | 0.062499999999999062 | 0.062499999999999335 |
| Premium paid in the auction (USDG) | 0.073904 | 0.073996 | 0.068978 | 0.073904 | 0.069064 |
| Knock-out swap: USDG paid for 0.05 stock | 7.586873 | 7.586873 | 7.081056 | 7.586873 | 7.081056 |
| Claim funded in that swap (USDG) | 0.183518 | 0.183518 | 0.171283 | 0.183518 | 0.171283 |
| Floor delivered after the knock-out (stock) | 0.012499999999999813 | 0.012499999999999813 | 0.012499999999999867 | 0.012499999999999813 | 0.012499999999999867 |
| Strike paid / claim received (USDG) | 1.849890 / 0.183518 | 1.849890 / 0.183518 | 1.726558 / 0.171283 | 1.849890 / 0.183518 | 1.726558 / 0.171283 |
| Writer redeems (USDG) | 9.327147 | 9.327239 | 8.705307 | 9.327147 | 8.705393 |
| Transactions / gas | 15 / 9,560,384 | 15 / 9,538,496 | 15 / 9,561,055 | 17 / 9,754,416 | 18 / 9,839,452 |

In the two-account runs the buyer ends with every stock token the writer deposited, less one wei, and the
writer ends with the buyer's USDG, less two units; that dust stays in the PoolManager. The hook, the swapper
and the lens end with nothing. In the one-account run the same address is on both sides, so its balance
changes only by that dust and by gas. With `--buy-stock` the one account ends with the 0.063 stock tokens
it bought and 9.135147 USDG less; at most it had 18.462294 USDG committed.

The writer could redeem straight after the exercise: the floor was gone, so nothing was pending and the
script did not wait for expiry.

### The live code path, in real time

A fourth rehearsal ran the `live` mode itself against a local fork that mines a block every two seconds:
the wallet options, the funding check, the real waiting and the per-transaction evidence file. The two test
accounts held exactly the minimum the funding check asks for (0.065 NVDA and 10.141401 USDG, written into
the fork's storage beforehand). It took 5 minutes 26 seconds, 15 transactions and 9,112,799 gas, and passed
all eleven checks. The evidence file marks itself as a local fork:
[`evidence/rehearsal-nvda-live-path.json`](evidence/rehearsal-nvda-live-path.json).

A run with one wallet for both roles and too little USDG stopped at the funding check, before sending
anything.

A fifth rehearsal signed the same way a real run would: two encrypted keystore files and a password file,
passed as `--keystore <file> --password-file <file>`, with `--lead 120`. It took 2 minutes 28 seconds,
9,147,157 gas, and passed all eleven checks:
[`evidence/rehearsal-nvda-keystore.json`](evidence/rehearsal-nvda-keystore.json). The keystores held test
accounts and were deleted afterwards.

A sixth rehearsal is the smallest real setup: one keystore-signed wallet, `--buy-stock --max-price 160`, and
nothing but 19.728279 USDG (exactly what the funding check asks for) and ETH. It took 2 minutes 31 seconds,
17 transactions and 9,761,199 gas, and passed all twelve checks:
[`evidence/rehearsal-nvda-keystore-buy-stock.json`](evidence/rehearsal-nvda-keystore-buy-stock.json).
`verify.py` then re-derived the run from that fork's receipts and passed 14 of 14:
[`evidence/rehearsal-nvda-keystore-buy-stock.verify.json`](evidence/rehearsal-nvda-keystore-buy-stock.verify.json).

The fourth and fifth rehearsals were made before `buyV3` and the transfer-based conservation check were
added. The transactions they send are unchanged; their files name the conservation check
`tokensConservedOverTrackedAccounts`.

## Run it for real

Not done. What it would take:

| Account | Needs | Why |
| --- | --- | --- |
| Writer | 0.065 stock tokens (about 9.4 USDG of NVDA) | 0.0625 deposited, the rest is margin |
| Buyer | 1.4 × the lot's value in USDG (about 10.1 USDG for NVDA) | 9.32 spent in the rehearsal, the rest is margin |
| Both | ETH for gas | 9.5M gas in all (9.7M with `--buy-stock`). At the chain's base fee on 2026-12-04 (0.02 gwei, no tip) that is about 0.0002 ETH. The script asks for twice that |

With `--one-account` (or with no `--buyer-signer`) one wallet holds all of it.

With `--buy-stock` the writer needs no stock. It needs 1.05 × the price of 1.26 lots in USDG instead (about
9.6 USDG for NVDA). One wallet with `--buy-stock` therefore needs about 19.7 USDG and the gas, and ends
holding the 0.063 stock tokens it bought.

Keys never pass through the script. `live` takes `cast` wallet options and `cast` signs. Use a keystore
account made with `cast wallet import`, with its password in a file outside the repository, so the fifteen
transactions do not each stop for a password:

```
python3 tools/rangecall-live/run.py live --build <scratch>/out --out <new file.json> \
    --writer-signer "--account <writer keystore> --password-file <file>" \
    --buyer-signer "--account <buyer keystore> --password-file <file>"
```

One wallet holding only USDG and ETH:

```
python3 tools/rangecall-live/run.py live --one-account --buy-stock --max-price <USDG per token> \
    --build <scratch>/out --out <new file.json> --writer-signer "--account <keystore> --password-file <file>"
```

To check a wallet without unlocking any key, give its address instead of a signer. This reads the chain
and can send nothing:

```
python3 tools/rangecall-live/run.py live --one-account --buy-stock --max-price <USDG per token> \
    --build <scratch>/out --out <unused.json> --check-address <0x address>
```

On 2026-12-04 this check was run against the real network for a funded wallet (block 129,753,501): it
needed 19.818480 USDG and 0.00044264 ETH, the wallet held more of both, the pool price was 145.5636 USDG
and neither token was paused. With `--max-price 100` it stopped before the funding check. Nothing was
sent in either case.

`--max-price` is required with `--buy-stock` on the real network. It is an absolute ceiling on what the
purchase may pay per token: the run stops before sending anything if the pool price is above it. Take it
from an independent quote of the stock, not from this pool.

On the real network the script refuses a `--private-key` or a `--mnemonic` on the command line.

Without `--yes-spend-real-funds` this only checks: the endpoint is chain 4663, the PoolManager and the
CREATE2 deployer have code, the lot is above the hook's minimum and each wallet holds enough. It then stops
with `Nothing was sent`. Adding `--yes-spend-real-funds` sends the fifteen transactions (seventeen with one wallet and `--buy-stock`). Real time is about
six minutes: five waiting for the auction to start, then one transaction after another.

`openSeries` and `deposit` must both confirm before the auction starts (`--lead`, 300 s). The bid has the
ten minutes of the auction, and the exercise has until expiry, ten minutes after the auction ends.

The evidence file is saved after every transaction, with the hook address, the series id and every
transaction sent so far. A live run never overwrites an existing file.

### If a step fails

The script stops at the first failed transaction and does not recover by itself. Nothing is stuck for longer
than the schedule: with the default lead the auction ends 15 minutes after `openSeries` and the series
expires 10 minutes after that. The series id is 1 on a fresh hook.

| Stopped | State | What to send (`cast send <hook> "<call>" 1`) |
| --- | --- | --- |
| After `openSeries`, before the deposit | Nothing deposited | Nothing. Only gas was spent |
| After the deposit, before a bid | No sale. `withdraw` is closed: it shuts 30 minutes before the auction and this schedule is shorter | Writer, after the auction ends: `close(uint256)`, then `redeem(uint256)` |
| After a bid, before the knock-out | The right is live | Writer, after expiry: `close(uint256)`, then `redeem(uint256)`. The premium stays with the writer |
| After the knock-out, before the exercise | The floor is held for the buyer until expiry | Buyer, any time: `claim(uint256)` takes the cash and gives the floor up. Writer, after expiry: `redeem(uint256)` |
| After the exercise | Settled | Writer: `redeem(uint256)` |

Allowances are reset only at the end of a full run. After a stop they stay, and only the hook and the
swapper can use them, each only for its own caller.

### Known limits of the script

- **Anyone can bid.** The auction is open. If a stranger bids first, our bid reverts, the run stops and
  the writer follows the "after a bid" row. The stranger holds the right until expiry.
- **The knock-out swap has no minimum output.** The pool is new and holds only our range, so the price is
  set by that range. If someone else added liquidity inside it before the swap, the swap budget (the cap
  value of the lot plus 1%, about 7.8 USDG for NVDA) could run out before the cap. The buyer would hold the
  stock that budget bought, at prices up to the cap, and the run would stop without a knock-out.
- **`--buy-stock` is a real purchase.** It trades against the real stock pool, pays that pool's fee and
  price impact (capped at 3% above the pool price, otherwise it reverts), and needs a v3-style pool that
  calls `uniswapV3SwapCallback`. A second read-only review covered `buyV3` with mock-pool tests: only the
  caller of `buyV3` can be made to pay, only while that call runs, and at most the stated maximum over the
  whole call. Its findings are fixed: the maximum is counted across callbacks, the output is judged by the
  caller's balance, the price ceiling is absolute (`--max-price`), and the conservation check no longer
  depends on the balances of shared contracts. The wallet ends holding the stock it bought; nothing sells it.
- **The stock pools are the Uniswap v3 pool contract.** The runtime code of the NVDA, SPCX and QQQ pools
  (22,142 bytes each) was compared on 2026-12-04 with the USDC/WETH 0.05% pool on Ethereum: byte-for-byte
  equal apart from four address constants (factory, token0, token1 and the pool's own address). Their
  factory equals Ethereum's v3 factory apart from its own address, and `getPool` on it returns these pools.
- **The tokens have issuers.** The stock tokens' implementation has `pause()` and
  `adminBurn(address,uint256)`; USDG can be paused or frozen per address. None was paused on 2026-12-04.
  A pause during a run makes the step that moves that token revert; the step can be sent again after the
  pause (see "If a step fails"). If a stock-token pause outlasts the series' expiry, the floor is not
  delivered and the buyer is left with the cash claim. `live` reads `paused()` on both tokens before it
  sends anything and stops if either is paused; it cannot see a pause that starts during the run.
- **`rehearse` passes the RPC URL to `anvil` as an argument**, so it is visible in the local process
  list while the rehearsal runs. `live` passes it only through the environment.
- **Not tested with a password prompt or a hardware wallet.** Keystore signing was rehearsed with a
  password file. Typing the password at a prompt fifteen times, or confirming on a device, was not, and
  either may not fit the `--lead` window.

## Verify a run

```
python3 tools/rangecall-live/verify.py --evidence <file.json> --build <scratch>/out --out <verify.json>
```

`verify.py` sends nothing. It takes only the transaction hashes and addresses from the evidence file, then
asks the chain: every transaction is mined, succeeded and came from the stated account; the hook address is
the CREATE2 address of this repository's build with the recorded constructor arguments, and that
transaction deployed it; the hook has the `0x2040` flags and fits EIP-170; `Sold`, `KnockedOut` (inside the
swap sent to the swapper), `Exercised` and `Redeemed` are in the receipts; the stock token's own transfer to
the buyer in the exercise equals the floor; the claim paid equals the claim funded; the series is settled
and our contracts hold no tokens. It prints whether the endpoint is a local fork.

Tested three ways: the sixth rehearsal passes 14 of 14 on its own fork; the same file with a changed salt
fails; and the same file checked against the real chain fails 10 of 14, because those transactions do not
exist there. A rehearsal cannot pass as a real run.

## What a real run would and would not show

It would show that the hook deploys on Robinhood Chain under the real size limit, and that the lifecycle
above (auction, knock-out inside a swap, the floor delivered at the strike afterwards, payouts) executes
there with real tokens against the official PoolManager.

It would not show demand. Both sides are the team's own wallets, the size is a few dollars, the auction is
won at its opening price by the only bidder, and the knock-out swap is ours. It says nothing about whether
an outside buyer would pay for the right, or what a writer earns. For that see
[research/stock-replay](../../research/stock-replay) and the limits in the repository README.

## Files

| File | What |
| --- | --- |
| [`run.py`](run.py) | The runner: `rehearse` and `live` |
| [`verify.py`](verify.py) | Re-derives a run from chain receipts and state. Sends nothing |
| [`sol/LiveSwapper.sol`](sol/LiveSwapper.sol) | A minimal router: one exact-input v4 swap toward a price limit, and one exact-output buy from a v3-style pool, each paid by and delivered to the caller. No owner, holds nothing between calls |
| [`evidence/`](evidence) | The eight rehearsal files above and one verification |
