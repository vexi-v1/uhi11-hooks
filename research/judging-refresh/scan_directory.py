#!/usr/bin/env python3
"""Scan the public UHI hook directory export for prior art close to RangeCall/FloorRange on
tokenised stocks / RWA / market hours / options.

Usage: python3 -I scan_directory.py <hook_directory.csv> <hook_directory.md> <out.json>
The two inputs are the files at
https://github.com/AtriumAcademy/UHI-Hook-Data (commit 9c2faeb267778f07de8430ea0ca98b29134df630).
Matching is by regular expression over Name + Description + Tags (CSV) and over each project's
full section in the Markdown export. It is a recall-oriented screen; every hit must be read by hand.
"""
import csv, hashlib, json, re, sys

csv_path, md_path, out_path = sys.argv[1:4]

CLASSES = {
    "stock": r"tokeni[sz]ed (stock|equit)|\bstocks?\b|equit(y|ies)|xstock|\bnvda\b|\btsla\b|\baapl\b|\bqqq\b|\bspy\b|robinhood|backed\.fi|dinari|ondo",
    "rwa": r"\brwa\b|real[- ]world asset",
    "market_hours": r"market[- ]hours|trading hours|market (open|close)|after[- ]hours|weekend|\bsession\b|nyse|nasdaq|circuit breaker",
    "options": r"\boptions?\b(?! to)|\bcalls?\b option|covered call|\bput\b|strike|expir|american option|european option|exercis",
    "lp_sells_range": r"sell range|range order|limit order|take[- ]profit|one[- ]sided|single[- ]sided",
}

def h(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

rows = list(csv.DictReader(open(csv_path, encoding="utf-8")))
md = open(md_path, encoding="utf-8").read()
# split markdown into sections by level-2 headings
# A project section starts at "# <Name>" whose next non-empty line begins with "Description:"
# (question headings inside a project are also "# ..." but are not followed by "Description:").
sections = {}
starts = [m for m in re.finditer(r"^# (.+?)\n\s*\n?Description:", md, flags=re.M)]
for i, m in enumerate(starts):
    end = starts[i + 1].start() if i + 1 < len(starts) else len(md)
    sections.setdefault(m.group(1).strip(), md[m.start():end])

hits = []
for r in rows:
    name = (r.get("Name") or "").strip()
    short = " ".join([name, r.get("Description") or "", r.get("Tags") or ""])
    full = short + " " + sections.get(name, "")
    cls_short = {k: bool(re.search(v, short, re.I)) for k, v in CLASSES.items()}
    cls_full = {k: bool(re.search(v, full, re.I)) for k, v in CLASSES.items()}
    asset = cls_full["stock"] or cls_full["rwa"]
    deriv = cls_full["options"]
    if (asset and (deriv or cls_full["market_hours"] or cls_full["lp_sells_range"])) or cls_short["stock"] or (cls_short["rwa"] and cls_short["options"]):
        hits.append({
            "name": name,
            "cohort": r.get("Cohort"),
            "prize": r.get("Prize") or "",
            "tags": r.get("Tags") or "",
            "description": (r.get("Description") or "")[:400],
            "classes_in_short_fields": [k for k, v in cls_short.items() if v],
            "classes_in_full_section": [k for k, v in cls_full.items() if v],
            "has_md_section": name in sections,
        })

out = {
    "inputs": {"csv_sha256": h(csv_path), "md_sha256": h(md_path), "csv_rows": len(rows), "md_sections": len(sections),
               "source": "https://github.com/AtriumAcademy/UHI-Hook-Data @ 9c2faeb267778f07de8430ea0ca98b29134df630"},
    "regex_classes": CLASSES,
    "selection_rule": "(stock or rwa in full text) and (options or market_hours or lp_sells_range in full text); or stock in short fields; or rwa+options in short fields",
    "hit_count": len(hits),
    "hits": sorted(hits, key=lambda x: (x["cohort"] or "", x["name"])),
}
json.dump(out, open(out_path, "w"), indent=1)
print(len(rows), len(sections), len(hits))
