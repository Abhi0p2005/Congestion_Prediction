#!/usr/bin/env python3
"""Summarise a multi-UE attempt folder: per-RNTI gNB scheduler lines + per-UE UDP delivery.

Usage: python3 check_attempt.py <attempt_dir> [gnb_log]
Reads <dir>/udp_send_ue*.csv, <dir>/udp_recv_ue*.csv and the gNB log (default /tmp/gnb.log).
"""
import csv, glob, os, re, sys
from collections import Counter, defaultdict

d = sys.argv[1]
gnb_log = sys.argv[2] if len(sys.argv) > 2 else "/tmp/gnb.log"

# --- gNB: Scheduler UE lines per RNTI, and how many reports contain each RNTI
rnti_lines = Counter()
reports = 0
per_report = Counter()  # number of distinct RNTIs per Scheduler cell report
brate = defaultdict(list)
cur = set()
pat_ue = re.compile(r"Scheduler UE ue=\d+ .*?rnti=(0x[0-9a-f]+) .*?dl_brate=([\d.]+)([kM]?)bps")
with open(gnb_log, "rb") as f:
    for raw in f:
        line = raw.decode("utf-8", "replace")
        if "Scheduler cell" in line:
            if reports:
                per_report[len(cur)] += 1
            reports += 1
            cur = set()
        m = pat_ue.search(line)
        if m:
            r, v, suf = m.group(1), float(m.group(2)), m.group(3)
            v *= {"": 1e-6, "k": 1e-3, "M": 1.0}[suf]
            rnti_lines[r] += 1
            cur.add(r)
            brate[r].append(v)
print(f"gNB log {gnb_log}: {reports} cell reports")
print("  distinct RNTIs per report:", dict(sorted(per_report.items())))
for r, n in sorted(rnti_lines.items()):
    b = brate[r]
    busy = [x for x in b if x > 0.05]
    print(f"  {r}: {n} UE lines, dl_brate>0.05 Mbps in {len(busy)} reports, mean {sum(busy)/max(len(busy),1):.2f} Mbps")
for kw in ("release", "rlf", "radio link failure", "late", "underflow", "real-time"):
    pass

# --- UDP per UE
for s in sorted(glob.glob(os.path.join(d, "udp_send_ue*.csv"))):
    ue = re.search(r"ue(\d+)", os.path.basename(s)).group(1)
    r = os.path.join(d, f"udp_recv_ue{ue}.csv")
    tx = sum(int(x["tx_pkts"]) for x in csv.DictReader(open(s)))
    txb = sum(int(x["tx_bytes"]) for x in csv.DictReader(open(s)))
    rows = list(csv.DictReader(open(r))) if os.path.exists(r) else []
    rx = sum(int(x["rx_pkts"]) for x in rows)
    rxb = sum(int(x["rx_bytes"]) for x in rows)
    lost = sum(int(x["lost_pkts"]) for x in rows)
    act = [x for x in rows if int(x["rx_pkts"]) > 0]
    dl = sorted(float(x["mean_delay_ms"]) for x in act if x["mean_delay_ms"])
    p95 = dl[int(0.95 * (len(dl) - 1))] if dl else float("nan")
    # longest run of empty bins between first and last active bin (outage)
    longest = run = 0
    if act:
        i0 = rows.index(act[0]); i1 = rows.index(act[-1])
        for x in rows[i0:i1 + 1]:
            run = run + 1 if int(x["rx_pkts"]) == 0 else 0
            longest = max(longest, run)
    print(f"UE{ue}: tx {tx} pkts ({txb/1e6:.1f} MB), rx {rx} pkts ({rxb/1e6:.1f} MB), "
          f"delivered {100*rx/max(tx,1):.2f} %, receiver-counted lost {lost}, "
          f"active bins {len(act)}, longest gap {longest*0.25:.2f} s, "
          f"median delay {dl[len(dl)//2] if dl else float('nan'):.0f} ms, p95 {p95:.0f} ms")
