#!/usr/bin/env python3
"""Mine a rejected FloorRange funding transaction on the demo's disposable Anvil."""

import re
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO = runpy.run_path(str(ROOT / 'demo/floorrange/run.py'))


def measure(chain, present=False):
    if chain.rpc('eth_chainId') != '0x7a69' or 'anvil' not in chain.rpc('web3_clientVersion').lower():
        raise ValueError('Expected a private Anvil chain with ID 31337')
    deployer, lp, writer = chain.rpc('eth_accounts')[:3]
    manager = chain.create(deployer, 'PoolManager', 'f(address)', deployer)
    tokens = [chain.create(deployer, 'MockERC20', 'f(string,string,uint8)', name, name, 18) for name in ('A', 'B')]
    quote, base = sorted(tokens, key=lambda address: int(address, 16))
    tool = DEMO['tool']
    code = chain.bytecode('FloorRangeHook', 'f(address,address,address,uint24,int24,address)',
                          (manager, base, quote, 500, 10, deployer))
    factory = DEMO['FACTORY']
    mined = tool('cast', 'create2', '--init-code-hash', tool('cast', 'keccak', code),
                 '--deployer', factory, '--ends-with', '2040', '--threads', '2')
    hook = re.search(r'Address:\s*(0x[0-9a-fA-F]{40})', mined)[1]
    salt = re.search(r'Salt:\s*(0x[0-9a-fA-F]{64})', mined)[1]
    chain.send(deployer, factory, salt + code[2:])
    if chain.read(hook, 'baseIsCurrency0()') != [0]:
        raise ValueError('This measurement requires base as currency1')
    chain.write(deployer, manager, 'initialize((address,address,uint24,int24,address),uint160)',
                f'({quote},{base},500,10,{hook})', 2**96)
    for token, actor in [(quote, lp), (base, lp), (quote, writer)]:
        chain.write(deployer, token, 'mint(address,uint256)', actor, 10**23)
        chain.write(actor, token, 'approve(address,uint256)', hook, DEMO['MAX'])
    now = int(chain.rpc('eth_getBlockByNumber', 'latest', False)['timestamp'], 16)
    deposit_end, auction_end, liquidity = now + 3600, now + 7200, 10**21
    params = f'(-840,840,{deposit_end},{auction_end},{auction_end + 86400},100000,400000,{liquidity},0)'
    chain.write(deployer, hook, 'openTerm((int24,int24,uint40,uint40,uint40,uint24,uint24,uint128,uint128))', params)
    chain.write(lp, hook, 'deposit(uint256,uint128,uint256,uint256)', 1, liquidity, DEMO['MAX'], DEMO['MAX'])
    chain.rpc('evm_setNextBlockTimestamp', deposit_end + 1980)
    chain.rpc('evm_mine')
    # Spot is exactly 1. A threshold one Q96 atom above spot rejects without moving escrow.
    # Use four fixed nonzero deadline bytes to keep transaction-data gas reproducible.
    data = DEMO['calldata']('underwriteWithMinPrice(uint256,uint256,uint256)', 1, 0xffffffff, 2**96 + 1)
    error = tool('cast', 'sig', 'SlippageExceeded()')
    try:
        chain.rpc('eth_call', {'from': writer, 'to': hook, 'data': data}, 'latest')
    except RuntimeError as ex:
        if error not in str(ex):
            raise
    else:
        raise ValueError('Expected the funding price check to reject')
    state = chain.read(hook, 'getTerm(uint256)', 1)
    balance = chain.balance(quote, writer)
    tx_hash = chain.send(writer, hook, data, wait=False)
    receipt = chain.rpc('eth_getTransactionReceipt', tx_hash)
    tx = chain.rpc('eth_getTransactionByHash', tx_hash)
    if (int(receipt['status'], 16) != 0 or receipt['logs'] or tx['from'] != writer
            or not int(tx['r'], 16) or not int(tx['s'], 16)
            or chain.balance(quote, writer) != balance or chain.read(hook, 'getTerm(uint256)', 1) != state):
        raise ValueError('Expected a signed rejected transaction and unchanged balances and term')
    return {'source': 'Signed local Anvil transaction, base as currency1, two 18-decimal mock tokens, spot 1',
            'errorSelector': error, 'status': 0, 'gasUsed': int(receipt['gasUsed'], 16),
            'txHash': tx_hash, 'blockHash': tx['blockHash'], 'from': writer, 'to': hook, 'calldata': data}


if __name__ == '__main__':
    main = DEMO['main']
    main.__globals__['exercise_demo'] = measure
    main()
