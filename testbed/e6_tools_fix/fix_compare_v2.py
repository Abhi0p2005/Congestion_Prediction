#!/usr/bin/env python3
"""v2 (26 Nov): + same-session baseline controls and their stability check.
Old (faulty log reader) vs new (fixed reader) results, side by side. Writes FINAL/FIXREADER_RESULTS.md,
copies the old predictor-driven runs as *_oldreader (originals untouched) and builds FINAL/FINAL_fixreader.zip.
Single UE: metrics and block bootstrap of e6_tools_conf/conf_analysis.py. E2: those of e2_kit/e2_analysis.py."""
import glob
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

W = Path("/home/oran/Desktop/oran-work"); K = W / "e6_tools_fix"; F = W / "FINAL"; E = W / "e2_kit"


def mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


CA = mod(W / "e6_tools_conf" / "conf_analysis.py", "conf_analysis")
EA = mod(E / "e2_analysis.py", "e2_analysis")
RUN_RE = re.compile(r"cl_s(\d+)_(\w+?)_send\.csv$")


def collect(folder, seeds, ctls, tag):
    out = []
    for f in sorted(glob.glob(str(W / folder / "cl_s*_send.csv"))):
        m = RUN_RE.search(Path(f).name)
        if m and int(m.group(1)) in seeds and m.group(2) in ctls:
            out.append(dict(seed=int(m.group(1)), ctl=m.group(2), reader=tag, df=CA.load_run(f), file=f"{folder}/{Path(f).name}"))
    return out


def single_ue():
    old_steady = (collect("e6_tools_cap24/closed_loop_pooled_s1234_cap24", {1, 2, 3, 4}, {"none", "reactive", "bufrule", "predictive"}, "old")
                  + collect("e6_tools_conf/closed_loop_hybrid", {1, 2, 3, 4}, {"hybrid"}, "old"))
    new_steady = (collect("e6_tools_fix/closed_loop_fixreader", {1, 2, 3, 4}, {"predictive", "hybrid"}, "new")
                  + collect("e6_tools_fix/closed_loop_bufrule_fixreader", {1, 2, 3, 4}, {"bufrule"}, "new")
                  + collect("e6_tools_fix/closed_loop_control", {1, 2, 3, 4}, {"none", "reactive"}, "new")
                  + collect("e6_tools_fix/closed_loop_control_ext", {1, 2, 3, 4}, {"none", "reactive"}, "new"))
    old_cross = (collect("e6_tools_cap24/cross_traffic_cap24", {1, 2}, {"static16", "predictive", "reactive", "bufrule"}, "old")
                 + collect("e6_tools_conf/cross_traffic_s3456", {3, 4, 5, 6}, {"static16", "predictive", "reactive", "bufrule", "hybrid"}, "old")
                 + collect("e6_tools_conf/cross_traffic_hybrid_s12", {1, 2}, {"hybrid"}, "old"))
    new_cross = (collect("e6_tools_fix/cross_traffic_fixreader", {1, 2, 3, 4, 5, 6}, {"predictive", "hybrid"}, "new")
                 + collect("e6_tools_fix/cross_traffic_bufrule_fixreader", {1, 2, 3, 4, 5, 6}, {"bufrule"}, "new")
                 + collect("e6_tools_fix/cross_traffic_control", {1, 2, 3, 4, 5, 6}, {"static16", "reactive"}, "new")
                 + collect("e6_tools_fix/cross_traffic_control_ext", {1, 2, 3, 4, 5, 6}, {"static16", "reactive"}, "new"))
    return {"steady": old_steady + new_steady, "cross": old_cross + new_cross}


def pooled_rows(runs, order):
    rows, per = [], []
    for c in order:
        for tag in ("old", "new"):
            rr = [r for r in runs if r["ctl"] == c and r["reader"] == tag]
            if not rr:
                continue
            o = CA.pooled_with_ci([r["df"] for r in rr]); o.update(controller=c, reader=tag, runs=len(rr),
                                                                   seeds=" ".join(str(s) for s in sorted(r["seed"] for r in rr)))
            rows.append(o)
            per += [dict(controller=c, reader=tag, seed=r["seed"], **CA.metrics(r["df"])) for r in rr]
    return pd.DataFrame(rows), pd.DataFrame(per)


def e2_tables():
    def load(folder, ctls, tag):
        man = pd.read_csv(folder / "manifest.csv")
        man = man[(man.status == "ok") & man.controller.isin(ctls)].sort_values("run").drop_duplicates(["seed", "controller"])
        out = []
        for _, r in man.iterrows():
            w = EA.load_run(folder / r.run, float(r.t_start_unix), float(r.t_end_unix))
            n, a, fl = EA.e2_cmds(folder / r.run)
            out.append(dict(seed=int(r.seed), ctl=r.controller, reader=tag, w=w, cmds=n, minutes=len(w) * EA.SPAN * 0.25 / 60, run=r.run))
        return out
    runs = load(E / "runs", {"none", "static", "reactive", "predictive", "hybrid"}, "old")
    if (E / "runs_fixreader" / "manifest.csv").exists():
        runs += load(E / "runs_fixreader", {"predictive", "hybrid"}, "new")
    for fo in ("runs_control", "runs_control_ext"):
        if (E / fo / "manifest.csv").exists():
            runs += load(E / fo, {"none", "static", "reactive"}, "new")
    rows, per = [], []
    for c in ["none", "static", "reactive", "predictive", "hybrid"]:
        for tag in ("old", "new"):
            rr = [r for r in runs if r["ctl"] == c and r["reader"] == tag]
            if not rr:
                continue
            o = EA.pooled([r["w"] for r in rr]); o.update(controller=c, reader=tag, runs=len(rr), seeds=" ".join(str(s) for s in sorted(r["seed"] for r in rr)),
                                                          e2_cmds_per_min=sum(r["cmds"] for r in rr) / sum(r["minutes"] for r in rr))
            rows.append(o)
            per += [dict(controller=c, reader=tag, seed=r["seed"], run=r["run"], **EA.metrics(r["w"])) for r in rr]
    return pd.DataFrame(rows), pd.DataFrame(per), runs


def nan_share(csvf, cols=("cell_util", "dl_cqi")):
    try:
        d = pd.read_csv(csvf)
        if "k" in d.columns:            # e2_controller log: skip start-up rows
            d = d.iloc[12:]
        return 100 * d[[c for c in cols if c in d.columns]].isna().any(axis=1).mean(), len(d)
    except Exception:
        return np.nan, 0


def copy_old():
    """Copies of the old predictor-driven runs, labelled *_oldreader (originals untouched)."""
    dst = K / "oldreader_runs"; n = 0
    for folder in ["e6_tools/closed_loop", "e6_tools_cap24/closed_loop_cap24", "e6_tools_conf/closed_loop_hybrid", "e6_tools_cap24/cross_traffic_cap24",
                   "e6_tools_conf/cross_traffic_s3456", "e6_tools_conf/cross_traffic_hybrid_s12"]:
        for f in glob.glob(str(W / folder / "cl_s*_*.csv")):
            m = re.search(r"cl_s(\d+)_(predictive|hybrid|bufrule)_(send|recv|cross|crossrecv)\.csv$", f)
            if m:
                d = dst / folder.replace("/", "__"); d.mkdir(parents=True, exist_ok=True)
                t = d / Path(f).name.replace(f"_{m.group(2)}_", f"_{m.group(2)}_oldreader_")
                if not t.exists():
                    shutil.copy2(f, t); n += 1
    e2d = E / "oldreader_runs"
    for r in glob.glob(str(E / "runs" / "e2_s*_predictive*")) + glob.glob(str(E / "runs" / "e2_s*_hybrid*")):
        t = e2d / (Path(r).name + "_oldreader")
        if not t.exists():
            shutil.copytree(r, t); n += 1
    return n


def stability():
    L = ["## Same-session baseline control", "",
         "Rule fixed before the runs: a baseline is stable if its old and new 95 % CIs, on the SAME seeds, overlap for the primary "
         "metric (stall % / victim starvation %) and goodput (cell goodput for E2). If a table was not stable, its remaining baseline "
         "seeds were re-run as well, so that every controller of that table comes from the new session.", "",
         "| table | controller | seeds | metric | old (same seeds) | new | overlap | verdict |", "|---|---|---|---|---|---|---|---|"]
    verdicts = []
    for kind in ("steady", "cross", "e2"):
        p = F / f"control_check_{kind}.json"
        if not p.exists():
            L.append(f"| {kind} | - | - | - | - | - | - | not run |"); continue
        j = json.load(open(p))
        for r in j["rows"]:
            for k in j["keys"]:
                o, n = r[k]["old"], r[k]["new"]
                L.append(f"| {kind} | {r['controller']} | {' '.join(map(str, r['seeds']))} | {k} | {o[0]:.2f} [{o[1]:.2f}, {o[2]:.2f}] | "
                         f"{n[0]:.2f} [{n[1]:.2f}, {n[2]:.2f}] | {'yes' if r[k]['overlap'] else 'NO'} | {'stable' if r['stable'] else 'NOT stable'} |")
        verdicts.append(f"- **{kind}: {'baselines stable across sessions' if j['all_stable'] else 'NOT stable - remaining baseline seeds re-run; the new rows use all of them'}**")
    return L + [""] + verdicts + [""]


def fmt(r, k, d=2):
    return f"{r[k]:.{d}f} [{r[k + '_lo']:.{d}f}, {r[k + '_hi']:.{d}f}]"


def main():
    ncopy = copy_old()
    S = single_ue()
    st, st_per = pooled_rows(S["steady"], ["none", "reactive", "bufrule", "predictive", "hybrid"])
    cr, cr_per = pooled_rows(S["cross"], ["static16", "reactive", "bufrule", "predictive", "hybrid"])
    e2, e2_per, _ = e2_tables()
    R = K / "fix_results"; R.mkdir(exist_ok=True)
    for n, d in (("steady_pooled", st), ("steady_per_seed", st_per), ("cross_pooled", cr), ("cross_per_seed", cr_per), ("e2_pooled", e2), ("e2_per_seed", e2_per)):
        d.to_csv(R / f"{n}.csv", index=False)
    L = ["# Fixed log reader: old vs new results (26 Nov 2026)", "",
         "The live predictor's gNB-log follower (original xapp_lite.py, copied into e2_controller.py and xapp_lite_multi.py) could read "
         "a metrics line before it was completely written; the truncated line gave NaN inputs (cell_util, CQI, buffer) in ~5 % of live "
         "predictions and ~5 % of alarm decisions differed from a correct read (offline replay). Fixed: partial lines are buffered "
         "(e6_tools_fix/xapp_lite.py, diff in FINAL/fixreader_xapp_lite_diff.txt; e2_kit/e2_controller.py). Predictive and hybrid "
         "were re-run with the same seeds and protocol (bufrule too where marked 'new', as an extra: it reads the buffer alarm of the "
         "same predictor process). Controllers that do not use the predictor (none, static, static16, reactive) were re-run in the same new session as a control "
         "(steady s1-2, cross s1-3, E2 s1-2; remaining seeds too if a table was not stable) - see 'Same-session baseline control'. "
         "'new' rows of a baseline = that control, on the seeds listed. "
         "Old runs kept in place and copied as *_oldreader (e6_tools_fix/oldreader_runs, e2_kit/oldreader_runs). "
         "95 % CI: 30-s block bootstrap. 'old' = faulty reader, 'new' = fixed reader.", ""]
    for name, t in (("Steady cell (single UE, cap 24, seeds 1-4)", st), ("Changing capacity (single UE, cross traffic, seeds 1-6)", cr)):
        L += [f"## {name}", "", "| controller | reader | runs (seeds) | stall time % | p95 delay ms | loss % | goodput Mbit/s |", "|---|---|---|---|---|---|---|"]
        for _, r in t.iterrows():
            L.append(f"| {r.controller} | {r.reader} | {r.runs} ({r.seeds}) | {fmt(r, 'stall_pct')} | {fmt(r, 'p95_delay_ms', 0)} | {fmt(r, 'loss_pct')} | {fmt(r, 'goodput_mbps')} |")
        L.append("")
    if len(e2):
        L += ["## E2 RAN-side control (3 UEs, seeds 1-5)", "",
              "| controller | reader | runs (seeds) | victim starved % | victim starved % (ON) | victim p95 delay ms | aggressor Mbit/s | cell Mbit/s | capped % | E2 cmds/min |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for _, r in e2.iterrows():
            L.append(f"| {r.controller} | {r.reader} | {r.runs} ({r.seeds}) | {fmt(r, 'starved_pct')} | {fmt(r, 'starved_on_pct')} | {fmt(r, 'victim_p95_delay_ms', 0)} | "
                     f"{fmt(r, 'aggr_goodput')} | {fmt(r, 'cell_goodput')} | {fmt(r, 'capped_pct', 0)} | {r.e2_cmds_per_min:.1f} |")
        L.append("")
    L += stability()
    for name, p, key in (("steady", st_per, "stall_pct"), ("cross", cr_per, "stall_pct"), ("E2", e2_per, "starved_pct")):
        q = p[p.controller.isin(["predictive", "hybrid", "bufrule"])] if len(p) else p
        if len(q) and (q.reader == "new").any():
            pv = q.pivot_table(index="seed", columns=["controller", "reader"], values=key)
            cols = [c for c in pv.columns]
            L += [f"## Per seed, {name} ({'stall' if key == 'stall_pct' else 'victim starvation'} %)", "",
                  "| seed | " + " | ".join(f"{c} {r}" for c, r in cols) + " |", "|---|" + "---|" * len(cols)]
            for sd, row in pv.iterrows():
                L.append(f"| {sd} | " + " | ".join("-" if pd.isna(v) else f"{v:.2f}" for v in row.values) + " |")
            L.append("")
    L += ["## Live-predictor inputs with NaN (cell_util or CQI) per session", "", "| session | reader | NaN share | predictions |", "|---|---|---|---|"]
    for f, tag in [("e6_tools/closed_loop/xapp_predictions.csv", "old"), ("e6_tools_cap24/cross_traffic_cap24/xapp_predictions.csv", "old"),
                   ("e6_tools_conf/closed_loop_hybrid/xapp_predictions.csv", "old"), ("e6_tools_conf/cross_traffic_s3456/xapp_predictions.csv", "old"),
                   ("e6_tools_fix/closed_loop_fixreader/xapp_predictions.csv", "new"), ("e6_tools_fix/cross_traffic_fixreader/xapp_predictions.csv", "new"),
                   ("e6_tools_fix/closed_loop_bufrule_fixreader/xapp_predictions.csv", "new"), ("e6_tools_fix/cross_traffic_bufrule_fixreader/xapp_predictions.csv", "new")]:
        s, n = nan_share(W / f)
        if n:
            L.append(f"| {f.split('/')[1]} | {tag} | {s:.2f} % | {n} |")
    for tag, folder in (("old", E / "runs"), ("new", E / "runs_fixreader")):
        vals = [nan_share(c) for c in glob.glob(str(folder / "e2_s*_*" / "controller.csv")) if re.search(r"_(predictive|hybrid)", c)]
        if vals:
            L.append(f"| e2 predictive+hybrid ({folder.name}) | {tag} | {np.average([v[0] for v in vals], weights=[v[1] for v in vals]):.2f} % | {sum(v[1] for v in vals)} |")
    L += ["", f"({ncopy} old run files/folders copied as *_oldreader.)"]
    old_md = F / "FIXREADER_RESULTS.md"
    if old_md.exists() and not (F / "FIXREADER_RESULTS_v1.md").exists():
        shutil.copy2(old_md, F / "FIXREADER_RESULTS_v1.md")
    (F / "FIXREADER_RESULTS.md").write_text("\n".join(L) + "\n"); print("\n".join(L))
    subprocess.run(["bash", "-c", f"cd {W} && rm -f FINAL/FINAL_fixreader.zip.tmp; zip -q -r FINAL/FINAL_fixreader.zip "
                    "e6_tools_fix/closed_loop_fixreader e6_tools_fix/cross_traffic_fixreader e6_tools_fix/closed_loop_bufrule_fixreader "
                    "e6_tools_fix/cross_traffic_bufrule_fixreader e6_tools_fix/fix_results e6_tools_fix/oldreader_runs e6_tools_fix/xapp_lite.py "
                    "e6_tools_fix/fix_sessions.sh e6_tools_fix/fix_compare.py e6_tools_fix/fix_compare_v2.py e6_tools_fix/control_sessions.sh e6_tools_fix/control_check.py "
                    "e6_tools_fix/closed_loop_control e6_tools_fix/closed_loop_control_ext e6_tools_fix/cross_traffic_control e6_tools_fix/cross_traffic_control_ext "
                    "e2_kit/runs_control e2_kit/runs_control_ext FINAL/control_check_*.json FINAL/control_check.log FINAL/control_master.log FINAL/ctl_*.log FINAL/fix_S_*.log FINAL/fix_X_*.log e2_kit/runs_fixreader e2_kit/oldreader_runs e2_kit/e2_controller.py "
                    "FINAL/FIXREADER_RESULTS.md FINAL/fixreader_xapp_lite_diff.txt FINAL/fix_master.log FINAL/fix_A1_closed_loop.log "
                    "FINAL/fix_A2_cross_traffic.log FINAL/fix_B_e2.log FINAL/fix_C1_closed_loop_bufrule.log FINAL/fix_C2_cross_traffic_bufrule.log 2>/dev/null"])


if __name__ == "__main__":
    main()
