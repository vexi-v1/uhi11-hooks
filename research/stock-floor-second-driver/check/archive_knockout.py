#!/usr/bin/env python3
"""Verifier: independent archive read of one token-day (headers, opening slot0/liquidity, every v3 Swap log from the
opening to the decision block), compared with the builder's cache, and the first post-bid swap that reaches the
cap edge by the hook's rule (stock currency0: tick >= tickUpper; else tick < tickLower).
usage: CHAINSTACK_RPC_4663 set in the environment; python3 archive_knockout.py TOKEN:YYYY-MM-DD"""
import os
SD = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")) + os.sep
RES = os.path.abspath(os.path.join(SD, "..")) + os.sep
import json, os, sys, time, urllib.request, urllib.error, calendar, datetime
URL=os.environ["CHAINSTACK_RPC_4663"]
def rpc(m,p):
    body=json.dumps({"jsonrpc":"2.0","id":1,"method":m,"params":p}).encode()
    for i in range(10):
        try:
            req=urllib.request.Request(URL,body,{"Content-Type":"application/json","User-Agent":"verifier"})
            with urllib.request.urlopen(req,timeout=60) as r: o=json.loads(r.read())
            if "error" in o: raise RuntimeError(str(o["error"])[:200])
            return o["result"]
        except Exception as e:
            if i==9: raise RuntimeError(str(e).replace(URL,"<rpc>")[:300]) from None
            time.sleep(min(2**i,20))
SW="0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
def s(h): v=int(h,16); return v-(1<<256) if v>>255 else v
def ts(b): return int(rpc("eth_getBlockByNumber",[hex(b),False])["timestamp"],16)
prereg=json.load(open(SD + "PREREG.json"))
tok,day=sys.argv[1].split(":")
ev=json.load(open(SD + f"evidence/run1/{tok}-{day}.json"))
pool=prereg["pools"][tok]["pool"]; b=ev["bounds"]
d0=calendar.timegm(datetime.datetime.strptime(day,"%Y-%m-%d").timetuple())
hdr={"openingTs":ts(b["opening"]),"opening+1":ts(b["opening"]+1),"bid-1":ts(b["bid"]-1),"bidTs":ts(b["bid"]),"decisionTs":ts(b["decision"]),"decision+1":ts(b["decision"]+1)}
hdrok = hdr["openingTs"]<d0<=hdr["opening+1"] and hdr["bid-1"]<d0+7140<=hdr["bidTs"] and hdr["decisionTs"]<d0+86340<=hdr["decision+1"]
r=rpc("eth_call",[{"to":pool,"data":"0x3850c7bd"},hex(b["opening"])])[2:]
sp_open,tick_open=int(r[:64],16),s(r[64:128])
liq=int(rpc("eth_call",[{"to":pool,"data":"0x1a686502"},hex(b["opening"])]),16)
t0=rpc("eth_call",[{"to":pool,"data":"0x0dfe1681"},hex(b["opening"])])[-40:]
stock0 = ("0x"+t0).lower()==prereg["pools"][tok]["stock"].lower()
out=[]; x=b["opening"]+1
while x<=b["decision"]:
    e=min(x+9999,b["decision"])
    for l in rpc("eth_getLogs",[{"address":pool,"topics":[SW],"fromBlock":hex(x),"toBlock":hex(e)}]):
        d=l["data"][2:]; w=[d[i:i+64] for i in range(0,len(d),64)]
        out.append((int(l["blockNumber"],16),int(l["logIndex"],16),int(w[2],16),s(w[4])))
    x=e+1
out.sort()
u=tick_open if stock0 else -tick_open
center=-((-u)//10)*10
lo,hi=(center+200,center+690) if stock0 else (-(center+690),-(center+200))
# knock-out: first swap after the bid block with tick at/over the cap edge (hook rule: stock0 tick>=tickUpper, else tick<tickLower)
ko=None
for (bn,li,p,t) in out:
    if bn<=b["bid"]: continue
    if (t>=hi) if stock0 else (t<lo):
        ko={"block":bn,"logIndex":li,"sqrtPriceX96":str(p),"tick":t}; break
# entered before bid?
pre_reached=[1 for (bn,li,p,t) in out if bn<=b["bid"] and ((t>=lo) if stock0 else (t<hi))]
cache=json.load(open(SD + f"cache/path-{tok}-{day}.json"))
cl=[(x["block"],x["logIndex"],int(x["sqrtPriceX96"]),x["tick"]) for x in cache["swaps"]]
res={"day":sys.argv[1],"headersOk":hdrok,"openTick":tick_open,"openSqrt":str(sp_open),"liq":str(liq),"stock0":stock0,"range":[lo,hi],
     "rangeMatchesEvidence":[lo,hi]==[ev["range"]["tickLower"],ev["range"]["tickUpper"]],"liqMatches":str(liq)==ev["background"]["liquidity"],
     "nSwaps":len(out),"cacheIdentical":cl==out,"knockOut":ko,"strikeReachedBeforeBid":len(pre_reached),
     "lastSwapEqualsDecisionReal": str(out[-1][2])==ev["decisionMark"]["realSqrtPriceX96"]}
print(json.dumps(res))
