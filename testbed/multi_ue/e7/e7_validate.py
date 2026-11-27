#!/usr/bin/env python3
"""Validate E7 attempts after conversion and list seeds that must be re-run.

An attempt (manifest row) is VALID if: status == ok, its canonical file exists, all n_ues UEs are mapped, and no UE has
>= 12 consecutive bins with offered > 0 but 0 bytes delivered (dead bearer / user-plane outage).
--mark   rewrites status of invalid attempts to invalid_<reason> (the manifest is backed up once to
         manifest.before_validate.csv; nothing is deleted).
Prints one line per seed WITHOUT a valid attempt:  RETRY <seed> <victim_ue> <n_failed_attempts>
Usage: python3 e7_validate.py --runs-dir runs --canon canonical [--mark]
"""
import argparse
import shutil
from pathlib import Path

import pandas as pd


def attempt_problem(row, canon):
    st = str(row["status"])
    if st != "ok":
        return None if st.startswith("invalid") else f"status_{st}"
    f = Path(canon) / f"e7_{row['run']}.csv"
    if not f.exists():
        return "no_canonical"
    d = pd.read_csv(f)
    if d.ue_id.nunique() < int(row["n_ues"]):
        return f"only_{d.ue_id.nunique()}_UEs_mapped"
    for i, g in d.groupby("ue_id"):
        z = (g.sort_values("bin").dl_served_bytes.values == 0); run = best = 0
        for x in z:
            run = run + 1 if x else 0; best = max(best, run)
        if best >= 12:
            return f"outage_UE{i}_{best}bins"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True); ap.add_argument("--canon", required=True); ap.add_argument("--mark", action="store_true")
    ap.add_argument("--expect-seeds", default="", help="e.g. '1 2 3': seeds that must exist; missing ones are listed as RETRY with victim (p-1)%%n+1")
    ap.add_argument("--n-ues", type=int, default=3)
    a = ap.parse_args()
    mf = Path(a.runs_dir) / "manifest.csv"
    man = pd.read_csv(mf, dtype=str)
    probs = [attempt_problem(r, a.canon) for _, r in man.iterrows()]
    if a.mark:
        bk = Path(a.runs_dir) / "manifest.before_validate.csv"
        if not bk.exists():
            shutil.copy(mf, bk)
        for k, p in enumerate(probs):
            if p:
                man.loc[k, "status"] = f"invalid_{p}"
        man.to_csv(mf, index=False)
    for k, p in enumerate(probs):
        r = man.iloc[k]
        print(f"ATTEMPT {r['run']} seed {r['seed']} victim UE{r['victim_ue']}: " + ("valid" if p == "" else (str(r['status']) if p is None else f"INVALID {p}")))
    have = set(man.seed)
    for p, s in enumerate(a.expect_seeds.split(), start=1):
        if s not in have:
            print(f"RETRY {s} {(p - 1) % a.n_ues + 1} 0")
    for s, g in man.groupby("seed", sort=False):
        ok = [probs[k] == "" for k in g.index]
        if not any(ok):
            print(f"RETRY {s} {g.victim_ue.iloc[0]} {len(g)}")


if __name__ == "__main__":
    main()
