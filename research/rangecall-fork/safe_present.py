"""Live terminal cues for the funded Safe's matched-pool exercise. Route selection and receipt formatting."""
from decimal import Decimal

INVENTORY = "safe.twin.split"
CASH = "safe.twin.cashSpot"
NAMES = {INVENTORY: "Range + spot", CASH: "Cash + all spot"}


def weth(raw):
    text = f"{Decimal(raw).scaleb(-18):,.7f}"
    return text.rstrip("0").rstrip(".")


def usdc(raw):
    return f"{Decimal(raw).scaleb(-6):,.6f}"


def wallet(balances):
    return f"{weth(balances[0])} WETH + {usdc(balances[1])} USDC"


def before_sign(initial, plans, anchor):
    inventory = plans[INVENTORY]
    cash = plans[CASH]
    exercise, spot = inventory["innerCalls"]
    target = int(inventory["exactRequestedBaseRaw"])
    covered, shortfall = int(exercise["minimumBaseRaw"]), int(spot["exactBaseRaw"])
    if initial["right"] != 1 or covered + shortfall != target:
        raise ValueError("Safe decision requires a live right and exact delivery")
    print(f"My Safe owns a RangeCall and needs {weth(target)} WETH.")
    print(f"Ethereum block {anchor:,} forked locally | Anvil chain {inventory['chainId']}")
    print(f"Safe recipient {inventory['safe']} | nonce {inventory['safeNonce']}")
    print(f"Safe now       {wallet(initial['wallet'])} | {initial['right']} right")
    print(f"Range + spot   {weth(covered)} WETH from the LP range + {weth(shortfall)} from ordinary v4 spot")
    print(f"Payment limits {usdc(int(exercise['maximumGrossStrikeRaw']))} strike + "
          f"{usdc(int(spot['maximumQuoteRaw']))} spot - {usdc(int(exercise['minimumClaimRaw']))} claim, in USDC")
    print(f"Holder CLI     Both Safe batches simulated at local block {inventory['block']['number']:,}")
    if inventory["safeTransactionHash"] == cash["safeTransactionHash"]:
        raise ValueError("Expected distinct unsigned transactions for the two routes")
    for route, plan in ((INVENTORY, inventory), (CASH, cash)):
        print(f"  {NAMES[route]:<15} {usdc(int(plan['netQuoteRaw']))} USDC before gas | unsigned {plan['safeTransactionHash']}")
    try:
        answer = input("Press Enter for Range + spot, type cash for Cash + all spot, or cancel: ").lower()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Local Safe exercise cancelled before signing.") from None
    if answer not in ("", "cash"):
        raise SystemExit("Local Safe exercise cancelled before signing.")
    return CASH if answer == "cash" else INVENTORY


def after_mined(route, item, initial, after):
    if item["status"] != 1 or item["chainId"] != 31337 or after["right"] != 0:
        raise ValueError("Expected a successful local exercise consuming the right")
    print(f"\nChosen route   {NAMES[route]}")
    print(f"Mined in block {item['block']:,} | status {item['status']} | {item['gasUsed']:,} gas")
    print(f"Transaction    {item['hash']}")
    print(f"Safe wallet    {wallet(initial['wallet'])} -> {wallet(after['wallet'])}", flush=True)


def report(result):
    split = result["outcomes"][INVENTORY]
    cash = result["outcomes"][CASH]
    writer = split["writer"]
    ordinary = result["plainWriterControl"]
    spread = result["spreads"]["twin"]
    saving = cash["netUSDC"] - split["netUSDC"]
    extra_gas = split["gasUsed"] - cash["gasUsed"]
    if (saving != spread["rawUSDCSaving"] or extra_gas != -spread["gasSaving"] or
            split["after"]["wallet"][0] != cash["after"]["wallet"][0] or
            writer["beforeExercise"] != writer["afterExercise"]):
        raise ValueError("Matched Safe and LP receipts do not reconcile")
    print("\nMatched routes from the same starting state")
    print(f"Net USDC       {usdc(split['netUSDC'])} for range + spot | {usdc(cash['netUSDC'])} for cash claim + all spot")
    print(f"Buyer saving   {usdc(saving)} USDC before gas with range + spot | {extra_gas:+,} gas used by range + spot")
    gwei = Decimal(result["gasPriceWei"]).scaleb(-9)
    print(f"After gas      {Decimal(spread['savingsAt1GweiUSDC']):,.6f} USDC saved with range + spot at {gwei.normalize():f} gwei "
          f"and {Decimal(result['closingUSDCperWETH']):,.2f} USDC/ETH")
    print("\nInventory-route writer control and ordinary LP at the same closing mark")
    print(f"At exercise    Writer still holds {wallet(writer['afterExercise'])} | redeemable {wallet(writer['redeemable'])}")
    print(f"After redeem   Writer {wallet(writer['afterRedemption'])} | ordinary LP {wallet(ordinary['after'])}")
    print(f"Writer vs LP   {Decimal(writer['markedDifferenceUSDC']):+,.6f} USDC before gas, including premium and fees")
