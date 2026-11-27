#!/usr/bin/env python3
"""Export the E7 live model "6 standard KPMs + gNB DL buffer occupancy" as one ONNX file (like testbed_live).

Model   3 x HistGradientBoostingClassifier (lr 0.05, max_leaf_nodes 31, min_samples_leaf 20, max_iter 300, no class weighting,
        random_state 0/1/2) trained on ALL E7 windows (10 runs, all UEs), probabilities averaged.
Input   'kpm' float32 [batch, 10, 7] raw units, oldest report first, NaN allowed:
        cell_util, dl_cqi, ul_sinr, dl_mbps, ul_mbps, ul_error_pct, dl_buffer_bytes
Graph   Cast to float64 -> window features IN THE GRAPH (70 raw values + per-input nanmean / nanstd / last / last-first,
        exactly as e7_analysis.feats) -> 3 tree ensembles (double) -> mean of P(onset) -> output 'p' float32 [batch]
Thresholds  from the leave-one-run-out predictions of the same model family (results/e7_window_predictions.csv.gz,
        column 'GBT c_6kpm_buffer'): alarms on 1 / 5 / 10 % of non-onset windows (same rule as e7_analysis.event_recall).
Check   ONNX p vs sklearn p on all training windows (max abs difference) and on NaN-containing windows.
Usage:  PYTHONPATH=../.pylib_ana python3 e7_export_live.py --canon canonical --results results --out e7_live_starvation_buf
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e7_analysis as EA  # noqa: E402  (build_windows, event_recall, pr_auc_ci, INPUTS)

import onnx  # noqa: E402
from onnx import TensorProto, helper, numpy_helper  # noqa: E402
import onnxruntime as ort  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from skl2onnx import convert_sklearn  # noqa: E402
from skl2onnx.common.data_types import DoubleTensorType  # noqa: E402

INP = EA.KPM6 + ["dl_buffer_bytes"]
K, T = len(INP), EA.WIN
NF = T * K + 4 * K


def feats64(X3):
    X3 = X3.astype(np.float64)
    n = X3.shape[0]
    with np.errstate(all="ignore"):
        agg = [np.nanmean(X3, 1), np.nanstd(X3, 1), X3[:, -1, :], X3[:, -1, :] - X3[:, 0, :]]
    return np.concatenate([X3.reshape(n, -1)] + agg, axis=1)


def exact_thresholds(sub, m):
    """skl2onnx writes split thresholds as float32 ('nodes_values'). HistGBT splits at midpoints between float32 data
    values, which float32 cannot represent, so decisions flip. Replace them by the exact float64 thresholds of the
    sklearn trees ('nodes_values_as_tensor', ai.onnx.ml opset 3), looked up by (tree id, node id)."""
    for node in sub.graph.node:
        if node.op_type not in ("TreeEnsembleClassifier", "TreeEnsembleRegressor"):
            continue
        at = {a.name: a for a in node.attribute}
        tids, nids, modes = list(at["nodes_treeids"].ints), list(at["nodes_nodeids"].ints), list(at["nodes_modes"].strings)
        old = np.array(at["nodes_values"].floats, dtype=np.float32)
        thr = np.zeros(len(tids))
        for k, (t, n, md) in enumerate(zip(tids, nids, modes)):
            if md != b"LEAF":
                thr[k] = m._predictors[t][0].nodes[n]["num_threshold"]
        assert np.array_equal(thr.astype(np.float32), old), "threshold lookup order does not match the converter"
        keep = [a for a in node.attribute if a.name != "nodes_values"]
        del node.attribute[:]
        node.attribute.extend(keep)
        node.attribute.append(helper.make_attribute("nodes_values_as_tensor", numpy_helper.from_array(thr, "nodes_values")))


def feature_graph():
    """kpm float32 [N,10,K] -> features double [N, 10K + 4K] (same order as feats64)."""
    c = lambda name, arr: numpy_helper.from_array(np.asarray(arr), name)
    inits = [c("shape_raw", np.array([-1, T * K], dtype=np.int64)), c("ax1", np.array([1], dtype=np.int64)),
             c("zero", np.array(0.0)), c("idx_last", np.array(T - 1, dtype=np.int64)), c("idx_first", np.array(0, dtype=np.int64))]
    n = [helper.make_node("Cast", ["kpm"], ["x"], to=TensorProto.DOUBLE),
         helper.make_node("Reshape", ["x", "shape_raw"], ["raw"]),
         helper.make_node("IsNaN", ["x"], ["isnan"]),
         helper.make_node("Not", ["isnan"], ["valid"]),
         helper.make_node("Cast", ["valid"], ["validd"], to=TensorProto.DOUBLE),
         helper.make_node("Where", ["isnan", "zero", "x"], ["x0"]),
         helper.make_node("ReduceSum", ["validd", "ax1"], ["cnt"], keepdims=0),
         helper.make_node("ReduceSum", ["x0", "ax1"], ["sum"], keepdims=0),
         helper.make_node("Div", ["sum", "cnt"], ["mean"]),                         # 0/0 -> NaN like np.nanmean
         helper.make_node("Unsqueeze", ["mean", "ax1"], ["mean3"]),
         helper.make_node("Sub", ["x", "mean3"], ["dev"]),
         helper.make_node("Where", ["isnan", "zero", "dev"], ["dev0"]),
         helper.make_node("Mul", ["dev0", "dev0"], ["dev2"]),
         helper.make_node("ReduceSum", ["dev2", "ax1"], ["ss"], keepdims=0),
         helper.make_node("Div", ["ss", "cnt"], ["var"]),
         helper.make_node("Sqrt", ["var"], ["std"]),
         helper.make_node("Gather", ["x", "idx_last"], ["last"], axis=1),
         helper.make_node("Gather", ["x", "idx_first"], ["first"], axis=1),
         helper.make_node("Sub", ["last", "first"], ["lmf"]),
         helper.make_node("Concat", ["raw", "mean", "std", "last", "lmf"], ["features"], axis=1)]
    return n, inits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--canon", default="canonical"); ap.add_argument("--results", default="results")
    ap.add_argument("--out", default="e7_live_starvation_buf")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    X3, meta, cols = EA.build_windows(a.canon)
    ci = {c: i for i, c in enumerate(cols)}
    X3k = X3[:, :, [ci[c] for c in INP]]
    X = feats64(X3k); y = meta.y.values
    print(f"{len(y)} windows, {y.sum()} onset windows, {X.shape[1]} features", flush=True)
    models = []
    for s in (0, 1, 2):
        m = HistGradientBoostingClassifier(learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=20, max_iter=300, random_state=s)
        m.fit(X, y); models.append(m); print(f"  seed {s}: {m.n_iter_} trees", flush=True)
    p_sk = np.mean([m.predict_proba(X)[:, 1] for m in models], 0)

    # ---- ONNX: feature subgraph + 3 converted ensembles + mean
    nodes, inits = feature_graph()
    outs = []
    for k, m in enumerate(models):
        sub = convert_sklearn(m, initial_types=[("feat", DoubleTensorType([None, NF]))],
                              options={id(m): {"zipmap": False}}, target_opset={"": 17, "ai.onnx.ml": 3})
        exact_thresholds(sub, m)                       # float32 -> exact float64 split thresholds
        pre = f"m{k}_"
        sub = onnx.compose.add_prefix(sub, pre)
        g = sub.graph
        nodes.append(helper.make_node("Identity", ["features"], [pre + "feat"]))
        nodes += list(g.node); inits += list(g.initializer)
        prob = [o.name for o in g.output if "probab" in o.name][0]
        col = pre + "p1"
        inits.append(numpy_helper.from_array(np.array([1], dtype=np.int64), pre + "col1"))
        nodes.append(helper.make_node("Gather", [prob, pre + "col1"], [col + "_2d"], axis=1))
        nodes.append(helper.make_node("Cast", [col + "_2d"], [col + "_d"], to=TensorProto.DOUBLE))   # ensemble output is float32
        outs.append(col + "_d")
    inits.append(numpy_helper.from_array(np.array(3.0), "three"))
    nodes += [helper.make_node("Sum", outs, ["psum"]), helper.make_node("Div", ["psum", "three"], ["pmean"]),
              helper.make_node("Cast", ["pmean"], ["p2d"], to=TensorProto.FLOAT),
              helper.make_node("Reshape", ["p2d", "shape_p"], ["p"])]
    inits.append(numpy_helper.from_array(np.array([-1], dtype=np.int64), "shape_p"))
    graph = helper.make_graph(nodes, "e7_live_starvation_buf",
                              [helper.make_tensor_value_info("kpm", TensorProto.FLOAT, ["batch", T, K])],
                              [helper.make_tensor_value_info("p", TensorProto.FLOAT, ["batch"])], inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17), helper.make_opsetid("ai.onnx.ml", 3)],
                              producer_name="e7_export_live.py")
    model.ir_version = 8
    onnx.checker.check_model(model)
    f = out / "model.onnx"; onnx.save(model, str(f))
    sess = ort.InferenceSession(str(f), providers=["CPUExecutionProvider"])
    p_ox = np.concatenate([sess.run(["p"], {"kpm": X3k[i:i + 4096].astype(np.float32)})[0].reshape(-1) for i in range(0, len(X3k), 4096)])
    d = np.abs(p_ox - p_sk); has_nan = np.isnan(X3k).any(axis=(1, 2))
    print(f"ONNX vs sklearn: max abs diff {d.max():.2e} (all windows), {d[has_nan].max() if has_nan.any() else 0:.2e} "
          f"({has_nan.sum()} windows with NaN inputs)", flush=True)

    # ---- thresholds from the LORO predictions of the same model family
    wp = pd.read_csv(Path(a.results) / "e7_window_predictions.csv.gz")
    col = [c for c in wp.columns if c.startswith("p::GBT c_6kpm_buffer")][0]
    mm = wp[["run", "ue_id", "role", "bin", "y"]].copy(); pl = wp[col].values
    pa, lo, hi = EA.pr_auc_ci(mm.y.values, pl, mm.run.values)
    at, thr = {}, {}
    for name, fa in (("1pct", 0.01), ("5pct", 0.05), ("10pct", 0.10)):
        r = EA.event_recall(mm, pl, fa=fa)
        thr[name] = r["threshold"]
        at[name] = dict(events_caught=r["recall"], false_alarm_time=r["false_alarm_share"], mean_lead_s=r["mean_warning_s"],
                        events=r["events"])
        for role in ("victim", "aggressor"):
            k = (mm.role == role).values
            rr = EA.event_recall(mm[k].reset_index(drop=True), pl[k], fa=fa)
            at[name][f"{role}_events_caught"] = rr["recall"]
    flips = {k: int(((p_ox >= v) != (p_sk >= v)).sum()) for k, v in thr.items()}
    agree = dict(share_windows_diff_gt_1e3=float((d > 1e-3).mean()), share_windows_diff_gt_1e2=float((d > 1e-2).mean()),
                 median_abs_diff=float(np.median(d)), alarm_decision_flips_vs_sklearn=flips, windows=int(len(d)))
    print("ONNX vs sklearn agreement:", json.dumps(agree), flush=True)
    card = {
        "name": "e7_live_starvation_buf",
        "purpose": "live demo of per-UE starvation-onset prediction on the multi-UE srsRAN testbed (xapp_lite_multi.py)",
        "input": {"name": "kpm", "shape": ["batch", T, K], "features_in_order": INP,
                  "source": "gNB metrics log (Scheduler cell/UE lines), one row per report per UE, oldest first, raw units, NaN allowed",
                  "description": "6 standard KPMs + gNB DL buffer occupancy (from the gNB metrics; not a 3GPP KPM)",
                  "cell_util": "pdsch_rbs_per_slot * nof_dl_slots / 13000",
                  "dl_buffer_bytes": "UE dl_bs from the gNB Scheduler UE line (k/M suffix expanded); not a 3GPP KPM",
                  "units_note": "dl_mbps / ul_mbps are the gNB's own rates per RADIO second; trained at slow-down x3"},
        "output": "p = probability that this UE's starvation (delivered/offered < 0.5, 2-report hysteresis) starts 4 reports (1 s radio time) ahead",
        "graph": "Cast float64 -> in-graph window features (70 raw + nanmean/nanstd/last/last-first per input) -> 3 HistGBT ensembles (seeds 0-2) averaged",
        "trained_on": f"all E7 windows: 10 runs x 3 UEs (1 victim + 2 aggressors), {len(y)} windows, {int(y.sum())} onset windows",
        "gbt": "HistGradientBoostingClassifier(learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=20, max_iter=300), no class weighting, no calibration",
        "loro_eval": {"pr_auc": pa, "pr_auc_ci95": [lo, hi], "base_rate": float(mm.y.mean()), "n_events": at["5pct"]["events"],
                      "at_threshold": at, "source": "leave-one-run-out predictions in results/e7_window_predictions.csv.gz (3 seeds averaged)"},
        "alarm_thresholds_on_p": thr, "recommended_threshold": "5pct",
        "onnx_vs_sklearn": agree,
        "onnx_max_diff": float(d.max()), "onnx_max_diff_nan_windows": float(d[has_nan].max()) if has_nan.any() else 0.0,
        "note": "Thresholds come from the LORO predictions (models that did not see the test run); the exported model is trained on all runs, so its scores on E7 itself are optimistic.",
    }
    json.dump(card, open(out / "model_card.json", "w"), indent=1)
    print(json.dumps({k: card[k] for k in ("alarm_thresholds_on_p", "onnx_max_diff")}, indent=1))
    print(json.dumps(card["loro_eval"], indent=1, default=float))


if __name__ == "__main__":
    main()
