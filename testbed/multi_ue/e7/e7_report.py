#!/usr/bin/env python3
"""Write FINAL/E7_RESULTS.md (one page: table + 5 factual bullets) from e7_analysis.py outputs.
Comparisons are worded from the 95 % CIs only: 'higher' if the CIs do not overlap, otherwise 'not clearly different'.
Usage: python3 e7_report.py --results results --labels labels_per_run.csv --manifest runs/manifest.csv --md ../../FINAL/E7_RESULTS.md
"""
import argparse
import json
from pathlib import Path

import pandas as pd


def ni(x):
    return "-" if pd.isna(x) else str(int(x))


def nf(x, d):
    return "-" if pd.isna(x) else f"{x:.{d}f}"


def fmt(r):
    return f"{nf(r.pr_auc, 3)} [{nf(r.ci_lo, 3)}, {nf(r.ci_hi, 3)}]"


def cmp(a, b, na, nb):
    if a is None or b is None:
        return f"{na} vs {nb}: n/a"
    if a.ci_lo > b.ci_hi:
        return f"{na} {fmt(a)} is higher than {nb} {fmt(b)} (CIs do not overlap)"
    if b.ci_lo > a.ci_hi:
        return f"{na} {fmt(a)} is lower than {nb} {fmt(b)} (CIs do not overlap)"
    return f"{na} {fmt(a)} and {nb} {fmt(b)} are not clearly different (CIs overlap)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True); ap.add_argument("--labels", required=True)
    ap.add_argument("--manifest", required=True); ap.add_argument("--md", required=True)
    a = ap.parse_args()
    res = pd.read_csv(Path(a.results) / "e7_results.csv")
    meta = json.load(open(Path(a.results) / "e7_meta.json"))
    lab = pd.read_csv(a.labels)
    man = pd.read_csv(a.manifest)
    man_ok = man[man.status == "ok"]

    def get(model_prefix, subset):
        x = res[(res.model.str.startswith(model_prefix)) & (res.subset == subset)]
        return x.iloc[0] if len(x) else None

    L = ["# E7 results: per-UE starvation-onset prediction on the multi-UE srsRAN testbed (first pass)", ""]
    L += [f"Setup: {int(man_ok.n_ues.iloc[0])} UEs on one gNB (ZMQ broker, slow-down x{man_ok.sd.iloc[0]}), "
          f"{man_ok.seed.nunique()} valid runs x {man_ok.minutes.iloc[0]} min wall, capacity {man_ok.cap_mbps_total_wall.iloc[0]} Mbps wall; "
          f"1 victim (steady 60-90 % of capacity) + aggressors (ramped 10-30 % / 80-200 %), victim rotated. "
          f"Label: delivered/offered < 0.5 with 2-bin hysteresis; onset 4 bins (1 s radio) ahead; 10-bin windows; "
          f"leave-one-run-out, GBT 3 seeds averaged, 95 % CI by resampling runs (200x). {meta['windows']} windows.", ""]
    L += ["| model | subset | onset windows | base rate | PR-AUC [95 % CI] | events caught @5 % FA | mean warning (s) |", "|---|---|---|---|---|---|---|"]
    for _, r in res.iterrows():
        L.append(f"| {r.model} | {r.subset} | {int(r.onset_windows)} | {r.base_rate:.4f} | {fmt(r)} | "
                 f"{ni(r.ev5_caught)}/{ni(r.ev5_events)} ({nf(100 * r.ev5_recall, 0)} %) | {nf(r.ev5_mean_warning_s, 2)} |")
    L += ["", "Notes: 'events caught @5 % FA' uses, per model and subset, the threshold at which alarms cover 5 % of non-onset windows "
          "(chosen on the pooled test predictions: an operating point, not a tuned model). Warning time is in radio time.", ""]

    v = lab[lab.role == "victim"]; ag = lab[lab.role == "aggressor"]
    novic = v[v.onset_events == 0]
    B = []
    B.append(f"Data: victims were starved in {v.starved_bins.sum() / max(v.bins.sum(), 1):.0%} of their bins with "
             f"{int(v.onset_events.sum())} onset events; aggressors {ag.starved_bins.sum() / max(ag.bins.sum(), 1):.0%} with "
             f"{int(ag.onset_events.sum())} events. {len(novic)} of {len(v)} victim series had no onset: with proportional-fair "
             f"scheduling a victim below ~67 % of capacity keeps >= 1/3 of the cell and cannot fall below ratio 0.5.")
    g6v, lav, rv = get("GBT a_6kpm", "victim"), get("load average", "victim"), get("random", "victim")
    g6a, laa = get("GBT a_6kpm", "aggressor"), get("load average", "aggressor")
    B.append("6 standard KPMs, victims: " + cmp(g6v, lav, "GBT", "load average") + f"; random = base rate {rv.base_rate:.3f}." if g6v is not None else "6-KPM GBT: n/a")
    B.append("6 standard KPMs, aggressors: " + cmp(g6a, laa, "GBT", "load average") + "." if g6a is not None else "aggressors: n/a")
    gd, gb = get("GBT b_6kpm_delay", "all"), get("GBT c_6kpm_buffer", "all")
    g6 = get("GBT a_6kpm", "all")
    B.append("Extra inputs (all UEs): " + cmp(gd, g6, "+delay", "6 KPMs") + "; " + cmp(gb, g6, "+buffer", "6 KPMs") + ".")
    pre = res[res.model.str.contains("unchanged") & (res.subset == "all")]
    if len(pre):
        B.append("Pre-trained models scored unchanged (all UEs): " + "; ".join(f"{r.model.replace(' [unchanged]', '')} {fmt(r)}" for _, r in pre.iterrows())
                 + f" (base rate {pre.base_rate.iloc[0]:.3f}). The TRACTOR deployed model (xapp_final/model.onnx) was not on the VM and is not included.")
    else:
        B.append("No pre-trained model was available on the VM (TRACTOR xapp_final/model.onnx missing).")
    B = B[:5]
    L += ["## Findings (first pass, no tuning on test data)", ""] + [f"- {b}" for b in B]
    L += ["", "Caveats: one emulated cell (ZMQ, slow-down x3, 8-vCPU VM), 10 runs; UL BLER through the multi-UE broker is "
          "33-50 % (single UE ~1 %), which changes ul_error_pct / ul_sinr relative to E6 and TRACTOR; dl/ul_mbps are per radio second."]
    Path(a.md).write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
