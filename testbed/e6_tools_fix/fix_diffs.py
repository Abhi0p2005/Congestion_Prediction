#!/usr/bin/env python3
"""Direct differences between controllers, all from the NEW (fixed-reader, same-session) runs (27 Nov).
Overlapping CIs do not decide a comparison, so the difference A - B gets its own 95 % 30-s block-bootstrap CI:
  unpaired: blocks of A and of B resampled independently;
  paired:   blocks indexed by (seed, block number) resampled jointly for A and B (same seed = same cross traffic / load pattern).
Writes FINAL/fix_diffs.json and prints a markdown table (inserted into FIXREADER_RESULTS.md by the caller)."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

K = Path(__file__).resolve().parent; F = K.parent / "FINAL"
spec = importlib.util.spec_from_file_location("fc", K / "fix_compare_v2.py"); FC = importlib.util.module_from_spec(spec); spec.loader.exec_module(FC)
NBOOT = 2000


def blocks_by_seed(runs, block):
    return {r["seed"]: [r["d"].iloc[i:i + block] for i in range(0, len(r["d"]), block)] for r in runs}


def diff_ci(A, B, metric, key, block, seed=0):
    a, b = blocks_by_seed(A, block), blocks_by_seed(B, block)
    val = lambda bl: metric(pd.concat(bl, ignore_index=True))[key]
    point = val([x for v in a.values() for x in v]) - val([x for v in b.values() for x in v])
    rng = np.random.default_rng(seed)
    fa, fb = [x for v in a.values() for x in v], [x for v in b.values() for x in v]
    un = [val([fa[i] for i in rng.integers(0, len(fa), len(fa))]) - val([fb[i] for i in rng.integers(0, len(fb), len(fb))]) for _ in range(NBOOT)]
    idx = [(s, i) for s in sorted(set(a) & set(b)) for i in range(min(len(a[s]), len(b[s])))]
    pa = []
    for _ in range(NBOOT):
        sel = [idx[j] for j in rng.integers(0, len(idx), len(idx))]
        pa.append(val([a[s][i] for s, i in sel]) - val([b[s][i] for s, i in sel]))
    lo_u, hi_u = np.percentile(un, [2.5, 97.5]); lo_p, hi_p = np.percentile(pa, [2.5, 97.5])
    wins = sum(metric(pd.concat(a[s]))[key] > metric(pd.concat(b[s]))[key] for s in set(a) & set(b))
    ties = sum(metric(pd.concat(a[s]))[key] == metric(pd.concat(b[s]))[key] for s in set(a) & set(b))
    return dict(point=point, unpaired=[lo_u, hi_u], paired=[lo_p, hi_p], seeds=len(set(a) & set(b)), a_higher=int(wins), ties=int(ties))


def main():
    S = FC.single_ue()
    _, _, e2runs = FC.e2_tables()
    new = lambda runs, c: [dict(seed=r["seed"], d=r.get("df", r.get("w"))) for r in runs if r["ctl"] == c and r["reader"] == "new"]
    E2B = FC.EA.BLOCK if hasattr(FC.EA, "BLOCK") else 30
    comps = [("cross", "static16", "predictive", "stall_pct"), ("cross", "static16", "hybrid", "stall_pct"),
             ("cross", "reactive", "predictive", "stall_pct"), ("cross", "bufrule", "predictive", "stall_pct"),
             ("cross", "predictive", "static16", "goodput_mbps"),
             ("steady", "reactive", "predictive", "stall_pct"), ("steady", "bufrule", "predictive", "stall_pct"),
             ("e2", "reactive", "predictive", "starved_pct"), ("e2", "reactive", "hybrid", "starved_pct"), ("e2", "predictive", "hybrid", "starved_pct")]
    out, L = [], ["| table | A - B | metric | difference | 95 % CI unpaired | 95 % CI paired by seed | seeds where A > B (ties) | separated? |", "|---|---|---|---|---|---|---|---|"]
    for t, A, B, k in comps:
        if t == "e2":
            ra, rb, met, blk = new(e2runs, A), new(e2runs, B), FC.EA.metrics, E2B
        else:
            ra, rb, met, blk = new(S[t], A), new(S[t], B), FC.CA.metrics, FC.CA.BLOCK
        if not ra or not rb:
            continue
        r = diff_ci(ra, rb, met, k, blk); r.update(table=t, A=A, B=B, metric=k); out.append(r)
        sep = "yes (both)" if r["unpaired"][0] > 0 and r["paired"][0] > 0 else ("paired only" if r["paired"][0] > 0 else "no")
        if r["unpaired"][1] < 0 and r["paired"][1] < 0:
            sep = "yes (both, A lower)"
        L.append(f"| {t} | {A} - {B} | {k} | {r['point']:+.2f} | [{r['unpaired'][0]:+.2f}, {r['unpaired'][1]:+.2f}] | "
                 f"[{r['paired'][0]:+.2f}, {r['paired'][1]:+.2f}] | {r['a_higher']} of {r['seeds']} ({r['ties']}) | {sep} |")
        print(L[-1], flush=True)
    json.dump(out, open(F / "fix_diffs.json", "w"), indent=1)
    (F / "fix_diffs_table.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
