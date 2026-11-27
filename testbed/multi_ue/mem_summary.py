#!/usr/bin/env python3
"""Peak/first/last memory from a mem_log.sh CSV (MB). Usage: python3 mem_summary.py mem.csv [--table]"""
import csv, sys

rows = list(csv.DictReader(open(sys.argv[1])))
if not rows:
    print("no samples"); sys.exit()

def col(c):
    return [int(r[c]) for r in rows if r.get(c, "").strip().lstrip("-").isdigit()]

def peak(c):
    v = col(c); return max(v) if v else None

sw = col("swap_used")
ues = [c for c in ("ue1_res", "ue2_res", "ue3_res") if col(c)]
out = {
    "samples": len(rows),
    "peak_used": peak("mem_used"), "min_avail": min(col("mem_avail")),
    "swap_first": sw[0], "swap_last": sw[-1], "swap_peak": max(sw), "swap_growth": sw[-1] - sw[0],
    "gnb_res_peak": peak("gnb_res"), "gnb_swap_peak": peak("gnb_swap"),
    "ue_res_peak": "/".join(str(peak(c)) for c in ues),
    "ue_swap_peak": "/".join(str(peak(c.replace("res", "swap"))) for c in ues),
    "broker_res_peak": peak("broker_res"), "docker_ctr_peak": peak("docker_ctr_mem"),
}
print(", ".join(f"{k} {v}" for k, v in out.items()))
