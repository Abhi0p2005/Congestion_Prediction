#!/usr/bin/env python3
"""De-duplicate the decision table of FINAL/RESULTS_SUMMARY.md and append the overnight results.
Usage: python3 finalize_summary.py   (paths are fixed; safe to run more than once: the overnight section is replaced)"""
import csv
import glob
import json
import re
import subprocess
from pathlib import Path

W = Path("/home/oran/Desktop/oran-work"); F = W / "FINAL"; M = W / "multi_ue"; E = M / "e7"
p = F / "RESULTS_SUMMARY.md"
s = p.read_text()
s = s.split("\n## Overnight pipeline results")[0]
# de-duplicate decision-table rows (identical text)
out, seen = [], set()
for line in s.splitlines():
    if line.startswith("| 24 Nov") or line.startswith("| 25 Nov"):
        if line in seen:
            continue
        seen.add(line)
    out.append(line)
s = "\n".join(out).rstrip("\n") + "\n"

L = ["", "## Overnight pipeline results", ""]
log = F / "overnight.log"
if log.exists():
    steps = [l for l in log.read_text().splitlines() if "STEP" in l]
    L += ["### Step log (FINAL/overnight.log)", "", "```"] + steps + ["```", ""]
# E7 runs
mf = E / "runs" / "manifest.csv"
if mf.exists():
    man = list(csv.DictReader(open(mf)))
    labs = {}
    lf = E / "results" / "labels_per_run.csv"  # per-UE starvation/onset counts
    if lf.exists():
        for r in csv.DictReader(open(lf)):
            labs.setdefault(r["run"], []).append(r)
    L += ["### E7 collection: every attempt", "", "| run | seed | victim | victim % | status | restarts before | emulation speed | swap growth (MB) | peak used (MB) | starved bins / onset events per UE |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in man:
        rd = E / "runs" / r["run"]
        sp = sw = pk = ""
        try:
            o = subprocess.run(["python3", str(M / "timescale.py"), str(rd / "gnb.log")], capture_output=True, text=True).stdout
            m = re.search(r"median ([0-9.]+), p5 ([0-9.]+), p95 ([0-9.]+)", o); sp = f"{m.group(1)} ({m.group(2)}-{m.group(3)})" if m else ""
            o = subprocess.run(["python3", str(M / "mem_summary.py"), str(rd / "mem.csv")], capture_output=True, text=True).stdout
            m1 = re.search(r"swap_growth (-?\d+)", o); m2 = re.search(r"peak_used (\d+)", o)
            sw, pk = (m1.group(1) if m1 else ""), (m2.group(1) if m2 else "")
        except Exception:
            pass
        lb = "; ".join(f"{x['ue']}({x['role'][0]}) {x['starved_bins']}/{x['onset_events']}" for x in labs.get(r["run"], []))
        L.append(f"| {r['run']} | {r['seed']} | UE{r['victim_ue']} | {r['victim_pct']} | {r['status']} | {r['restarts_before']} | {sp} | {sw} | {pk} | {lb} |")
    n_inv = sum(not r["status"].startswith("ok") for r in man)
    L += ["", f"Attempts: {len(man)}, invalid/failed: {n_inv}, seeds with a valid run: "
          f"{len({r['seed'] for r in man if r['status'] == 'ok'})}/10.", ""]
# attach statistics
af = M / "attempts" / "attach_log.csv"
if af.exists():
    a = list(csv.DictReader(open(af)))
    ok = [x for x in a if x["result"] == "ok"]
    first = [x for x in a if x["try"] == "1"]
    L += [f"### Attach (start_mue.sh, all of 24-25 Nov): {len(ok)}/{len(a)} tries succeeded; first-try success "
          f"{sum(x['result'] == 'ok' for x in first)}/{len(first)} starts; median time to attach "
          f"{sorted(int(x['seconds_to_attach']) for x in ok)[len(ok) // 2] if ok else 'n/a'} s.", ""]
# phase 3
for name, f in (("Cross traffic at cap 16.2 = LIGHT-LOAD session (single UE, original script; not the planned cap-24 test)", W / "e6_tools_p3" / "cross_traffic_cap16_lightload" / "closed_loop_summary.csv"),
                ("Closed loop seeds 3-4 at cap 16.2: UNUSABLE (interrupted by a VM pause at 00:41, only cl_s3_none partially ran)", W / "e6_tools_p3" / "closed_loop_cap16_INTERRUPTED_by_VM_pause" / "closed_loop_summary.csv"),
                ("Cross traffic at cap 24 (single UE, original script)", W / "e6_tools_cap24" / "cross_traffic_cap24" / "closed_loop_summary.csv"),
                ("Closed loop seeds 3-4 at cap 24 (single UE, original script)", W / "e6_tools_cap24" / "closed_loop_cap24" / "closed_loop_summary.csv"),
                ("Closed loop seeds 1-4 pooled at cap 24 (1-2 from e6_tools/closed_loop, 3-4 from cap-24 re-run)", W / "e6_tools_cap24" / "closed_loop_pooled_s1234_cap24" / "closed_loop_summary.csv"),
                ("Closed loop seeds 1-2 (original session, 15 Nov, cap 24)", W / "e6_tools" / "closed_loop" / "closed_loop_summary.csv")):
    L += [f"### {name}", ""]
    if f.exists():
        rows = list(csv.reader(open(f)))
        L += ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]
        for r in rows[1:]:
            L.append("| " + " | ".join(x if not re.match(r"^-?\d+\.\d{3,}$", x) else f"{float(x):.2f}" for x in r) + " |")
    else:
        L.append(f"(missing: {f})")
    L.append("")
cap = F / "phase3_capacity.txt"
if cap.exists():
    L += ["### Phase 3 capacity decision", "", "```", cap.read_text().strip(), "```", ""]
lat = F / "xapp_lite_multi_latency.txt"
if lat.exists():
    L += ["### Per-UE live predictor (xapp_lite_multi.py, replay)", "", "```", lat.read_text().strip(), "```", ""]
p.write_text(s + "\n".join(L) + "\n")
print(f"written {p}")
