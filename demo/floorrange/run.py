#!/usr/bin/env python3
"""Run two equally funded v4 LP positions side by side on a fresh, disposable Anvil node."""
import argparse
import json
import re
import socket
import subprocess
import tempfile
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / 'demo/floorrange/FloorRangeComparison.sol'
FACTORY = '0x4e59b44847b379578588920ca78fbf26c0b4956c'
ZERO = '0x' + '00' * 20
UNIT = 10**18
SHARES = 1000 * UNIT
FUNDS = 10000 * UNIT
MAX = 2**256 - 1
KEY = '(address,address,uint24,int24,address)'
MODIFY = f'modifyLiquidity({KEY},(int24,int24,int256,bytes32),bytes)'


def tool(*args):
    return subprocess.check_output([str(arg) for arg in args], cwd=ROOT, text=True).strip()


def calldata(signature, *args):
    return tool('cast', 'calldata', signature, *args)


def units(value):
    return f'{Decimal(value) / UNIT:,.4f}'


class LocalChain:
    def __init__(self, port, artifacts):
        self.url = f'http://127.0.0.1:{port}'
        self.artifacts = artifacts
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.receipts = []

    def rpc(self, method, *params):
        body = json.dumps(dict(jsonrpc='2.0', id=1, method=method, params=params)).encode()
        req = urllib.request.Request(self.url, data=body, headers={'Content-Type': 'application/json'})
        with self.http.open(req, timeout=10) as response:
            result = json.load(response)
        if 'error' in result:
            raise RuntimeError(f'{method}: {result["error"]}')
        return result['result']

    def bytecode(self, name, signature=None, args=()):
        file = self.artifacts / f'{name}.sol' / f'{name}.json'
        code = json.loads(file.read_text())['bytecode']['object']
        return code + (tool('cast', 'abi-encode', signature, *args)[2:] if signature else '')

    def send(self, sender, to, data, wait=True):
        tx = {'from': sender, 'data': data, 'gas': hex(15_000_000)}
        if to:
            tx['to'] = to
        # The local node signs using its own ephemeral wallet. No private key leaves Anvil.
        tx_hash = self.rpc('eth_sendTransaction', tx)
        return self.receipt(tx_hash) if wait else tx_hash

    def receipt(self, tx_hash):
        for _ in range(100):
            receipt = self.rpc('eth_getTransactionReceipt', tx_hash)
            if receipt:
                if int(receipt['status'], 16) != 1:
                    raise RuntimeError(f'Mined transaction reverted: {tx_hash}')
                self.receipts.append(receipt)
                return receipt
            time.sleep(0.03)
        raise RuntimeError(f'No receipt for {tx_hash}')

    def create(self, sender, name, signature=None, *args):
        return self.send(sender, None, self.bytecode(name, signature, args))['contractAddress']

    def write(self, sender, to, sig, *args):
        return self.send(sender, to, calldata(sig, *args))

    def read(self, to, sig, *args):
        data = self.rpc('eth_call', {'to': to, 'data': calldata(sig, *args)}, 'latest')[2:]
        return [int(data[i:i + 64], 16) for i in range(0, len(data), 64)]

    def balance(self, token, account):
        return self.read(token, 'balanceOf(address)', account)[0]


def exercise_demo(chain, present=False):
    if chain.rpc('eth_chainId') != '0x7a69' or 'anvil' not in chain.rpc('web3_clientVersion').lower():
        raise RuntimeError('Expected a dedicated local Anvil chain')
    deployer, lp, plain_lp, writer = chain.rpc('eth_accounts')[:4]
    manager = chain.create(deployer, 'PoolManager', 'f(address)', deployer)
    swaps = chain.create(deployer, 'PoolSwapTest', 'f(address)', manager)
    liquidity = chain.create(deployer, 'PoolModifyLiquidityTest', 'f(address)', manager)
    tokens = [chain.create(deployer, 'MockERC20', 'f(string,string,uint8)', name, name, 18) for name in ('Demo A', 'Demo B')]
    base, quote = sorted(tokens, key=lambda address: int(address, 16))
    code = chain.bytecode('FloorRangeHook', 'f(address,address,address,uint24,int24,address)', (manager, base, quote, 3000, 60, deployer))
    if chain.rpc('eth_getCode', FACTORY, 'latest') == '0x':
        raise RuntimeError('The default Foundry CREATE2 deployer is missing')
    mined = tool('cast', 'create2', '--init-code-hash', tool('cast', 'keccak', code), '--deployer', FACTORY, '--ends-with', '2040', '--threads', '2')
    hook = re.search(r'Address:\s*(0x[0-9a-fA-F]{40})', mined)[1]
    salt = re.search(r'Salt:\s*(0x[0-9a-fA-F]{64})', mined)[1]
    deployment = chain.send(deployer, FACTORY, salt + code[2:])
    runtime_bytes = len(bytes.fromhex(chain.rpc('eth_getCode', hook, 'latest')[2:]))
    initcode_bytes = len(bytes.fromhex(code[2:]))
    if not (0 < runtime_bytes <= 24_576 and initcode_bytes <= 49_152):
        raise RuntimeError('Invalid deployed hook size')
    lens = chain.create(deployer, 'FloorRangeLens')
    check = chain.create(deployer, 'FloorRangeComparison', 'f(address,address,address,address,address,address,address)', hook, swaps, liquidity, lens, lp, plain_lp, writer)
    print(f'1. Deployed Uniswap v4 PoolManager {manager} and FloorRange {hook}', flush=True)
    twin = f'({base},{quote},3000,60,{ZERO})'
    for hook_address in (hook, ZERO):
        chain.write(deployer, manager, f'initialize({KEY},uint160)', f'({base},{quote},3000,60,{hook_address})', 2**96)
    salt0 = '0x' + '00' * 32
    for token in (base, quote):
        for wallet in (lp, plain_lp, check, deployer):
            chain.write(deployer, token, 'mint(address,uint256)', wallet, FUNDS)
        for wallet, spender in ((lp, hook), (plain_lp, liquidity), (deployer, liquidity)):
            chain.write(wallet, token, 'approve(address,uint256)', spender, MAX)
    # Both pools keep a funded, wide position through the closing mark and after the two LPs exit.
    for hook_address in (hook, ZERO):
        pool = f'({base},{quote},3000,60,{hook_address})'
        chain.write(deployer, liquidity, MODIFY, pool, f'(-6000,6000,{10 * SHARES},{salt0})', '0x')
    chain.write(deployer, quote, 'mint(address,uint256)', writer, FUNDS)
    chain.write(writer, quote, 'approve(address,uint256)', hook, MAX)
    now = int(chain.rpc('eth_getBlockByNumber', 'latest', False)['timestamp'], 16)
    deposit_end = now + 3600
    auction_end = deposit_end + 3600
    term = f'(-840,840,{deposit_end},{auction_end},{auction_end + 86400},100000,400000,{SHARES},0)'
    chain.write(deployer, hook, 'openTerm((int24,int24,uint40,uint40,uint40,uint24,uint24,uint128,uint128))', term)
    chain.write(lp, hook, 'deposit(uint256,uint128,uint256,uint256)', 1, SHARES, MAX, MAX)
    chain.write(plain_lp, liquidity, MODIFY, twin, f'(-840,840,{SHARES},{salt0})', '0x')
    pre = [chain.balance(token, lp) for token in (base, quote)]
    print(f'2. Each LP deposited {units(FUNDS - pre[0])} BASE + {units(FUNDS - pre[1])} QUOTE for 1,000 liquidity units.')
    chain.rpc('evm_setNextBlockTimestamp', deposit_end + 1980)
    # Decline the fill if base is worth less than its opening 1:1 price at activation.
    chain.write(writer, hook, 'underwriteWithMinPrice(uint256,uint256,uint256)', 1, auction_end, 2**96)
    locked = FUNDS - chain.balance(quote, writer)
    print(f'3. The winning underwriter locked {units(locked)} QUOTE at a 26.50% share of both swap fees.')
    chain.write(deployer, check, 'tradeAndSnapshot()')
    print('4. Both pools traded the same path from 1.00 to 0.75 QUOTE/BASE, with equal swap deltas at every step.')
    def wallets():
        return {label: {'base': chain.balance(base, account), 'quote': chain.balance(quote, account)}
                for label, account in (('coveredLP', lp), ('plainLP', plain_lp), ('underwriter', writer))}

    def writer_amounts():
        values = chain.read(check, 'writerAmounts()')
        return dict(zip(('baseBought', 'baseFees', 'quoteFees', 'remainingQuoteEscrow'), values))

    before = wallets()
    entitlement_before = writer_amounts()
    delivery, quote_pool, quote_escrow, base_fees, quote_fees = chain.read(
        lens, 'previewExercise(address,uint256,address,uint128)', hook, 1, lp, SHARES)
    if present:
        print(f"\nExercise quote from the live hook: deliver {units(delivery)} BASE for "
              f"{units(quote_escrow)} QUOTE from escrow.")
        print(f"The LP also receives {units(base_fees)} BASE and {units(quote_fees)} QUOTE in fees.")
        input("Press Enter to sign and mine the LP's exercise on this local chain. ")
    chain.rpc('evm_setAutomine', False)
    covered_tx = chain.send(lp, hook, calldata('exercise(uint256,uint128,uint256)', 1, SHARES, quote_pool + quote_escrow), wait=False)
    plain_tx = chain.send(plain_lp, liquidity, calldata(MODIFY, twin, f'(-840,840,{-SHARES},{salt0})', '0x'), wait=False)
    chain.rpc('evm_mine')
    chain.rpc('evm_setAutomine', True)
    covered_receipt, plain_receipt = chain.receipt(covered_tx), chain.receipt(plain_tx)
    signed = chain.rpc('eth_getTransactionByHash', covered_tx)
    if covered_receipt['blockHash'] != plain_receipt['blockHash'] or not all(int(signed[key], 16) for key in ('r', 's')):
        raise RuntimeError('Expected a signed exercise and two exits in the same block')
    after = wallets()
    entitlement_after = writer_amounts()
    chain.write(deployer, check, 'verifyExits()')
    print(f'5. Protected LP exercised and plain LP exited in block {int(covered_receipt["blockNumber"], 16)}.')
    print(f'   Signed exercise {covered_tx}\n   Plain exit      {plain_tx}')
    for label, title in (('coveredLP', 'Covered LP'), ('plainLP', 'Plain LP'), ('underwriter', 'Underwriter')):
        a, b = before[label], after[label]
        print(f'   {title:<12} wallet: {units(a["base"])} → {units(b["base"])} BASE; '
              f'{units(a["quote"])} → {units(b["quote"])} QUOTE')
    for key, label in (('coveredLP', 'FloorRange'), ('plainLP', 'Plain v4  ')):
        base_out = after[key]['base'] - before[key]['base']
        quote_out = after[key]['quote'] - before[key]['quote']
        print(f'   {label}  {units(base_out):>9} BASE + {units(quote_out):>9} QUOTE incl. fees = '
              f'{units(quote_out + base_out * 3 // 4)} QUOTE at 0.75')
    print(f'   Covered LP: {units(quote_escrow)} QUOTE from escrow + {units(quote_pool)} QUOTE principal '
          f'+ fees of {units(base_fees)} BASE and {units(quote_fees)} QUOTE.')
    print(f'   Underwriter base purchased: {units(entitlement_before["baseBought"])} → '
          f'{units(entitlement_after["baseBought"])} BASE. Wallet delivery follows settlement.')
    if present:
        input("Press Enter to settle, collect the underwriter's proceeds and test market depth. ")
    chain.write(deployer, hook, 'settleTerm(uint256)', 1)
    claim = chain.write(writer, hook, 'claim(uint256)', 1)
    if chain.read(check, 'verifyWriterClaim()') != [1]:
        raise RuntimeError('Underwriter claim verification failed')
    writer_base = chain.balance(base, writer)
    writer_quote = chain.balance(quote, writer) - (FUNDS - locked)
    print(f'6. Underwriter claimed {units(writer_base)} BASE + {units(writer_quote)} QUOTE, worth {units(writer_quote + writer_base * 3 // 4)} QUOTE against {units(locked)} locked.')
    sale = chain.write(deployer, check, 'sellOneBaseInEachPool()')
    net = chain.read(check, 'saleQuoteOut()')[0]
    print('7. After settlement, 10,000 wide-range liquidity units remained active in each pool at the 0.75 mark.')
    print(f'   A 1 BASE sale in each pool paid {Decimal(net) / UNIT:f} QUOTE net of the swap fee and price impact.')
    print(f'   Sale transaction {sale["transactionHash"]}')
    print(f'   Verified {len(chain.receipts)} mined transaction receipts on this local chain.')
    return {
        'network': 'disposable Anvil', 'chainId': 31337, 'poolManager': manager, 'hook': hook,
        'deployTx': deployment['transactionHash'], 'runtimeBytes': runtime_bytes, 'initcodeBytes': initcode_bytes,
        'tokens': {'base': {'address': base, 'decimals': 18}, 'quote': {'address': quote, 'decimals': 18}},
        'exitBlock': int(covered_receipt['blockNumber'], 16), 'exitBlockHash': covered_receipt['blockHash'],
        'walletsBeforeExitBlock': before, 'walletsAfterExitBlock': after,
        'underwriterBookedBefore': entitlement_before, 'underwriterBookedAfter': entitlement_after,
        'underwriterWalletAfterClaim': wallets()['underwriter'],
        'coveredExit': {'baseDelivered': delivery, 'quotePrincipal': quote_pool, 'quotePaidFromEscrow': quote_escrow,
                        'baseFees': base_fees, 'quoteFees': quote_fees},
        'plainExit': {'basePrincipal': delivery, 'quotePrincipal': quote_pool,
                      'baseFees': after['plainLP']['base'] - before['plainLP']['base'] - delivery,
                      'quoteFees': after['plainLP']['quote'] - before['plainLP']['quote'] - quote_pool},
        'coveredWallet': lp, 'plainWallet': plain_lp, 'writer': writer, 'comparisonContract': check,
        'exercise': signed, 'signedExerciseBytes': chain.rpc('eth_getRawTransactionByHash', covered_tx),
        'sameBlockPlainExit': plain_tx, 'writerClaim': claim['transactionHash'],
        'saleAfterSettlement': sale['transactionHash'], 'baseSoldPerPool': UNIT, 'netQuotePerPool': net,
        'receipts': chain.receipts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, help='Write signed exercise bytes and mined receipts to a new JSON file')
    parser.add_argument('--present', action='store_true', help='Pause before the signed exercise and before collection for a live presentation')
    args = parser.parse_args()
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='floorrange-demo-') as scratch:
        temp = Path(scratch)
        artifacts = temp / 'out'
        print('FloorRange | One covered LP and one plain LP on a disposable local chain', flush=True)
        tool('forge', 'build', '--offline', '--out', artifacts, '--cache-path', temp / 'cache', DEMO)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        node = subprocess.Popen(['anvil', '--host', '127.0.0.1', '--port', str(port), '--chain-id', '31337', '--mnemonic-random', '--quiet'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            chain = LocalChain(port, artifacts)
            for _ in range(100):
                if node.poll() is not None:
                    raise RuntimeError('Private node failed to start')
                try:
                    chain.rpc('eth_chainId')
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError('Private node timed out')
            evidence = exercise_demo(chain, present=args.present)
            if args.evidence:
                with args.evidence.open('x') as output:
                    json.dump(evidence, output, indent=2)
                    output.write('\n')
                print(f'   Wrote local receipt evidence to {args.evidence}')
        finally:
            node.terminate()
            node.wait(timeout=10)
    print(f'Elapsed {time.monotonic() - started:.1f}s, including fresh compilation. Local node stopped.')


if __name__ == '__main__':
    main()
