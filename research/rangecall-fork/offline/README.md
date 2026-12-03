# Execute a new reviewer transaction offline

An existing Safe holds one RangeCall right and 1,996.239915 USDC. Choose how it buys exactly 0.75 WETH. From the repository root, use Python 3.10+ and Foundry 1.3.5 (`cast` and `anvil` on PATH). Each invocation restores the same unspent checkpoint. The command needs the repository files and those two installed binaries.

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence /tmp/inventory-receipt.json
python3 research/rangecall-fork/offline/replay.py cash --evidence /tmp/cash-receipt.json
```

### Starting with Python alone

In a checkout that includes `foundry_release.py`, a reviewer on macOS or glibc Linux (arm64 or x86-64) can add one flag. Python verifies the download's SHA-256 and size, makes `cast` and `anvil` available in a temporary directory and removes them after execution. Only the tool download needs internet access. [Official Foundry 1.3.5 release](https://github.com/foundry-rs/foundry/releases/tag/v1.3.5).

```sh
python3 research/rangecall-fork/offline/replay.py inventory --fetch-foundry --evidence reviewer-inventory.json
```

On Apple Silicon with an empty executable search path, the original command stopped for missing tools. Adding the flag downloaded 62,519,544 bytes, mined the inventory choice and wrote its signed receipt in **148.1 seconds**. In a fresh arm64 Debian container with Python 3.12 and a read-only source tree, the cash choice downloaded 65,346,952 bytes and finished in **54.9 seconds**, including container startup. Both measurements started with source already extracted, and download times depend on the connection. A separate unauthenticated Mac run started before downloading the public source at revision `1615293`. Fetching and extracting it took 1.619 seconds, followed by 27.207 seconds for temporary tools, signed inventory execution and the evidence file. The end-to-end time was **28.826 seconds**. Reviewers with Foundry installed can use the original offline command above. [Elapsed time, signed envelopes, receipts and balances](cold-start.json.gz).

### Using installed tools offline

To prepare the reviewer machine, download and extract the [pinned public source archive](https://github.com/vexi-v1/uhi11-hooks/archive/38a41519c313f8026f2912874fc6df1c4249dca3.tar.gz), enter its top-level folder and run either command above. The archive contains the decision checkpoint and both Python entry points. It requires no Git submodules or Solidity compilation for this run. On a Mac with the tools already installed, the archive downloaded in 1.410 seconds (3,283,851 bytes) and extracted in 0.117 seconds. After blocking outbound TCP and UDP, the inventory route took 0.576 seconds and the cash route 0.549 seconds. Both complete signed branches, including their LP controls, finished within 2.653 seconds of starting the download. Download time will depend on the reviewer's connection.

The two Safe EIP-712 authorizations were signed at fixture preparation by the same disposable owner, on chain 31337 and at nonce 2. You choose which one to relay. Your local Anvil creates a random, gas-funded relayer, signs a **new outer Ethereum transaction** and mines it. Both choices consume the one right. The runner decodes the fresh signed envelope, recovers the two signers, matches the Safe success event to the chosen digest, checks PoolManager's swap and the ordered WETH/USDC transfers, and reconciles the before/after balances and actual native gas. Each optional evidence path must be new. Prints and JSON identify chain 31337 and its local transaction hash.

| Choice | WETH from RangeCall | WETH from matched ordinary spot | Net USDC paid now | Safe USDC after | Writer versus ordinary LP at close, before gas |
| --- | ---: | ---: | ---: | ---: | ---: |
| `inventory` | 0.683634796190046459 | 0.066365203809953541 | 1,352.240743 | 643.999172 | −19.777109 USDC |
| `cash` | 0 | 0.75 | 1,374.270822 | 621.969093 | −0.648883 USDC |

Both routes include the same 4.408968 USDC cash claim. The holder paid the earlier 3.760085 USDC premium before this decision. Using inventory saves the holder 22.030079 USDC before gas against the matched ordinary pool. The runner prints gas from the receipt at 1 gwei. The packaged inventory and cash choices used 569,831 and 517,422 gas in the measured runs.

For the ordinary LP control, the runner restores the parent after replaying a previously signed withdrawal of the same liquidity on its own branch. It then mines the reviewer's chosen purchase and replays the original writer's previously signed redemption on the resulting branch. The ordinary LP received 0.683634796190046459 WETH and 576.142859 USDC. With inventory-first, the writer received 1,810.333464 USDC. With cash-plus-spot, the writer received 0.683634796190046459 WETH and 575.493976 USDC. Both comparisons use the same mark of 1,834.265489 USDC/WETH. The writer starts with 1.000000000000000356 WETH and zero USDC outside the position. Its wallet has exactly those balances immediately after either holder transaction. After the separate inventory-route redemption, it holds that same WETH and 1,810.333464 USDC. After the ordinary sibling withdrawal, the ordinary wallet holds 1.683634796190046815 WETH and 576.142859 USDC. The JSON records both token balances at each stage under `writerWallet` and `ordinaryWallet`. The position comparison uses redemption proceeds, excluding the pre-existing wallet endowment.

## Where the checkpoint comes from

The online builder uses the full private Ethereum-fork rehearsal, real Ethereum USDC/WETH and the official v4 PoolManager. It records the Ethereum hashes and StateView marks at the opening (26,416,669), bid (26,417,262) and scheduled close (26,423,850). It recreates the matched pools, setup trades, buyer's premium and writer's position on private chain 31337. The offline runner starts at that later local decision parent. Historical market observations, local setup and previous owner authorizations can be inspected in the fixture. The public head at Ethereum block 26,423,850 is [the historical anchor](https://etherscan.io/block/26423850).

Anvil's ordinary fork dump omitted the Universal Router runtime when tested. The builder also calls `eth_createAccessList` for both actual choices, the plain withdrawal, and each post-choice writer redemption. It gathers the corresponding account state, runtime and storage values from the unspent parent. The committed capture has 31 accounts, with 16 addresses and 74 distinct account/slot pairs explicitly included by the builder. The runtime checks cover Safe, its proxy, MultiSendCallOnly, Universal Router, Permit2, Quoter and PoolManager. The 198,728-byte gzip file contains Anvil account state, blocks and public transaction data. The manifest contains the signatures and expected economic results. The runner pins its published manifest and checkpoint using SHA-256. This provides file integrity within the reviewed Git revision. Independent historical authentication requires an archive rebuild. The state capture covers the two documented choices and LP controls.

For a fresh **owner and relayer** signature and source-chain verification, run the [full fork rehearsal](../SAFE.md) with an archive. To regenerate a different checkpoint from that flow, initialize dependencies and Solidity toolchains as for the full rehearsal, then run the commands below. A rebuild creates new disposable signers, local contract addresses, hashes and signatures. The holder's token amounts remain comparable. The offline fixture includes public authorizations for these two choices and both LP controls. The runner uses a private Unix socket with a new Anvil process and accepts no external RPC URL.

```sh
python3 research/rangecall-fork/offline/build.py /tmp/new-uhi-checkpoint
python3 research/rangecall-fork/offline/replay.py inventory --fixture /tmp/new-uhi-checkpoint
python3 research/rangecall-fork/offline/check.py
```

The regression reruns inventory with different random relayers, checks both routes and LP controls, and rejects a damaged checkpoint or a mismatched Safe authorization. The same suite passed on macOS with the runner and all child processes denied outbound TCP and UDP.

```sh
sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote tcp "*:*") (remote udp "*:*"))' python3 research/rangecall-fork/offline/check.py
```
