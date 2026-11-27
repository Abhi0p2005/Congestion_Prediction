#!/usr/bin/env python3
"""FINAL/CONF_RESULTS.md = generated tables (conf_analysis.py) + 6 factual bullets worded from the numbers only
('lower' only if the 95 % CIs do not overlap; per-seed counts). Usage: python3 conf_report.py"""
from pathlib import Path

import pandas as pd

W = Path("/home/oran/Desktop/oran-work"); R = W / "e6_tools_conf" / "conf_results"
st = pd.read_csv(R / "steady_cell_pooled.csv").set_index("controller")
cr = pd.read_csv(R / "cross_traffic_pooled.csv").set_index("controller")
ps = pd.read_csv(R / "per_seed.csv")
tcp = pd.read_csv(R / "tcp_context.csv") if (R / "tcp_context.csv").stat().st_size > 1 else pd.DataFrame()


def ci(t, c, k="stall_pct", d=2):
    if c not in t.index:
        return "n/a"
    r = t.loc[c]
    return f"{r[k]:.{d}f} % [{r[k + '_lo']:.{d}f}, {r[k + '_hi']:.{d}f}]" if k != "goodput_mbps" else f"{r[k]:.2f} Mbit/s [{r[k + '_lo']:.2f}, {r[k + '_hi']:.2f}]"


def cmp(t, a, b, k="stall_pct"):
    if a not in t.index or b not in t.index:
        return f"{a} vs {b}: n/a"
    A, B = t.loc[a], t.loc[b]
    if A[k + "_hi"] < B[k + "_lo"]:
        rel = "lower than"
    elif A[k + "_lo"] > B[k + "_hi"]:
        rel = "higher than"
    else:
        rel = "not clearly different from (CIs overlap)"
    return f"{a} {ci(t, a, k)} is {rel} {b} {ci(t, b, k)}"


def seeds_better(table, a, b):
    p = ps[ps.table == table].pivot_table(index="seed", columns="controller", values="stall_pct")
    if a not in p or b not in p:
        return "n/a"
    q = p[[a, b]].dropna()
    return f"{int((q[a] < q[b]).sum())} of {len(q)} seeds"


B = []
B.append("Steady cell (seeds 1-4): " + cmp(st, "predictive", "none") + "; " + cmp(st, "hybrid", "predictive")
         + f"; hybrid had lower stall time than predictive in {seeds_better('steady', 'hybrid', 'predictive')}.")
B.append("Changing capacity (seeds 1-6): " + cmp(cr, "predictive", "static16") + f"; predictive below static16 in {seeds_better('cross', 'predictive', 'static16')}.")
if "predictive" in cr.index and "static16" in cr.index:
    B.append("Cost of predictive vs the fixed limit under changing capacity: loss " + ci(cr, "predictive", "loss_pct") + " vs "
             + ci(cr, "static16", "loss_pct") + "; goodput " + ci(cr, "predictive", "goodput_mbps") + " vs " + ci(cr, "static16", "goodput_mbps") + ".")
B.append("Hybrid (model alarm OR observed stall) under changing capacity: " + cmp(cr, "hybrid", "predictive") + "; "
         + cmp(cr, "hybrid", "static16") + f"; hybrid below predictive in {seeds_better('cross', 'hybrid', 'predictive')}.")
B.append("Reacting after the stall is visible: steady " + cmp(st, "reactive", "predictive") + "; changing capacity " + cmp(cr, "reactive", "predictive") + ".")
if len(tcp):
    g = tcp.groupby("cc").agg(goodput=("goodput_mbps", "mean"), gt200=("rtt_gt200_or_lost_pct", "mean"), base=("base_rtt_ms", "median"),
                              p95=("rtt_p95_ms", "mean"))
    B.append("TCP context (same bursts, one greedy flow, seeds 1-2; RTT from 4 Hz pings, a different metric from the UDP packet delay): "
             + "; ".join(f"{cc}: goodput {r.goodput:.1f} Mbit/s, RTT > 200 ms (or lost) {r.gt200:.1f} % of pings, p95 RTT {r.p95:.0f} ms (base RTT {r.base:.0f} ms)"
                         for cc, r in g.iterrows()) + ".")
else:
    B.append("TCP context: not available (session d did not produce results; see FINAL/conf_master.log).")
tables = (W / "FINAL" / "CONF_RESULTS_tables.md").read_text().split("\n", 1)[1]
L = ["# Conference results: closed loop on the single-UE srsRAN testbed (cap 24 Mbit/s, real time)", "",
     "Controllers act at the traffic source (the sender backs off), not inside the RAN. Same back-off rule for every controller "
     "(halve the rate factor, at most once per second, floor 0.1; +0.025 per 250 ms). Stall = mean packet delay > 200 ms.", "",
     "## Findings (worded from the CIs; no tuning on these runs)", ""] + [f"- {b}" for b in B[:6]] + ["",
     "Caveats: one emulated cell (ZMQ, single UE, 8-vCPU VM), 2-6 seeds x 6 min per controller; seeds 1-2 of the original four "
     "cross-traffic controllers come from the cap-24 session of 25 Nov 12:38, seeds 3-6 and all hybrid runs from 25 Nov 17:40-21:xx; "
     "in closed-loop seeds 3-4 (cap 24) the alarms came from a leftover predictor of the preceding session (same model and threshold, "
     "see RESULTS_SUMMARY.md); the VM froze at 19:43 during cross-traffic seed 6 (that run was discarded and re-run).", "", tables]
(W / "FINAL" / "CONF_RESULTS.md").write_text("\n".join(L) + "\n")
print("\n".join(L[:12 + 6]))
