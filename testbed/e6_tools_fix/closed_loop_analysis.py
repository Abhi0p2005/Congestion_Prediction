#!/usr/bin/env python3
"""Compare the closed-loop controllers (none / reactive / predictive / bufrule) from the traffic logs.

For every *_send.csv in the folder (with its *_recv.csv), per 250 ms bin:
  demand = what the application wanted to send (schedule), sent = what was actually sent (after control),
  received = what reached the UE, delay = mean one-way packet delay, loss = packets lost.
Metrics per controller (all runs of that controller pooled):
  stall time      share of time the UE's packets waited > 200 ms (queueing the user notices; video would stall)
  p95 delay       95th percentile of the per-bin delay
  loss            lost / (received + lost) packets
  goodput         mean received rate (Mbit/s)
  demand served   received / demand
  starved (demand) share of bins with received / demand < 0.5 (capacity-limited; control cannot remove this)
  back-offs       number of rate halvings
Usage: python3 closed_loop_analysis.py <folder> [--out closed_loop_summary.csv] [--skip-s 15]
"""
import argparse, glob
from pathlib import Path
import numpy as np, pandas as pd

ap = argparse.ArgumentParser(); ap.add_argument("folder"); ap.add_argument("--out", default="closed_loop_summary.csv")
ap.add_argument("--skip-s", type=float, default=15.0, help="ignore the first seconds of each run (warm-up)")
a = ap.parse_args()
rows = []
for sf in sorted(glob.glob(str(Path(a.folder) / "*_send.csv"))):
    rf = sf.replace("_send.csv", "_recv.csv")
    if not Path(rf).exists():
        continue
    s, r = pd.read_csv(sf), pd.read_csv(rf)
    if "control" not in s:
        continue
    m = s.merge(r, on="bin_abs", how="left", suffixes=("", "_r"))
    m = m[m.bin_abs >= m.bin_abs.min() + a.skip_s / 0.25]
    m[["rx_bytes", "rx_pkts", "lost_pkts"]] = m[["rx_bytes", "rx_pkts", "lost_pkts"]].fillna(0)
    m["run"] = Path(sf).stem.replace("_send", "")
    if (m.control == "static").all():                      # label each speed limit separately, e.g. static16
        cap = Path(sf).stem.split("static")[-1].split("_")[0]; m["control"] = "static" + cap
    rows.append(m)
d = pd.concat(rows, ignore_index=True)
out = []
for c, g in d.groupby("control"):
    dl = g.mean_delay_ms.dropna()
    halvings = 0 if str(c).startswith("static") else int(((g.m.diff() < -1e-9)).sum())
    out.append({"controller": c, "runs": g.run.nunique(), "minutes": len(g) * 0.25 / 60,
                "stall_time_pct": float((dl > 200).mean() * 100), "p95_delay_ms": float(dl.quantile(0.95)),
                "median_delay_ms": float(dl.median()),
                "loss_pct": float(g.lost_pkts.sum() / max(g.rx_pkts.sum() + g.lost_pkts.sum(), 1) * 100),
                "goodput_mbps": float(g.rx_bytes.sum() * 8 / (len(g) * 0.25) / 1e6),
                "demand_served_pct": float(g.rx_bytes.sum() / max(g.offered_bytes_nominal.sum(), 1) * 100),
                "starved_vs_demand_pct": float((g.rx_bytes / g.offered_bytes_nominal.clip(lower=1) < 0.5).mean() * 100),
                "backoffs": halvings, "mean_rate_factor": float(g.m.mean())})
res = pd.DataFrame(out).set_index("controller").reindex([x for x in ["none", "reactive", "bufrule", "predictive", "hybrid"] if x in set(d.control)]
                                                         + sorted(x for x in set(d.control) if x.startswith("static")))
pd.set_option("display.width", 200)
print(res.round(2).to_string()); res.to_csv(Path(a.folder) / a.out)
