#!/usr/bin/env python3
"""Step 2 of the multi-UE E2 experiment: a VICTIM starvation predictor that sees all UEs' standard KPMs.

Per window (10 reports) and per 'self' UE, inputs per report:
  ctx16 = own 6 standard KPMs (cell_util, dl_cqi, ul_sinr, dl_mbps, ul_mbps, ul_error_pct)
          + mean and max over the OTHER UEs of their standard per-UE KPMs (dl_mbps, ul_mbps, dl_cqi, ul_sinr, ul_error_pct)
  own6  = own 6 standard KPMs (as e7_analysis 'a')
  buf7  = own 6 + own gNB DL buffer (as e7_analysis 'c'; dl_buffer_bytes is a gNB metric, not a 3GPP KPM)
Label, windows, LORO (10 runs), GBT settings, 3 seeds averaged, run-level bootstrap CI (200x), event recall at 5 % FA:
identical to e7_analysis.py. Models are trained on all UEs (each UE as 'self') and evaluated on victims and on all UEs.
Decision rule (user): use ctx16 if its VICTIM PR-AUC CI lower bound > the load-average victim PR-AUC; otherwise buf7.
The chosen model is exported to ONNX (in-graph float64 window features, exact float64 split thresholds) with alarm
thresholds at 1/5/10 % false alarms computed from the LORO predictions on VICTIM windows.
Usage: PYTHONPATH=../.pylib_ana python3 e2_victim_model.py --canon canonical --out results_e2model --pkg e2_victim_model
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e7_analysis as EA      # noqa: E402
import e7_export_live as EX   # noqa: E402
from e7_labels import label_series, segments, WIN, HORIZON  # noqa: E402

OWN6 = EA.KPM6
OTH5 = ["dl_mbps", "ul_mbps", "dl_cqi", "ul_sinr", "ul_error_pct"]
CTX16 = OWN6 + [f"oth_mean_{c}" for c in OTH5] + [f"oth_max_{c}" for c in OTH5]
BUF7 = OWN6 + ["dl_buffer_bytes"]


def build(canon):
    X3, meta = [], []
    cols = CTX16 + ["dl_buffer_bytes"]
    for f in sorted(glob.glob(os.path.join(canon, "e7_*.csv"))):
        d = pd.read_csv(f)
        piv = {c: d.pivot_table(index="bin", columns="ue_id", values=c) for c in OTH5}
        for (run, ue), g in d.groupby(["experiment", "ue_id"]):
            g = g.sort_values("bin").copy()
            for c in OTH5:
                others = piv[c].drop(columns=[ue], errors="ignore").reindex(g.bin.values)
                with np.errstate(all="ignore"):
                    g[f"oth_mean_{c}"] = np.nanmean(others.values, axis=1) if others.shape[1] else np.nan
                    g[f"oth_max_{c}"] = np.nanmax(others.values, axis=1) if others.shape[1] else np.nan
            ratio = (g.dl_served_bytes / g.dl_offered_bytes).values
            st, on = label_series(g.bin.values, ratio)
            v = g[cols].values.astype(np.float32); bins = g.bin.values
            for a, b in segments(bins):
                for t in range(a + WIN - 1, b - HORIZON):
                    X3.append(v[t - WIN + 1:t + 1]); meta.append((run, ue, g.role.iloc[0], int(bins[t]), bool(on[t])))
    return np.stack(X3), pd.DataFrame(meta, columns=["run", "ue_id", "role", "bin", "y"]), cols


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--canon", default="canonical"); ap.add_argument("--out", default="results_e2model")
    ap.add_argument("--pkg", default="e2_victim_model")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    import warnings; warnings.filterwarnings("ignore")
    X3, meta, cols = build(a.canon)
    ci = {c: i for i, c in enumerate(cols)}
    print(f"{len(meta)} windows; victim onset windows {int(meta[meta.role=='victim'].y.sum())}", flush=True)
    sets = {"own6": OWN6, "ctx16": CTX16, "buf7": BUF7}
    scores = {"load average": np.nanmean(X3[:, :, ci["cell_util"]], 1)}
    for name, inp in sets.items():
        X = EA.feats(X3[:, :, [ci[c] for c in inp]])
        print(f"GBT {name}: {X.shape[1]} features ...", flush=True)
        scores[name] = EA.loro_gbt(X, meta)
    rows = []
    for name, p in scores.items():
        for sub, m in (("victim", (meta.role == "victim").values), ("all", np.ones(len(meta), bool))):
            pa, lo, hi = EA.pr_auc_ci(meta.y.values[m], p[m], meta.run.values[m])
            er = EA.event_recall(meta[m].reset_index(drop=True), p[m])
            rows.append(dict(model=name, subset=sub, pr_auc=pa, ci_lo=lo, ci_hi=hi, base_rate=float(meta.y[m].mean()),
                             ev5_recall=er["recall"], ev5_events=er["events"], ev5_warning_s=er["mean_warning_s"]))
    res = pd.DataFrame(rows); res.to_csv(out / "victim_model_comparison.csv", index=False)
    print(res.round(3).to_string(index=False), flush=True)
    la = res[(res.model == "load average") & (res.subset == "victim")].pr_auc.iloc[0]
    c16 = res[(res.model == "ctx16") & (res.subset == "victim")].iloc[0]
    chosen = "ctx16" if c16.ci_lo > la else "buf7"
    why = (f"ctx16 victim PR-AUC {c16.pr_auc:.3f} [{c16.ci_lo:.3f}, {c16.ci_hi:.3f}]: CI lower bound "
           f"{'>' if chosen == 'ctx16' else '<='} load-average victim PR-AUC {la:.3f} -> {chosen}")
    print("DECISION:", why, flush=True)
    meta.assign(**{f"p::{k}": v for k, v in scores.items()}).to_csv(out / "victim_window_predictions.csv.gz", index=False)

    # ---- export the chosen model (trained on all windows, all UEs) with VICTIM thresholds
    inp = sets[chosen]; K = len(inp)
    EX.INP, EX.K, EX.NF = inp, K, EX.T * K + 4 * K
    X3k = X3[:, :, [ci[c] for c in inp]]
    X = EX.feats64(X3k); y = meta.y.values
    from sklearn.ensemble import HistGradientBoostingClassifier
    import onnx, onnxruntime as ort
    from onnx import TensorProto, helper, numpy_helper
    from skl2onnx import convert_sklearn
    from skl2onnx.common.data_types import DoubleTensorType
    models = [HistGradientBoostingClassifier(learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=20, max_iter=300, random_state=s).fit(X, y)
              for s in (0, 1, 2)]
    p_sk = np.mean([m.predict_proba(X)[:, 1] for m in models], 0)
    nodes, inits = EX.feature_graph(); outs = []
    for k, m in enumerate(models):
        sub = convert_sklearn(m, initial_types=[("feat", DoubleTensorType([None, EX.NF]))], options={id(m): {"zipmap": False}},
                              target_opset={"": 17, "ai.onnx.ml": 3})
        EX.exact_thresholds(sub, m)
        pre = f"m{k}_"; sub = onnx.compose.add_prefix(sub, pre); g = sub.graph
        nodes.append(helper.make_node("Identity", ["features"], [pre + "feat"])); nodes += list(g.node); inits += list(g.initializer)
        prob = [o.name for o in g.output if "probab" in o.name][0]
        inits.append(numpy_helper.from_array(np.array([1], dtype=np.int64), pre + "col1"))
        nodes.append(helper.make_node("Gather", [prob, pre + "col1"], [pre + "p1"], axis=1))
        nodes.append(helper.make_node("Cast", [pre + "p1"], [pre + "p1d"], to=TensorProto.DOUBLE)); outs.append(pre + "p1d")
    inits += [numpy_helper.from_array(np.array(3.0), "three"), numpy_helper.from_array(np.array([-1], dtype=np.int64), "shape_p")]
    nodes += [helper.make_node("Sum", outs, ["psum"]), helper.make_node("Div", ["psum", "three"], ["pmean"]),
              helper.make_node("Cast", ["pmean"], ["p2d"], to=TensorProto.FLOAT), helper.make_node("Reshape", ["p2d", "shape_p"], ["p"])]
    graph = helper.make_graph(nodes, a.pkg, [helper.make_tensor_value_info("kpm", TensorProto.FLOAT, ["batch", EX.T, K])],
                              [helper.make_tensor_value_info("p", TensorProto.FLOAT, ["batch"])], inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17), helper.make_opsetid("ai.onnx.ml", 3)])
    model.ir_version = 8; onnx.checker.check_model(model)
    pk = Path(a.pkg); pk.mkdir(exist_ok=True); onnx.save(model, str(pk / "model.onnx"))
    sess = ort.InferenceSession(str(pk / "model.onnx"), providers=["CPUExecutionProvider"])
    p_ox = np.concatenate([sess.run(["p"], {"kpm": X3k[i:i + 4096].astype(np.float32)})[0].reshape(-1) for i in range(0, len(X3k), 4096)])
    d = np.abs(p_ox - p_sk)
    vm = (meta.role == "victim").values; pl = scores[chosen]
    thr, at = {}, {}
    for nm, fa in (("1pct", 0.01), ("5pct", 0.05), ("10pct", 0.10)):
        r = EA.event_recall(meta[vm].reset_index(drop=True), pl[vm], fa=fa)
        thr[nm] = r["threshold"]; at[nm] = dict(victim_events_caught=r["recall"], false_alarm_time=r["false_alarm_share"],
                                                mean_lead_s=r["mean_warning_s"], events=r["events"])
    flips = {k: int(((p_ox >= v) != (p_sk >= v)).sum()) for k, v in thr.items()}
    vrow = res[(res.model == chosen) & (res.subset == "victim")].iloc[0]
    card = {"name": a.pkg, "chosen": chosen, "decision": why,
            "input": {"name": "kpm", "shape": ["batch", EX.T, K], "features_in_order": inp,
                      "description": ("standard KPMs only: own 6 + mean/max of the other UEs' per-UE KPMs" if chosen == "ctx16"
                                      else "6 standard KPMs + gNB DL buffer occupancy (from the gNB metrics; not a 3GPP KPM)"),
                      "others": "mean and max over all OTHER UEs of the cell in the same report (NaN if none)"},
            "output": "p = probability that this UE's starvation (delivered/offered < 0.5, 2-report hysteresis) starts 4 reports (1 s radio) ahead",
            "trained_on": "all E7 windows (10 runs x 3 UEs, each UE as self)", "gbt": "HistGBT lr 0.05, 31 leaves, min leaf 20, 300 iter, seeds 0-2 averaged",
            "loro_eval_victim": {"pr_auc": vrow.pr_auc, "ci95": [vrow.ci_lo, vrow.ci_hi], "base_rate": vrow.base_rate, "at_threshold": at},
            "alarm_thresholds_on_p": thr, "recommended_threshold": "5pct", "threshold_source": "LORO predictions on VICTIM windows",
            "onnx_vs_sklearn": {"max_abs_diff": float(d.max()), "median_abs_diff": float(np.median(d)),
                                "share_diff_gt_1e3": float((d > 1e-3).mean()), "alarm_flips": flips}}
    json.dump(card, open(pk / "model_card.json", "w"), indent=1, default=float)
    print(json.dumps({k: card[k] for k in ("chosen", "alarm_thresholds_on_p", "onnx_vs_sklearn")}, indent=1, default=float))


if __name__ == "__main__":
    main()
