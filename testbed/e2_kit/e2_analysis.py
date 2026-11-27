#!/usr/bin/env python3
"""Analysis of the multi-UE E2 experiment (e2_collect.sh). Usage: python3 e2_analysis.py [--runs runs] [--md ../FINAL/E2_RESULTS.md]

Per run, inside [t_start, t_end], first 15 s skipped, in report-sized windows of 3 wall bins (0.75 s wall = one 250 ms
radio report at slow-down x3):
  victim starvation  window with victim offered > 0 and delivered / offered < 0.5 (share of windows; all time and ON only)
  victim p95 delay   95th percentile of the victim's per-bin mean packet delay (bins with packets)
  aggressor goodput  UE2 + UE3 received Mbit/s (wall clock);  cell goodput = all 3 UEs
  capped share       share of controller reports with the aggressors capped
  E2 commands        commands sent by the actuator during the run (initial resets excluded), per minute
Pooled per controller with a 30-s block bootstrap (40 windows per block, 2000x) -> 95 % CI. Per-seed table for starvation.
"""
import argparse
import csv
import re
from pathlib import Path

import numpy as np
import pandas as pd

W = Path("/home/oran/Desktop/oran-work")
ORDER = ["none", "static", "reactive", "predictive", "hybrid"]
SKIP_S, SPAN, BLOCK, NBOOT = 15.0, 3, 40, 2000


def load_run(rd, t0, t1):
    def rd_csv(name, cols):
        d = pd.read_csv(rd / name)
        return d.set_index("bin_abs")[cols]
    s = {i: rd_csv(f"send_ue{i}.csv", ["tx_bytes", "phase_kind"]) for i in (1, 2, 3)}
    r = {i: rd_csv(f"recv_ue{i}.csv", ["rx_bytes", "rx_pkts", "mean_delay_ms"]) for i in (1, 2, 3)}
    b0, b1 = int((t0 + SKIP_S) // 0.25), int(t1 // 0.25) - 1
    idx = np.arange(b0, b1)
    v_tx = s[1].tx_bytes.reindex(idx).fillna(0).values; v_rx = r[1].rx_bytes.reindex(idx).fillna(0).values
    v_on = (s[1].phase_kind.reindex(idx) == "on").values
    v_dl = r[1].mean_delay_ms.reindex(idx).values
    a_rx = sum(r[i].rx_bytes.reindex(idx).fillna(0).values for i in (2, 3))
    c_rx = a_rx + v_rx
    ctl = pd.read_csv(rd / "controller.csv")
    cb = (ctl.wall_unix // 0.25).astype(int).values; cc = ctl.capped.values
    capped = np.zeros(len(idx))
    if len(cb):
        pos = np.clip(np.searchsorted(cb, idx, side="right") - 1, 0, len(cb) - 1)
        capped = np.where(idx >= cb[0], cc[pos], 0)
    n = len(idx) // SPAN
    rs = lambda x: x[:n * SPAN].reshape(n, SPAN)
    win = pd.DataFrame({"v_tx": rs(v_tx).sum(1), "v_rx": rs(v_rx).sum(1), "v_on": rs(v_on).mean(1) >= 0.5,
                        "a_rx": rs(a_rx).sum(1), "c_rx": rs(c_rx).sum(1), "capped": rs(capped).mean(1)})
    win["starved"] = (win.v_tx > 0) & (win.v_rx / win.v_tx.where(win.v_tx > 0, 1) < 0.5)
    dl = pd.Series(v_dl[:n * SPAN]).reset_index(drop=True)
    win["dl_list"] = [dl.iloc[i * SPAN:(i + 1) * SPAN].dropna().tolist() for i in range(n)]
    return win


def metrics(w):
    dls = [x for l in w.dl_list for x in l]
    on = w[w.v_on]
    dur = len(w) * SPAN * 0.25
    return dict(starved_pct=100 * w.starved.mean(), starved_on_pct=100 * on.starved.mean() if len(on) else np.nan,
                victim_p95_delay_ms=float(np.percentile(dls, 95)) if dls else np.nan,
                victim_goodput=w.v_rx.sum() * 8 / dur / 1e6, aggr_goodput=w.a_rx.sum() * 8 / dur / 1e6,
                cell_goodput=w.c_rx.sum() * 8 / dur / 1e6, capped_pct=100 * w.capped.mean())


def pooled(wins, seed=0):
    blocks = [w.iloc[i:i + BLOCK] for w in wins for i in range(0, len(w), BLOCK)]
    pt = metrics(pd.concat(wins, ignore_index=True)); rng = np.random.default_rng(seed); bs = {k: [] for k in pt}
    for _ in range(NBOOT):
        m = metrics(pd.concat([blocks[i] for i in rng.integers(0, len(blocks), len(blocks))], ignore_index=True))
        for k, v in m.items():
            bs[k].append(v)
    o = {}
    for k, v in pt.items():
        lo, hi = np.nanpercentile(bs[k], [2.5, 97.5]); o[k], o[k + "_lo"], o[k + "_hi"] = v, lo, hi
    return o


def e2_cmds(rd):
    try:
        L = [l for l in open(rd / "actuator.log", errors="replace") if " CMD " in l and "seq=init" not in l]
        acks = sum("RIC_CONTROL_ACK" in l for l in open(rd / "actuator.log", errors="replace"))
        fails = sum("FAILURE" in l for l in open(rd / "actuator.log", errors="replace"))
        return len(L), acks, fails
    except OSError:
        return np.nan, np.nan, np.nan


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--runs", default=str(W / "e2_kit" / "runs"))
    ap.add_argument("--md", default=str(W / "FINAL" / "E2_RESULTS.md")); a = ap.parse_args()
    R = Path(a.runs); man = pd.read_csv(R / "manifest.csv")
    ok = man[man.status == "ok"].copy()
    # keep the retry only if the original was invalid (each (seed, controller) at most once)
    ok = ok.sort_values("run").drop_duplicates(["seed", "controller"], keep="first")
    per_run, wins = [], {}
    for _, r in ok.iterrows():
        rd = R / r.run
        w = load_run(rd, float(r.t_start_unix), float(r.t_end_unix))
        m = metrics(w); n, acks, fails = e2_cmds(rd)
        m.update(run=r.run, seed=int(r.seed), controller=r.controller, minutes=len(w) * SPAN * 0.25 / 60, e2_cmds=n, e2_acks=acks,
                 e2_failures=fails, e2_cmds_per_min=n / max(len(w) * SPAN * 0.25 / 60, 1e-9))
        per_run.append(m); wins.setdefault(r.controller, []).append(w)
    pr = pd.DataFrame(per_run)
    out = W / "e2_kit" / "e2_results"; out.mkdir(exist_ok=True); pr.to_csv(out / "per_run.csv", index=False)
    rows = []
    for c in [x for x in ORDER if x in wins]:
        o = pooled(wins[c]); sub = pr[pr.controller == c]
        o.update(controller=c, runs=len(sub), seeds=" ".join(str(s) for s in sorted(sub.seed)), minutes=sub.minutes.sum(),
                 e2_cmds=int(sub.e2_cmds.sum()), e2_acks=int(sub.e2_acks.sum()), e2_failures=int(sub.e2_failures.sum()),
                 e2_cmds_per_min=sub.e2_cmds.sum() / sub.minutes.sum())
        rows.append(o)
    pt = pd.DataFrame(rows).set_index("controller"); pt.to_csv(out / "pooled.csv")
    f = lambda r, k, d=2: f"{r[k]:.{d}f} [{r[k + '_lo']:.{d}f}, {r[k + '_hi']:.{d}f}]"

    def cmp(x, y, k="starved_pct"):
        if x not in pt.index or y not in pt.index:
            return f"{x} vs {y}: n/a"
        A, B = pt.loc[x], pt.loc[y]
        rel = "lower than" if A[k + "_hi"] < B[k + "_lo"] else "higher than" if A[k + "_lo"] > B[k + "_hi"] else "not clearly different from (CIs overlap)"
        return f"{x} {f(A, k)} is {rel} {y} {f(B, k)}"

    def seeds_better(x, y, k="starved_pct"):
        p = pr.pivot_table(index="seed", columns="controller", values=k)
        if x not in p or y not in p:
            return "n/a"
        q = p[[x, y]].dropna(); return f"{int((q[x] < q[y]).sum())} of {len(q)} seeds"
    trial = (W / "e2_multi").glob("trial_*_3ue/trial_summary.txt")
    lat = ""
    for t in sorted(trial):
        m = re.search(r"effect latency over .*", t.read_text())
        lat = m.group(0) if m else lat
    B = [
        "Protection: " + cmp("predictive", "none") + "; " + cmp("static", "none") + ".",
        "Prediction vs a permanent reservation: " + cmp("predictive", "static") + f"; predictive lower in {seeds_better('predictive', 'static')}; "
        + f"aggressor goodput predictive {f(pt.loc['predictive'], 'aggr_goodput')} vs static {f(pt.loc['static'], 'aggr_goodput')} Mbit/s; "
        + f"capped {pt.loc['predictive', 'capped_pct']:.0f} % vs 100 % of the time." if {"predictive", "static"} <= set(pt.index) else "predictive vs static: n/a",
        "Prediction vs reaction (same E2 action): " + cmp("predictive", "reactive") + f"; predictive lower in {seeds_better('predictive', 'reactive')}.",
        "Hybrid (alarm OR observed starvation): " + cmp("hybrid", "predictive") + "; " + cmp("hybrid", "reactive") + ".",
        "Cell efficiency: total goodput " + ", ".join(f"{c} {f(pt.loc[c], 'cell_goodput')}" for c in pt.index) + " Mbit/s (wall clock).",
        f"E2 actuation: {int(pt.e2_cmds.sum())} commands, {int(pt.e2_acks.sum())} acks, {int(pt.e2_failures.sum())} failures; "
        + ", ".join(f"{c} {pt.loc[c, 'e2_cmds_per_min']:.1f}/min" for c in pt.index)
        + (f". Trial latency (command -> first gNB report with the new allocation): {lat}" if lat else ""),
    ]
    L = ["# E2 results: RAN-side victim protection on the 3-UE srsRAN testbed (E2SM-RC Slice-level PRB quota)", "",
         "Setup: 3 UEs on one gNB (ZMQ broker, slow-down x3, capacity 9.33 Mbit/s wall), near-RT RIC (oran-sc-ric), E2SM-RC Style 2 "
         "Action 6. Victim UE1: intermittent (ON 20-40 s at 60-90 % of capacity, OFF 10-30 s at 5 %); aggressors UE2/UE3: ramped "
         "(LOW 10-30 % / HIGH 80-200 %). Same schedules per seed for every controller; Latin-square order. Action for every "
         "controller: cap both aggressors to max 20 % PRBs per grant; release after 12 reports (3 s radio) without a trigger. "
         "Predictor: e2_victim_model (6 standard KPMs + gNB DL buffer occupancy, not a 3GPP KPM), alarm at the 5 % false-alarm "
         "threshold on victim windows. Metrics in report-sized windows (0.75 s wall), first 15 s skipped; 95 % CI = 30-s block bootstrap.", "",
         "## Findings (worded from the CIs)", ""] + [f"- {b}" for b in B] + ["",
         "## Pooled per controller", "",
         "| controller | runs (seeds) | min | victim starved % (all) | victim starved % (ON) | victim p95 delay ms | victim Mbit/s | aggressor Mbit/s | cell Mbit/s | capped % | E2 cmds (/min) |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for c, r in pt.iterrows():
        L.append(f"| {c} | {r.runs} ({r.seeds}) | {r.minutes:.0f} | {f(r, 'starved_pct')} | {f(r, 'starved_on_pct')} | {f(r, 'victim_p95_delay_ms', 0)} | "
                 f"{f(r, 'victim_goodput')} | {f(r, 'aggr_goodput')} | {f(r, 'cell_goodput')} | {f(r, 'capped_pct', 0)} | {r.e2_cmds} ({r.e2_cmds_per_min:.1f}) |")
    pv = pr.pivot_table(index="seed", columns="controller", values="starved_pct")[[c for c in ORDER if c in set(pr.controller)]]
    L += ["", "## Victim starvation % per seed", "", "| seed | " + " | ".join(pv.columns) + " |", "|---|" + "---|" * len(pv.columns)]
    L += [f"| {s} | " + " | ".join("-" if pd.isna(v) else f"{v:.1f}" for v in row.values) + " |" for s, row in pv.iterrows()]
    inv = man[man.status != "ok"]
    L += ["", "## Caveats", "",
          "- One emulated cell (ZMQ, slow-down x3, 8-vCPU VM); 5 seeds x 10 min per controller. Rates in Mbit/s wall clock.",
          "- The cap limits PRBs per grant of each aggressor (srsRAN maps the RRM policy ratio to per-UE PDSCH/PUSCH grant-size limits); "
          "it is a RAN-side action through the near-RT RIC, unlike the source-side back-off of the earlier closed-loop experiments.",
          "- The predictor's victim warning quality is modest (LORO victim PR-AUC 0.256 [0.139, 0.458], 57 % of victim events at 5 % false alarms).",
          f"- Invalid / re-run attempts: {len(inv)} ({', '.join(inv.run + ': ' + inv.status) if len(inv) else 'none'})."]
    Path(a.md).write_text("\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    main()
