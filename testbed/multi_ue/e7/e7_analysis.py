#!/usr/bin/env python3
"""First-pass E7 analysis: can starvation onset (1 s ahead) of each UE be predicted on the multi-UE testbed?

Label (per UE series, e7_labels.py): starved = delivered/offered < 0.5 with 2-bin hysteresis; onset = not starved now and
starved 4 bins (1 s radio time) later; windows = last 10 bins; no window or label crosses a gap.
Evaluation: leave-one-run-out over all runs, GBT trained with 3 seeds (0,1,2), test predictions of the 3 seeds averaged,
pooled over folds. 95 % CI by resampling whole runs with replacement (200x).
Models: random (base rate); load average (mean cell_util over the window, no training);
        GBT = HistGradientBoostingClassifier(lr 0.05, max_leaf_nodes 31, min_samples_leaf 20, max_iter 300), no class
        weighting, features = 10 x K raw values + per-KPM mean/std/last/last-first,
        inputs (a) 6 KPMs, (b) 6 KPMs + dl_delay_ms, (c) 6 KPMs + dl_buffer_bytes;
        pre-trained ONNX models scored unchanged if present (TRACTOR xapp_final/model.onnx; E6 testbed packages).
Metrics: PR-AUC [CI]; event recall at a 5 % false-alarm budget (event = run of consecutive onset windows of one UE;
caught if an alarm occurs from 2 bins before its first onset window to its last; threshold = smallest p such that
alarms cover <= 5 % of the non-onset windows of that subset); mean warning time (s, radio time) = time from the first
alarm in that interval to the start of starvation (first onset bin + 4). Reported for all UEs, victims, aggressors.

Usage: python3 e7_analysis.py --canon canonical --out results [--md ../FINAL/E7_RESULTS.md]
"""
import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e7_labels import label_series, segments, events, WIN, HORIZON  # noqa: E402

KPM6 = ["cell_util", "dl_cqi", "ul_sinr", "dl_mbps", "ul_mbps", "ul_error_pct"]
INPUTS = {"a_6kpm": KPM6, "b_6kpm_delay": KPM6 + ["dl_delay_ms"], "c_6kpm_buffer": KPM6 + ["dl_buffer_bytes"]}
ALL7 = KPM6 + ["dl_buffer_bytes"]
ONNX = {"TRACTOR_deployed (xapp_final)": ("/home/oran/Desktop/oran-work/xapp_final", KPM6),
        "E6_testbed_live (starvation, 7 inputs)": ("/home/oran/Desktop/oran-work/e6_tools/testbed_live", ALL7),
        "E6_testbed_live_stall_kpm (stall target, 6 KPMs)": ("/home/oran/Desktop/oran-work/e6_tools/testbed_live_stall_kpm", KPM6)}
FA = 0.05


def build_windows(canon_dir):
    X3, meta = [], []
    cols = KPM6 + ["dl_delay_ms", "dl_buffer_bytes"]
    for f in sorted(glob.glob(os.path.join(canon_dir, "e7_*.csv"))):
        d = pd.read_csv(f)
        for (run, ue), g in d.groupby(["experiment", "ue_id"]):
            g = g.sort_values("bin")
            ratio = (g.dl_served_bytes / g.dl_offered_bytes).values
            st, on = label_series(g.bin.values, ratio)
            v = g[cols].values.astype(np.float32); bins = g.bin.values
            for a, b in segments(bins):
                for t in range(a + WIN - 1, b - HORIZON):          # label needs t+4 inside the segment
                    X3.append(v[t - WIN + 1:t + 1]); meta.append((run, ue, g.role.iloc[0], int(bins[t]), bool(on[t]), bool(st[t])))
    X3 = np.stack(X3)
    meta = pd.DataFrame(meta, columns=["run", "ue_id", "role", "bin", "y", "starved_now"])
    return X3, meta, cols


def feats(X3):
    """10 x K raw + per-KPM mean/std/last/last-first."""
    n = X3.shape[0]
    with np.errstate(all="ignore"):
        agg = [np.nanmean(X3, 1), np.nanstd(X3, 1), X3[:, -1, :], X3[:, -1, :] - X3[:, 0, :]]
    return np.concatenate([X3.reshape(n, -1)] + agg, axis=1)


def loro_gbt(X, meta, seeds=(0, 1, 2)):
    p = np.full(len(meta), np.nan)
    for run in meta.run.unique():
        te = (meta.run == run).values; tr = ~te
        if meta.y[tr].sum() == 0:
            continue
        ps = []
        for s in seeds:
            m = HistGradientBoostingClassifier(learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=20, max_iter=300,
                                               random_state=s)
            m.fit(X[tr], meta.y[tr].values)
            ps.append(m.predict_proba(X[te])[:, 1])
        p[te] = np.mean(ps, 0)
    return p


def pr_auc_ci(y, p, runs, nboot=200, seed=0):
    ok = ~np.isnan(p)
    y, p, runs = y[ok], p[ok], runs[ok]
    point = average_precision_score(y, p) if y.any() else np.nan
    rng = np.random.default_rng(seed); ur = np.unique(runs); idx = {r: np.flatnonzero(runs == r) for r in ur}
    bs = []
    for _ in range(nboot):
        sel = np.concatenate([idx[r] for r in rng.choice(ur, len(ur))])
        if y[sel].any():
            bs.append(average_precision_score(y[sel], p[sel]))
    lo, hi = (np.percentile(bs, [2.5, 97.5]) if bs else (np.nan, np.nan))
    return point, lo, hi


def event_recall(meta, p, fa=FA):
    """Threshold: smallest p with alarms on <= fa of non-onset windows. Events/warning per UE series."""
    ok = ~np.isnan(p); m = meta[ok].copy(); m["p"] = p[ok]
    neg = np.sort(m.p[~m.y].values)[::-1]
    k = int(np.floor(fa * len(neg)))
    thr = neg[k] if k < len(neg) else -np.inf          # alarm if p > thr  (ties counted as no alarm)
    m["alarm"] = m.p > thr
    caught, warn, nev = 0, [], 0
    for (run, ue), g in m.groupby(["run", "ue_id"]):
        g = g.sort_values("bin"); b = g.bin.values; y = g.y.values; al = g.alarm.values
        for i, j in events(b, y):
            nev += 1
            lo = b[i] - 2
            win = (b >= lo) & (b <= b[j]) & al
            if win.any():
                caught += 1
                first = b[np.flatnonzero(win)[0]]
                warn.append((b[i] + HORIZON - first) * 0.25)
    fa_real = float(m.alarm[~m.y].mean()) if (~m.y).any() else np.nan
    return dict(threshold=float(thr), events=nev, caught=caught, recall=caught / nev if nev else np.nan,
                false_alarm_share=fa_real, mean_warning_s=float(np.mean(warn)) if warn else np.nan)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--canon", required=True); ap.add_argument("--out", required=True); ap.add_argument("--md", default=None)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    X3, meta, cols = build_windows(a.canon)
    ci = {c: i for i, c in enumerate(cols)}
    print(f"{len(meta)} windows, {meta.run.nunique()} runs, {meta.y.sum()} onset windows "
          f"(base rate {meta.y.mean():.4f}); victims {meta[meta.role=='victim'].y.mean():.4f}, aggressors {meta[meta.role=='aggressor'].y.mean():.4f}", flush=True)
    scores = {"random (base rate)": np.random.default_rng(0).random(len(meta)),
              "load average (mean cell_util)": np.nanmean(X3[:, :, ci["cell_util"]], 1)}
    for name, inp in INPUTS.items():
        X = feats(X3[:, :, [ci[c] for c in inp]])
        print(f"GBT {name}: {X.shape[1]} features, LORO x 3 seeds ...", flush=True)
        scores[f"GBT {name}"] = loro_gbt(X, meta)
    import onnxruntime as ort
    for name, (pkg, inp) in ONNX.items():
        f = os.path.join(pkg, "model.onnx")
        if not os.path.exists(f):
            print(f"{name}: {f} not found - skipped"); continue
        try:
            sess = ort.InferenceSession(f, providers=["CPUExecutionProvider"])
            x = X3[:, :, [ci[c] for c in inp]].astype(np.float32)
            scores[name + " [unchanged]"] = np.concatenate([sess.run(["p"], {"kpm": x[i:i + 4096]})[0].reshape(-1) for i in range(0, len(x), 4096)])
        except Exception as ex:
            print(f"{name}: scoring failed ({ex}) - skipped", flush=True)
    rows = []
    runs = meta.run.values
    for name, p in scores.items():
        for subset, mask in (("all", np.ones(len(meta), bool)), ("victim", (meta.role == "victim").values),
                             ("aggressor", (meta.role == "aggressor").values)):
            y = meta.y.values[mask]; pp = p[mask]
            pa, lo, hi = pr_auc_ci(y, pp, runs[mask])
            er = event_recall(meta[mask].reset_index(drop=True), pp)
            rows.append(dict(model=name, subset=subset, windows=int(mask.sum()), onset_windows=int(y.sum()),
                             base_rate=float(y.mean()), pr_auc=pa, ci_lo=lo, ci_hi=hi, **{f"ev5_{k}": v for k, v in er.items()}))
    res = pd.DataFrame(rows); res.to_csv(out / "e7_results.csv", index=False)
    meta.assign(**{f"p::{k}": v for k, v in scores.items()}).to_csv(out / "e7_window_predictions.csv.gz", index=False)
    per = meta.groupby(["run", "ue_id", "role"]).agg(windows=("y", "size"), onset_windows=("y", "sum"),
                                                    starved_windows=("starved_now", "sum")).reset_index()
    per.to_csv(out / "e7_per_run_ue.csv", index=False)
    json.dump(dict(windows=len(meta), runs=int(meta.run.nunique()), seconds=round(time.time() - t0)),
              open(out / "e7_meta.json", "w"))
    pd.set_option("display.width", 220)
    print(res[["model", "subset", "onset_windows", "base_rate", "pr_auc", "ci_lo", "ci_hi", "ev5_recall", "ev5_false_alarm_share",
               "ev5_mean_warning_s"]].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
