#!/usr/bin/env python3
"""Conference analysis (25 Nov): pooled controller tables with 30-s block-bootstrap 95 % CIs, per-seed stall time, TCP context.

Per-bin metrics exactly as closed_loop_analysis.py: send + recv merged on bin_abs (250 ms wall clock), first 15 s skipped,
stall = mean packet delay > 200 ms (bins with packets), loss = lost / (received + lost), goodput = received bytes / time.
Block bootstrap: every run is cut into 30-s blocks (120 bins); blocks are resampled with replacement (same number of
blocks, 2000 times) and the pooled metric recomputed -> 2.5 / 97.5 percentiles.
Tables
  steady cell (no cross traffic), seeds 1-4: none / reactive / bufrule / predictive from e6_tools_cap24/closed_loop_pooled_s1234_cap24,
    hybrid from e6_tools_conf/closed_loop_hybrid
  changing capacity (cross traffic), seeds 1-6: static16 / predictive / reactive / bufrule seeds 1-2 from e6_tools_cap24/cross_traffic_cap24,
    all five controllers seeds 3-6 from e6_tools_conf/cross_traffic_s3456, hybrid seeds 1-2 from e6_tools_conf/cross_traffic_hybrid_s12
  TCP context: e6_tools_conf/tcp_context (iperf3 JSON + 4 Hz pings)
Usage: python3 conf_analysis.py --out conf_results --md ../FINAL/CONF_RESULTS_tables.md
"""
import argparse
import glob
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

W = Path("/home/oran/Desktop/oran-work")
SKIP_BINS = int(15 / 0.25)
BLOCK = 120
NBOOT = 2000
RUN_RE = re.compile(r"cl_s(\d+)_(\w+?)_send\.csv$")


def load_run(send_csv):
    s = pd.read_csv(send_csv); r = pd.read_csv(send_csv.replace("_send.csv", "_recv.csv"))
    m = s.merge(r, on="bin_abs", how="left", suffixes=("", "_r"))
    m = m[m.bin_abs >= m.bin_abs.min() + SKIP_BINS].copy()
    m[["rx_bytes", "rx_pkts", "lost_pkts"]] = m[["rx_bytes", "rx_pkts", "lost_pkts"]].fillna(0)
    return m[["bin_abs", "mean_delay_ms", "rx_bytes", "rx_pkts", "lost_pkts", "offered_bytes_nominal"]].reset_index(drop=True)


def metrics(d):
    dl = d.mean_delay_ms.dropna()
    return dict(stall_pct=float((dl > 200).mean() * 100) if len(dl) else np.nan,
                p95_delay_ms=float(dl.quantile(0.95)) if len(dl) else np.nan,
                loss_pct=float(d.lost_pkts.sum() / max(d.rx_pkts.sum() + d.lost_pkts.sum(), 1) * 100),
                goodput_mbps=float(d.rx_bytes.sum() * 8 / (len(d) * 0.25) / 1e6))


def pooled_with_ci(runs, seed=0):
    blocks = [d.iloc[i:i + BLOCK] for d in runs for i in range(0, len(d), BLOCK)]
    point = metrics(pd.concat(runs, ignore_index=True))
    rng = np.random.default_rng(seed); bs = {k: [] for k in point}
    for _ in range(NBOOT):
        sel = rng.integers(0, len(blocks), len(blocks))
        m = metrics(pd.concat([blocks[i] for i in sel], ignore_index=True))
        for k, v in m.items():
            bs[k].append(v)
    out = {}
    for k, v in point.items():
        lo, hi = np.nanpercentile(bs[k], [2.5, 97.5])
        out[k] = v; out[k + "_lo"] = lo; out[k + "_hi"] = hi
    out["runs"] = len(runs); out["minutes"] = sum(len(d) for d in runs) * 0.25 / 60
    return out


def collect(sources):
    """sources: list of (folder, seeds set, controllers set) -> {controller: [(seed, run_df)]}"""
    res = {}
    for folder, seeds, ctls in sources:
        for f in sorted(glob.glob(str(W / folder / "cl_s*_send.csv"))):
            m = RUN_RE.search(Path(f).name)
            if not m:
                continue
            sd, c = int(m.group(1)), m.group(2)
            if sd in seeds and c in ctls:
                res.setdefault(c, []).append((sd, load_run(f), f"{folder}/{Path(f).name}"))
    return res


def table(name, runs_by_ctl, order):
    rows, per_seed = [], []
    for c in [x for x in order if x in runs_by_ctl]:
        rr = runs_by_ctl[c]
        o = pooled_with_ci([d for _, d, _ in rr]); o["controller"] = c; o["seeds"] = " ".join(str(s) for s in sorted(s for s, _, _ in rr))
        rows.append(o)
        for sd, d, f in rr:
            per_seed.append(dict(table=name, controller=c, seed=sd, file=f, **metrics(d)))
    return pd.DataFrame(rows), pd.DataFrame(per_seed)


def parse_ping(path):
    rtt, seqs = [], []
    for line in open(path, errors="replace"):
        m = re.search(r"icmp_seq=(\d+).*time=([\d.]+) ms", line)
        if m:
            seqs.append(int(m.group(1))); rtt.append(float(m.group(2)))
    sent = 0
    for line in open(path, errors="replace"):
        m = re.search(r"(\d+) packets transmitted, (\d+) received", line)
        if m:
            sent = int(m.group(1))
    if not sent and seqs:
        sent = max(seqs)
    return np.array(rtt), sent


def tcp_table():
    mf = W / "e6_tools_conf" / "tcp_context" / "manifest.csv"
    if not mf.exists():
        return pd.DataFrame()
    rows = []
    for _, r in pd.read_csv(mf).iterrows():
        d = W / "e6_tools_conf" / "tcp_context"
        try:
            j = json.load(open(d / r.iperf_json))
            gp = j["end"]["sum_received"]["bits_per_second"] / 1e6; retx = j["end"]["sum_sent"].get("retransmits")
        except Exception as ex:
            gp, retx = np.nan, f"iperf3 JSON unreadable: {ex}"
        rtt, sent = parse_ping(d / r.ping_txt); base, _ = parse_ping(d / r.base_ping_txt)
        lost = max(sent - len(rtt), 0)
        rows.append(dict(run=r.run, seed=r.seed, cc=r.cc, goodput_mbps=gp, retransmits=retx,
                         base_rtt_ms=float(np.median(base)) if len(base) else np.nan,
                         rtt_median_ms=float(np.median(rtt)) if len(rtt) else np.nan,
                         rtt_p95_ms=float(np.percentile(rtt, 95)) if len(rtt) else np.nan,
                         rtt_gt200_pct_of_replies=float((rtt > 200).mean() * 100) if len(rtt) else np.nan,
                         pings_sent=sent, pings_lost=lost,
                         rtt_gt200_or_lost_pct=float(((rtt > 200).sum() + lost) / max(sent, 1) * 100)))
    return pd.DataFrame(rows)


def fmt_ci(r, k, d=2):
    return f"{r[k]:.{d}f} [{r[k + '_lo']:.{d}f}, {r[k + '_hi']:.{d}f}]"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=str(W / "e6_tools_conf" / "conf_results"))
    ap.add_argument("--md", default=str(W / "FINAL" / "CONF_RESULTS_tables.md")); a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    steady = collect([("e6_tools_cap24/closed_loop_pooled_s1234_cap24", {1, 2, 3, 4}, {"none", "reactive", "bufrule", "predictive"}),
                      ("e6_tools_conf/closed_loop_hybrid", {1, 2, 3, 4}, {"hybrid"})])
    cross = collect([("e6_tools_cap24/cross_traffic_cap24", {1, 2}, {"static16", "predictive", "reactive", "bufrule"}),
                     ("e6_tools_conf/cross_traffic_s3456", {3, 4, 5, 6}, {"static16", "predictive", "reactive", "bufrule", "hybrid"}),
                     ("e6_tools_conf/cross_traffic_hybrid_s12", {1, 2}, {"hybrid"})])
    t1, p1 = table("steady", steady, ["none", "reactive", "bufrule", "predictive", "hybrid"])
    t2, p2 = table("cross", cross, ["static16", "reactive", "bufrule", "predictive", "hybrid"])
    t3 = tcp_table()
    t1.to_csv(out / "steady_cell_pooled.csv", index=False); t2.to_csv(out / "cross_traffic_pooled.csv", index=False)
    pd.concat([p1, p2]).to_csv(out / "per_seed.csv", index=False); t3.to_csv(out / "tcp_context.csv", index=False)
    L = ["# Conference tables (generated by e6_tools_conf/conf_analysis.py)", "",
         "Metrics as closed_loop_analysis.py (250 ms bins, first 15 s skipped, stall = delay > 200 ms). 95 % CI: 30-s block bootstrap (2000x).", ""]
    for name, t in (("Steady cell (no cross traffic), cap 24", t1), ("Changing capacity (cross traffic 6-10 Mbit/s bursts), cap 24", t2)):
        L += [f"## {name}", "", "| controller | runs (seeds) | minutes | stall time % | p95 delay ms | loss % | goodput Mbit/s |", "|---|---|---|---|---|---|---|"]
        for _, r in t.iterrows():
            L.append(f"| {r.controller} | {r.runs} ({r.seeds}) | {r.minutes:.1f} | {fmt_ci(r, 'stall_pct')} | {fmt_ci(r, 'p95_delay_ms', 0)} | "
                     f"{fmt_ci(r, 'loss_pct')} | {fmt_ci(r, 'goodput_mbps')} |")
        L.append("")
    for name, p in (("steady", p1), ("cross", p2)):
        if len(p):
            pv = p.pivot_table(index="seed", columns="controller", values="stall_pct")
            L += [f"## Stall time % per seed ({name})", "", "| seed | " + " | ".join(pv.columns) + " |", "|---|" + "---|" * len(pv.columns)]
            for sd, row in pv.iterrows():
                L.append(f"| {sd} | " + " | ".join("-" if pd.isna(v) else f"{v:.2f}" for v in row.values) + " |")
            L.append("")
    if len(t3):
        L += ["## TCP context (same cross-traffic schedule, one greedy TCP flow, 4 Hz pings)", "",
              "| run | cc | goodput Mbit/s | retransmits | base RTT ms | RTT median ms | RTT p95 ms | RTT > 200 ms (% of replies) | lost pings | RTT > 200 ms or lost (% of pings) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for _, r in t3.iterrows():
            L.append(f"| {r.run} | {r.cc} | {r.goodput_mbps:.2f} | {r.retransmits} | {r.base_rtt_ms:.1f} | {r.rtt_median_ms:.1f} | {r.rtt_p95_ms:.1f} | "
                     f"{r.rtt_gt200_pct_of_replies:.2f} | {r.pings_lost} | {r.rtt_gt200_or_lost_pct:.2f} |")
    Path(a.md).write_text("\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    main()
