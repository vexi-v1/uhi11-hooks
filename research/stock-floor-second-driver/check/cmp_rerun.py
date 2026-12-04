#!/usr/bin/env python3
"""Verifier: field-by-field comparison of the verifier's re-run (rerun/) with the builder's evidence/run1."""
import os
SD = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")) + os.sep
RES = os.path.abspath(os.path.join(SD, "..")) + os.sep
import json,sys
R=SD + "evidence/run1/"
def flat(o,p=""):
    if isinstance(o,dict):
        for k,v in o.items(): yield from flat(v,f"{p}.{k}" if p else k)
    elif isinstance(o,list):
        for i,v in enumerate(o): yield from flat(v,f"{p}[{i}]")
    else: yield p,o
for d in ["SPCX-2026-08-04","SPCX-2026-11-23","NVDA-2026-11-23","SPCX-2026-08-06"]:
    a=dict(flat(json.load(open(R+d+".json")))); b=dict(flat(json.load(open("rerun/"+d+".json"))))
    diff=sorted(k for k in set(a)|set(b) if a.get(k)!=b.get(k))
    print(d,len(a),"fields; differing:",diff)
