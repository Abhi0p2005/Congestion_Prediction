#!/usr/bin/env python3
"""Validate converted E7 runs. Usage: python3 e7_check.py --runs-dir runs --canon canonical [--md out.md]

Checks per run (PASS/FAIL):
  rows      every gNB report inside the run has one row per UE (edge bins excluded)
  gaps      no gaps in any UE series
  uncont    uncontended bins (total offered <= capacity, no HIGH phase in the last 20 bins): median ratio in 0.9-1.1
            for every UE with >= 20 such bins
  victim    the victim is starved (ratio < 0.5) in some bins while an aggressor is in a HIGH phase, and has onsets
  outage    no UE with offered traffic but 0 bytes delivered for >= 12 consecutive bins (dead bearer)
  mapping   every RNTI mapped with corr >= 0.6 and gNB/UE byte agreement in 0.8-1.3; no unmapped RNTI
Also lists starved bins (2-bin hysteresis) and onsets per UE.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e7_labels import label_series, events  # noqa: E402


def check_run(row, canon_dir):
    run = row["run"]; f = Path(canon_dir) / f"e7_{run}.csv"; mj = Path(canon_dir) / f"{run}_mapping.json"
    if not f.exists():
        return dict(run=run, error="no canonical file"), []
    d = pd.read_csv(f); mp = json.load(open(mj))
    n = int(row["n_ues"]); sd = float(row["sd"]); cap = float(row["cap_mbps_total_wall"])
    res = dict(run=run, seed=int(row["seed"]), victim=f"UE{int(row['victim_ue'])}", victim_pct=row["victim_pct"])
    # rows per report
    lo = d.groupby("ue_id").bin.min().max() + 2; hi = d.groupby("ue_id").bin.max().min() - 2
    inner = d[(d.bin >= lo) & (d.bin <= hi)]
    per = inner.groupby("bin").ue_id.nunique()
    allbins = np.arange(lo, hi + 1)
    missing = int((per.reindex(allbins).fillna(0) < n).sum())
    res["reports"] = len(allbins); res["reports_missing_a_UE"] = missing
    res["rows_ok"] = missing == 0
    # gaps
    gaps = {i: int((np.diff(g.bin.values) > 1).sum()) for i, g in d.groupby("ue_id")}
    res["gaps"] = gaps; res["gaps_ok"] = sum(gaps.values()) == 0
    # uncontended
    d["ratio"] = d.dl_served_bytes / d.dl_offered_bytes
    tot_off = d.groupby("bin").dl_offered_bytes.transform("sum")
    cap_bytes = cap * 1e6 / 8 * 0.25 * sd
    # uncontended = total offered <= capacity and no UE in a HIGH phase during the last 20 bins (queues drained)
    hb = np.sort(d[d.phase_kind == "high"].bin.unique())
    def recent_high(b):
        i = np.searchsorted(hb, b, side="right")
        return i > 0 and b - hb[i - 1] <= 20
    calm = np.array([not recent_high(b) for b in d.bin.values])
    unc = d[(tot_off <= 1.0 * cap_bytes).values & calm]
    med = {i: round(float(g.ratio.median()), 3) for i, g in unc.groupby("ue_id") if len(g) >= 20}
    res["uncontended_bins"] = {i: int(len(g)) for i, g in unc.groupby("ue_id")}; res["uncontended_median_ratio"] = med
    res["uncont_ok"] = all(0.9 <= v <= 1.1 for v in med.values())     # no UE with >= 20 uncontended bins -> n/a (pass)
    res["uncont_na"] = not med
    # victim during aggressor HIGH
    v = int(row["victim_ue"])
    agg_high = set(d[(d.ue_id != v) & (d.phase_kind == "high")].bin)
    vd = d[d.ue_id == v].sort_values("bin")
    vh = vd[vd.bin.isin(agg_high)]
    res["victim_bins_in_agg_high"] = len(vh)
    res["victim_ratio_lt05_in_agg_high"] = round(float((vh.ratio < 0.5).mean()), 3) if len(vh) else None
    res["victim_min_ratio"] = round(float(vd.ratio.min()), 3)
    res["victim_ratio_p10_in_agg_high"] = round(float(vh.ratio.quantile(0.1)), 3) if len(vh) else None
    # user-plane outage: traffic offered but nothing delivered for >= 12 consecutive bins (3 s radio). A dead UE bearer
    # (e.g. srsUE RLC AM reassembly fault under heavy overload) would otherwise look like starvation.
    outage = {}
    for i, g in d.groupby("ue_id"):
        z = (g.sort_values("bin").dl_served_bytes.values == 0); cnt = best = 0
        for x in z:
            cnt = cnt + 1 if x else 0; best = max(best, cnt)
        outage[i] = best
    res["longest_zero_delivery_bins"] = outage
    res["outage_ok"] = max(outage.values()) < 12
    rlc = {}
    for i in range(1, n + 1):
        f2 = Path(canon_dir).parent / row["run"] / f"ue{i}_console_tail.log"
        if not f2.exists():
            f2 = Path(canon_dir).parent / "runs" / row["run"] / f"ue{i}_console_tail.log"
        rlc[i] = sum("Current SO larger" in l for l in open(f2, errors="replace")) if f2.exists() else None
    res["srsue_rlc_errors_in_console"] = rlc
    # labels per UE
    lab = []
    for i, g in d.groupby("ue_id"):
        g = g.sort_values("bin")
        st, on = label_series(g.bin.values, g.ratio.values)
        lab.append(dict(run=run, ue=f"UE{i}", role=g.role.iloc[0], bins=len(g), starved_bins=int(st.sum()),
                        starved_pct=round(100 * st.mean(), 1), onset_windows=int(on.sum()),
                        onset_events=len(events(g.bin.values, on)),
                        stall_bins_delay_gt200=int((g.dl_delay_ms > 200).sum())))
    vl = [x for x in lab if x["ue"] == f"UE{v}"][0]
    res["victim_ok"] = bool(len(vh) and (vh.ratio < 0.5).any() and vl["onset_events"] > 0)
    # mapping
    m = mp["mapping"]
    res["mapping"] = {r: f"UE{x['ue']} corr {x['corr']:.2f} bytes {x['bytes_gnb_over_ue']:.2f}" for r, x in m.items()}
    res["mapping_ok"] = (not mp["unmapped"]) and all(x["corr"] >= 0.6 and 0.8 <= x["bytes_gnb_over_ue"] <= 1.3 for x in m.values()) \
        and len({x["ue"] for x in m.values()}) == n
    res["offset_corr"] = round(mp["offset_corr"], 3); res["period_s"] = round(mp["period_s"], 3)
    res["ALL_OK"] = all(res[k] for k in ("rows_ok", "gaps_ok", "uncont_ok", "victim_ok", "mapping_ok", "outage_ok"))
    return res, lab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True); ap.add_argument("--canon", required=True)
    ap.add_argument("--md", default=None); ap.add_argument("--labels-csv", default=None)
    a = ap.parse_args()
    man = pd.read_csv(Path(a.runs_dir) / "manifest.csv")
    out, labs = [], []
    for _, row in man.iterrows():
        if str(row.get("status", "ok")) != "ok":
            out.append(dict(run=row["run"], error=f"status {row['status']}")); continue
        r, l = check_run(row, a.canon); out.append(r); labs += l
    md = ["# E7 check", ""]
    for r in out:
        md.append(f"## {r['run']}")
        if "error" in r:
            md.append(f"- ERROR: {r['error']}"); continue
        for k in ("rows_ok", "gaps_ok", "uncont_ok", "victim_ok", "mapping_ok", "outage_ok", "ALL_OK"):
            md.append(f"- **{k}**: {'PASS' if r[k] else 'FAIL'}" + (" (n/a: no uncontended bins in this run)" if k == "uncont_ok" and r.get("uncont_na") else ""))
        md.append("- details: " + "; ".join(f"{k}={v}" for k, v in r.items() if not k.endswith("_ok") and k not in ("run", "ALL_OK")))
        md.append("")
    md += ["## Starved bins and onsets per UE", "", "| run | UE | role | bins | starved bins | starved % | onset windows | onset events | delay>200 ms bins |",
           "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {x['run']} | {x['ue']} | {x['role']} | {x['bins']} | {x['starved_bins']} | {x['starved_pct']} | {x['onset_windows']} | "
           f"{x['onset_events']} | {x['stall_bins_delay_gt200']} |" for x in labs]
    txt = "\n".join(md); print(txt)
    if a.md:
        Path(a.md).parent.mkdir(parents=True, exist_ok=True); Path(a.md).write_text(txt + "\n")
    if a.labels_csv:
        pd.DataFrame(labs).to_csv(a.labels_csv, index=False)


if __name__ == "__main__":
    main()
