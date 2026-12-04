#!/usr/bin/env python3
"""Verifier: recompute the README's per-day and comparison numbers from the builder's raw evidence (balancesStart/End,
premium, decision price) and the committed old evidence files, without using compare.py or comparison-run1.json.
Writes recompute.json in the current folder."""
import os
SD = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")) + os.sep
RES = os.path.abspath(os.path.join(SD, "..")) + os.sep
import json, glob, os
from fractions import Fraction as F
D=SD + "evidence/run1/"
RES=RES
def oldf(t,d):
    a=f"{RES}stock-floor-everyday/evidence/run1/{t}/{d}.json"
    return a if os.path.exists(a) else f"{RES}stock-floor-everyday-full/evidence/run1/{t}/{d}.json"
def price(sp,s0):
    x=F(sp*sp,1<<192); return x if s0 else 1/x
rows=[]
tot_sw=0; tot_mv=0
for f in sorted(glob.glob(D+"*.json")):
    m=json.load(open(f)); t,d=m["token"],m["day"]; o=json.load(open(oldf(t,d)))
    s0=o["stockIsCurrency0"]; dS=o["tokenMeta"]["stock"]["decimals"]; dQ=o["tokenMeta"]["quote"]["decimals"]
    c=m["conservation"]; st=c["balancesStart"]; en=c["balancesEnd"]
    dl=lambda n:(int(en[n]["stock"])-int(st[n]["stock"]), int(en[n]["usdg"])-int(st[n]["usdg"]))
    P=price(int(m["decisionMark"]["realSqrtPriceX96"]),s0); Po=price(int(m["bounds"] and json.load(open(SD + f"cache/path-{t}-{d}.json"))["opening"]["sqrtPriceX96"]),s0)
    lot=F(100*10**dS)*Po/10**dQ
    v=lambda p:(F(p[0])*P+p[1])/10**dQ
    hA,hB=v(dl("holderA")),v(dl("holderB")); wA,wB,pl=v(dl("writerA")),v(dl("writerB")),v(dl("plainLP"))
    premA=F(int(m["premium"]["A"]),10**dQ); premB=F(int(m["premium"]["B"]),10**dQ)
    consum=[sum(int(en[n][k])-int(st[n][k]) for n in st) for k in ("stock","usdg")]
    s=o["summaryRow"]; ex=o["rational"].get("exits",{})
    Pold=price(int(o["decision"]["markSqrtPriceX96"]),s0)
    r=dict(t=t,d=d,out=m["outcome"],oldout=s["outcome"],premA=float(premA),premB=float(premB),hA=float(hA),hB=float(hB),AB=float(hA-hB),ABbp=float((hA-hB)/lot*10000),
           wA=float(wA-pl),wB=float(wB-pl),cons=consum,swaps=m["realSwaps"],moves=m["replayCounters"]["swapsReplayed"],
           mAB=m["replayCounters"]["mismatchAB"],mAP=m["replayCounters"]["mismatchAP"],off=m["replayCounters"]["offTarget"],
           bidEq=m["bidMark"]["equal"],decEq=m["decisionMark"]["equal"] and m["decisionMark"]["plainEqual"] and m["decisionMark"]["hookBEqual"],
           tickEq=m["bidMark"]["localTick"]==m["bidMark"]["realTick"] and m["decisionMark"]["localTick"]==m["decisionMark"]["realTick"],
           lot=float(lot), samePrice=P==Pold, oldsteps=o["pathReplay"]["steps"],
           dPremA=float(premA)-s["premiumA"]/10**dQ, dPremB=float(premB)-s["premiumB"]/10**dQ,
           dHA=float(hA)-float(s["holderA_USDG"]), dHB=float(hB)-float(s["holderB_USDG"]),
           dAB=float(hA-hB)-(float(s["holderA_USDG"])-float(s["holderB_USDG"])),
           dWA=float(wA-pl)-float(s["writerA_vsPlain_USDG"]), dWB=float(wB-pl)-float(s["writerB_vsPlain_USDG"]),
           resid=m["hookResidualClaims"], bidTsMod=m["bounds"]["bidTs"]%86400, decTsMod=m["bounds"]["decisionTs"]%86400,
           oldA=float(s["writerA_vsPlain_USDG"]))
    if ex:
        r["wAown"]=float(wA - ((F(int(ex["netA"][0]))*Pold+int(ex["netA"][1]))/10**dQ)); r["wBown"]=float(wB-((F(int(ex["netB"][0]))*Pold+int(ex["netB"][1]))/10**dQ))
        r["plown"]=float(pl-((F(int(ex["netPlain"][0]))*Pold+int(ex["netPlain"][1]))/10**dQ))
    # delivered
    oh=o["rational"].get("holder",{})
    for n,k in (("A","hookA"),("B","twinB")):
        ds,dq=dl("holder"+n); od=oh.get(k,{})
        r["dStock"+n]=(ds-int(od.get("stock",0)))/10**dS; r["dUsdgEx"+n]=(dq+int(m["premium"][n])-int(od.get("usdg",0)))/10**dQ
    ko=o.get("knockOut") or {}
    if ko: 
        cf=ko.get("claimFundedA"); r["oldClaim"]=cf
        # my claim: holder B on KO days claims; holder B usdg delta + premium
        r["myClaimB"]=dl("holderB")[1]+int(m["premium"]["B"])
    r["lotRel"]=int(o["range"]["lotLiquidity"])/int(m["lotLiquidity"])-1
    rows.append(r); tot_sw+=r["swaps"]; tot_mv+=r["moves"]
print("total swaps",tot_sw,"moves",tot_mv)
for r in rows:
    print(f"{r['t']} {r['d']} {r['out']}/{r['oldout']} pA {r['premA']:.4f} pB {r['premB']:.4f} hA {r['hA']:.4f} hB {r['hB']:.4f} AB {r['AB']:.4f} {r['ABbp']:.3f} wA {r['wA']:.4f} wB {r['wB']:.4f} cons {r['cons']} mAB {r['mAB']} mAP {r['mAP']} off {r['off']} bid/dec/tick {r['bidEq']}/{r['decEq']}/{r['tickEq']} sameP {r['samePrice']} steps {r['oldsteps']} bidTs {r['bidTsMod']} decTs {r['decTsMod']} resid {r['resid']}")
print()
for r in rows:
    print(f"{r['t']} {r['d']} dPremA {r['dPremA']:+.4f} ({r['dPremA']/r['lot']*1e4:+.4f}bp) dPremB {r['dPremB']:+.4f} ({r['dPremB']/r['lot']*1e4:+.4f}bp) dHA {r['dHA']:+.4f} dHB {r['dHB']:+.4f} dAB {r['dAB']:+.4f} ({r['dAB']/r['lot']*1e4:+.4f}bp) dWA {r['dWA']:+.4f} ({r['dWA']/r['lot']*1e4:+.2f}bp) dWB {r['dWB']:+.4f} ({r['dWB']/r['lot']*1e4:+.2f}bp) oldA {r['oldA']:+.4f} dStockA {r['dStockA']:+.2e} dStockB {r['dStockB']:+.2e} dUsdgA {r['dUsdgExA']:+.6f} dUsdgB {r['dUsdgExB']:+.6f} own A/B/P {r.get('wAown',0):+.3f}/{r.get('wBown',0):+.3f}/{r.get('plown',0):+.3f} claim {r.get('myClaimB')} old {r.get('oldClaim')} lotRel {r['lotRel']:.3e}")
ko=[r for r in rows if r['out']=='knockOut']
import statistics as S
print("KO mean dWA bp",S.mean(r['dWA']/r['lot']*1e4 for r in ko),"USDG",S.mean(r['dWA'] for r in ko), "range bp", min(r['dWA']/r['lot']*1e4 for r in ko), max(r['dWA']/r['lot']*1e4 for r in ko))
print("KO mean dWB bp",S.mean(r['dWB']/r['lot']*1e4 for r in ko))
nk=[r for r in rows if r['out']!='knockOut']
print("nonKO max |dWA| bp",max(abs(r['dWA']/r['lot']*1e4) for r in nk),max(abs(r['dWB']/r['lot']*1e4) for r in nk))
print("prem diff ranges A",min(r['dPremA'] for r in rows),max(r['dPremA'] for r in rows),"B",min(r['dPremB'] for r in rows),max(r['dPremB'] for r in rows))
print("prem bp A",min(r['dPremA']/r['lot']*1e4 for r in rows),max(r['dPremA']/r['lot']*1e4 for r in rows),"B",min(r['dPremB']/r['lot']*1e4 for r in rows),max(r['dPremB']/r['lot']*1e4 for r in rows))
print("dAB bp",min(r['dAB']/r['lot']*1e4 for r in rows),max(r['dAB']/r['lot']*1e4 for r in rows))
print("lotRel",min(r['lotRel'] for r in rows),max(r['lotRel'] for r in rows))
print("own diffs nonKO",[(r['t'],r['d'],round(r.get('wAown',0),2),round(r.get('plown',0),2)) for r in nk])
print("oldsteps",sorted(set(r['oldsteps'] for r in rows)))
json.dump(rows,open("recompute.json","w"),indent=1,default=str)
