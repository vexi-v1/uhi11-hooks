#!/usr/bin/env python3
"""Verifier: conservation, lens quote vs execution and knock-out location from the raw receipts dumped by the
instrumented re-run (make_instrumented.py). Run from the folder holding rerun/ (the instrumented output); writes receipts-check.json there."""
import os
SD = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")) + os.sep
RES = os.path.abspath(os.path.join(SD, "..")) + os.sep
import json, subprocess
R1=SD + "evidence/run1/"
CACHE=SD + "cache/"
TF="0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
KO=subprocess.check_output(["cast","keccak","KnockedOut(uint256,uint256,uint160)"],text=True).strip()
SW=subprocess.check_output(["cast","keccak","Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"],text=True).strip()
USDG="0x5fc5360d0400a0fd4f2af552add042d716f1d168"
out={}
for d in ["SPCX-2026-08-04","SPCX-2026-11-23","NVDA-2026-11-23","SPCX-2026-08-06"]:
    ev=json.load(open(os.environ.get("RERUN","rerun") + "/"+d+".json")); rc=json.load(open(os.environ.get("RERUN","rerun") + "/"+d+".receipts.json"))
    tok=ev["token"]; prereg=json.load(open(SD + "PREREG.json"))
    stock=prereg["pools"][tok]["stock"].lower()
    addr={k:v.lower() for k,v in ev["addresses"].items()}
    tracked=dict(addr); tracked["PoolManager"]=prereg["pools"]["poolManager"].lower()
    inv={v:k for k,v in tracked.items()}
    flows={}; failed=[]; ntx=0
    for bk in rc["blocks"]:
        for t in bk["txs"]:
            ntx+=1
            if int(t["status"],16)!=1: failed.append(t["tx"])
            for l in t["logs"]:
                if l["topics"][0]!=TF: continue
                a=l["address"].lower()
                if a not in (stock,USDG): continue
                k="stock" if a==stock else "usdg"
                fr="0x"+l["topics"][1][-40:]; to="0x"+l["topics"][2][-40:]; v=int(l["data"],16)
                flows.setdefault(fr,{"stock":0,"usdg":0})[k]-=v
                flows.setdefault(to,{"stock":0,"usdg":0})[k]+=v
    cons=ev["conservation"]
    # evidence snapshot deltas
    snapd={n:{k:int(cons["balancesEnd"][n][k])-int(cons["balancesStart"][n][k]) for k in ("stock","usdg")} for n in cons["balancesStart"]}
    mism=[]
    for n,dd in snapd.items():
        a=tracked.get(n) if n!="deployer" else None
        lf=flows.get(a,{"stock":0,"usdg":0}) if a else {"stock":0,"usdg":0}
        if n=="deployer": continue
        if lf!=dd: mism.append((n,dd,lf))
    untracked={a:f for a,f in flows.items() if a not in inv and (f["stock"] or f["usdg"])}
    sums={k:sum(f[k] for f in flows.values()) for k in ("stock","usdg")}
    # lens vs execution from the holder tx logs
    lens={}
    htx={v["tx"]:n for n,v in ev["holderTx"].items()}
    for bk in rc["blocks"]:
        for t in bk["txs"]:
            if t["tx"] in htx:
                n=htx[t["tx"]]; h=addr["holder"+n]; s=q=0
                for l in t["logs"]:
                    if l["topics"][0]!=TF: continue
                    fr="0x"+l["topics"][1][-40:]; to="0x"+l["topics"][2][-40:]; v=int(l["data"],16)
                    k="s" if l["address"].lower()==stock else ("q" if l["address"].lower()==USDG else None)
                    if k is None: continue
                    sg=(v if to==h else 0)-(v if fr==h else 0)
                    if k=="s": s+=sg
                    else: q+=sg
                L=ev["lensQuote"].get(n)
                lens[n]={"stockIn_fromLogs":s,"usdgNet_fromLogs":q,"lens":L,
                         "equal": (L is not None and s==int(L["baseBought"]) and q==int(L["claimAmount"])-int(L["strikePaid"])) if L else None,
                         "evidenceDeltaEqual": str(s)==ev["lensVsExecution"].get(n,{}).get("stockDelta",str(s)) and str(q)==ev["lensVsExecution"].get(n,{}).get("usdgDelta",str(q)),
                         "block_ts": bk["timestamp"]}
    # knock-out location
    ko={}
    pidA=rc["poolIds"]["A"].lower(); pidB=rc["poolIds"]["B"].lower()
    tlog={x["tx"]:x for x in rc["txlog"]}
    for bk in rc["blocks"]:
        for t in bk["txs"]:
            if not any(l["topics"][0]==KO for l in t["logs"]): continue
            for name,hk,pid in (("A",addr["hookA"],pidA),("B",addr["hookB"],pidB)):
                cnt=0
                for l in sorted(t["logs"],key=lambda l:int(l["logIndex"],16)):
                    if l["topics"][0]==SW and l["topics"][1].lower()==pid: cnt+=1; lastp=int(l["data"][2+64*2:2+64*3],16)
                    if l["topics"][0]==KO and l["address"].lower()==hk:
                        x=tlog[t["tx"]]; j=x["start"]+cnt-1
                        tg=(rc["targetsPre"] if x["phase"]=="pre" else rc["targetsPost"])[j]
                        dat=l["data"][2:]
                        ko[name]={"localBlock":bk["number"],"targetIndex":j,"phase":x["phase"],"targetPrice":str(tg[0]),"realBlock":tg[1],
                                  "claimFunded":int(dat[:64],16),"koSqrtPriceX96":str(int(dat[64:128],16)),"swapEventPrice":str(lastp)}
    out[d]={"txs":ntx,"failedTxs":failed,"snapshotVsLogFlowMismatches":mism,"untrackedNonzeroFlows":untracked,
            "sumOfLogFlows":sums,"lens":lens,"knockOut":ko,"evidenceConservationZero":cons["zero"]}
json.dump(out,open("receipts-check.json","w"),indent=1,default=str)
for d,v in out.items():
    print(d,"txs",v["txs"],"failed",len(v["failedTxs"]),"mism",v["snapshotVsLogFlowMismatches"],"untracked",v["untrackedNonzeroFlows"],"sum",v["sumOfLogFlows"])
    print("  lens",{n:(x["equal"],x["evidenceDeltaEqual"],x["stockIn_fromLogs"],x["usdgNet_fromLogs"]) for n,x in v["lens"].items()})
    print("  ko",v["knockOut"])
