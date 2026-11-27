#!/usr/bin/env python3
"""Same-session control check (26 Nov): baseline (non-predictor) controllers re-run in the fixed-reader session vs their
earlier values ON THE SAME SEEDS. Rule fixed before the runs: a controller is 'stable' if the 95 % block-bootstrap CIs of
old and new overlap for BOTH the primary metric (stall % single UE / victim starvation % E2) AND goodput (cell goodput for E2).
Usage: control_check.py steady|cross|e2   -> writes FINAL/control_check_<kind>.json; exit 0 = all stable, 1 = not, 2 = no data."""
import glob
import importlib.util
import json
import re
import sys
from pathlib import Path

import pandas as pd

W = Path("/home/oran/Desktop/oran-work"); E = W / "e2_kit"; F = W / "FINAL"


def mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


CA = mod(W / "e6_tools_conf" / "conf_analysis.py", "conf_analysis")
EA = mod(E / "e2_analysis.py", "e2_analysis")
RUN_RE = re.compile(r"cl_s(\d+)_(\w+?)_send\.csv$")
SINGLE = {
    "steady": dict(ctls=["none", "reactive"], old=["e6_tools_cap24/closed_loop_pooled_s1234_cap24"],
                   new=["e6_tools_fix/closed_loop_control", "e6_tools_fix/closed_loop_control_ext"]),
    "cross": dict(ctls=["static16", "reactive"], old=["e6_tools_cap24/cross_traffic_cap24", "e6_tools_conf/cross_traffic_s3456"],
                  new=["e6_tools_fix/cross_traffic_control", "e6_tools_fix/cross_traffic_control_ext"]),
}
E2 = dict(ctls=["none", "static", "reactive"], old=[E / "runs"], new=[E / "runs_control", E / "runs_control_ext"])


def single_runs(folders, ctl):
    out = {}
    for fo in folders:
        for f in sorted(glob.glob(str(W / fo / "cl_s*_send.csv"))):
            m = RUN_RE.search(Path(f).name)
            if m and m.group(2) == ctl:
                out[int(m.group(1))] = CA.load_run(f)
    return out


def e2_runs(folders, ctl):
    out = {}
    for fo in folders:
        if not (fo / "manifest.csv").exists():
            continue
        man = pd.read_csv(fo / "manifest.csv")
        man = man[(man.status == "ok") & (man.controller == ctl)].sort_values("run").drop_duplicates(["seed"])
        for _, r in man.iterrows():
            out.setdefault(int(r.seed), EA.load_run(fo / r.run, float(r.t_start_unix), float(r.t_end_unix)))
    return out


def overlap(a, b, k):
    return not (a[k + "_hi"] < b[k + "_lo"] or b[k + "_hi"] < a[k + "_lo"])


def main(kind):
    if kind == "e2":
        cfg, load, pool, keys = E2, e2_runs, EA.pooled, ["starved_pct", "cell_goodput"]
    else:
        cfg, load, pool, keys = SINGLE[kind], single_runs, CA.pooled_with_ci, ["stall_pct", "goodput_mbps"]
    res, all_ok, any_data = [], True, False
    for c in cfg["ctls"]:
        new = load(cfg["new"], c); old = load(cfg["old"], c)
        seeds = sorted(set(new) & set(old))
        if not seeds:
            continue
        any_data = True
        o = pool([old[s] for s in seeds]); n = pool([new[s] for s in seeds]); oa = pool(list(old.values()))
        row = dict(controller=c, seeds=seeds, old_all_seeds=sorted(old))
        for k in keys:
            row[k] = dict(old=[o[k], o[k + "_lo"], o[k + "_hi"]], new=[n[k], n[k + "_lo"], n[k + "_hi"]],
                          old_all=[oa[k], oa[k + "_lo"], oa[k + "_hi"]], overlap=bool(overlap(o, n, k)),
                          new_point_in_old_ci=bool(o[k + "_lo"] <= n[k] <= o[k + "_hi"]))
        row["stable"] = all(row[k]["overlap"] for k in keys)
        all_ok &= row["stable"]; res.append(row)
        print(f"{kind} {c} seeds {seeds}: " + "; ".join(
            f"{k} old {row[k]['old'][0]:.2f} [{row[k]['old'][1]:.2f}, {row[k]['old'][2]:.2f}] new {row[k]['new'][0]:.2f} "
            f"[{row[k]['new'][1]:.2f}, {row[k]['new'][2]:.2f}] overlap={row[k]['overlap']}" for k in keys) + f" -> stable={row['stable']}")
    json.dump(dict(kind=kind, keys=keys, rule="95% CIs (same seeds) overlap for every key", all_stable=all_ok and any_data, rows=res),
              open(F / f"control_check_{kind}.json", "w"), indent=1)
    if not any_data:
        print(f"{kind}: no control data"); return 2
    print(f"{kind}: {'baselines stable across sessions' if all_ok else 'NOT stable - re-run the remaining baseline seeds'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
