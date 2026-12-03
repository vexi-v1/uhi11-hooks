"""Live terminal cues for the funded Safe's matched-pool exercise. Formatting only."""
from decimal import Decimal

FOCAL = "safe.twin.split"


def weth(raw):
    text = f"{Decimal(raw).scaleb(-18):,.7f}"
    return text.rstrip("0").rstrip(".")


def usdc(raw):
    return f"{Decimal(raw).scaleb(-6):,.6f}"


def wallet(balances):
    return f"{weth(balances[0])} WETH + {usdc(balances[1])} USDC"


def before_sign(initial, target, at_strike, on_spot, claim, strike, spot_limit, cash_spend, chain_id, anchor):
    if chain_id != 31337 or initial["right"] != 1 or at_strike + on_spot != target:
        raise ValueError("Safe decision requires a local live right and an exact fill")
    print(f"My Safe owns a RangeCall and needs {weth(target)} WETH.")
    print(f"Ethereum block {anchor:,} forked locally | Anvil chain {chain_id}")
    print(f"Safe now       {wallet(initial['wallet'])} | {initial['right']} right")
    print(f"One Safe batch {weth(at_strike)} WETH from the LP range + {weth(on_spot)} WETH from ordinary v4 spot")
    print(f"Payment limits {usdc(strike)} strike + {usdc(spot_limit)} spot - {usdc(claim)} claim, in USDC")
    split_spend = strike + spot_limit - claim
    print(f"Same-block quotes for {weth(target)} WETH, before gas")
    print(f"  Range + spot {usdc(split_spend)} USDC | Cash + all spot {usdc(cash_spend)} USDC")
    try:
        answer = input("Press Enter to authorize and mine this Safe batch on the local fork: ")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Local Safe exercise cancelled before signing.") from None
    if answer:
        raise SystemExit("Local Safe exercise cancelled before signing.")


def after_mined(item, initial, after):
    if item["status"] != 1 or item["chainId"] != 31337 or after["right"] != 0:
        raise ValueError("Expected a successful local exercise consuming the right")
    print(f"\nMined in block {item['block']:,} | status {item['status']} | {item['gasUsed']:,} gas")
    print(f"Transaction    {item['hash']}")
    print(f"Safe wallet    {wallet(initial['wallet'])} -> {wallet(after['wallet'])}", flush=True)


def report(result):
    split = result["outcomes"][FOCAL]
    cash = result["outcomes"]["safe.twin.cashSpot"]
    writer = split["writer"]
    ordinary = result["plainWriterControl"]
    spread = result["spreads"]["twin"]
    saving = cash["netUSDC"] - split["netUSDC"]
    extra_gas = split["gasUsed"] - cash["gasUsed"]
    if (saving != spread["rawUSDCSaving"] or extra_gas != -spread["gasSaving"] or
            split["after"]["wallet"][0] != cash["after"]["wallet"][0] or
            writer["beforeExercise"] != writer["afterExercise"]):
        raise ValueError("Matched Safe and LP receipts do not reconcile")
    print("\nSame right and same-depth ordinary pool")
    print(f"Net USDC       {usdc(split['netUSDC'])} for range + spot | {usdc(cash['netUSDC'])} for cash claim + all spot")
    print(f"Buyer saving   {usdc(saving)} USDC before gas | {extra_gas:+,} gas used by range + spot")
    gwei = Decimal(result["gasPriceWei"]).scaleb(-9)
    print(f"After gas      {Decimal(spread['savingsAt1GweiUSDC']):,.6f} USDC saved at {gwei.normalize():f} gwei "
          f"and {Decimal(result['closingUSDCperWETH']):,.2f} USDC/ETH")
    print("\nWriter and ordinary LP at the same closing mark")
    print(f"At exercise    Writer still holds {wallet(writer['afterExercise'])} | redeemable {wallet(writer['redeemable'])}")
    print(f"After redeem   Writer {wallet(writer['afterRedemption'])} | ordinary LP {wallet(ordinary['after'])}")
    print(f"Writer vs LP   {Decimal(writer['markedDifferenceUSDC']):+,.6f} USDC before gas, including premium and fees")
