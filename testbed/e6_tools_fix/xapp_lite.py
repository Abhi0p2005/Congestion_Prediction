#!/usr/bin/env python3
"""Live congestion predictor for the srsRAN testbed ("xApp-lite").

Follows the gNB metrics log as it is written, keeps the last 10 reports of the UE, runs the ONNX model on every new
report and publishes the result:
  --alarm-file   one line, rewritten atomically after every report:
                 "<alarm 0/1> <p> <threshold> <buffer_growth_bytes> <report_unix_time> <wall_time>"
                 (read by udp_load.py --control predictive / bufrule, and by any dashboard)
  --out          CSV log of every prediction (for the dashboard and the analysis)

Usage: python3 xapp_lite.py --gnb-log /tmp/gnb.log --pkg testbed_live --alarm-file /tmp/congestion_alarm --out preds.csv
       python3 xapp_lite.py --replay old_gnb.log ...     (offline check: reads a finished log as fast as possible)
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import deque
from datetime import datetime, timezone

import numpy as np
import onnxruntime as ort

UNITS = {"": 1, "k": 1e3, "M": 1e6, "G": 1e9}
TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)")
KV = re.compile(r"(\w+)=([^\s]+)")


def unit(v, suffix=""):
    m = re.match(r"^([0-9.]+)([kMG]?)" + suffix + "$", v or "")
    return float(m.group(1)) * UNITS[m.group(2)] if m else float("nan")


def num(v):
    try:
        return float(str(v).rstrip("%"))
    except ValueError:
        return float("nan")


def follow(path, replay):
    """Yield lines of a growing file (like tail -F); handles truncation/rotation. replay=True: read once, no waiting."""
    while not os.path.exists(path):
        time.sleep(0.2)
    f = open(path, errors="replace")
    if not replay:
        f.seek(0, os.SEEK_END)
    ino = os.fstat(f.fileno()).st_ino
    part = ""                                           # FIX 26 Nov: never yield a partially written line
    while True:
        line = f.readline()
        if line:
            if not line.endswith("\n") and not replay:
                part += line; continue
            yield part + line; part = ""
            continue
        if replay:
            return
        time.sleep(0.05)
        try:
            st = os.stat(path)
            if st.st_ino != ino or st.st_size < f.tell():      # rotated or truncated
                f.close(); f = open(path, errors="replace"); ino = os.fstat(f.fileno()).st_ino
        except FileNotFoundError:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gnb-log", default="/tmp/gnb.log")
    ap.add_argument("--replay", default=None, help="offline: process this finished log once")
    ap.add_argument("--pkg", default="testbed_live_stall_kpm")
    ap.add_argument("--alarm-file", default="/tmp/congestion_alarm")
    ap.add_argument("--out", default="xapp_predictions.csv")
    ap.add_argument("--threshold", default=None, help="1pct / 5pct / 10pct or a number (default: card's recommended)")
    ap.add_argument("--bufrule-bytes", type=float, default=250e3, help="buffer growth over 10 reports that counts as a buffer-rule alarm")
    a = ap.parse_args()
    card = json.load(open(os.path.join(a.pkg, "model_card.json")))
    th = a.threshold or card["recommended_threshold"]
    thr = float(card["alarm_thresholds_on_p"][th]) if th in card["alarm_thresholds_on_p"] else float(th)
    sess = ort.InferenceSession(os.path.join(a.pkg, "model.onnx"), providers=["CPUExecutionProvider"])
    names = card["input"]["features_in_order"]
    ALL = ["cell_util", "dl_cqi", "ul_sinr", "dl_mbps", "ul_mbps", "ul_error_pct", "dl_buffer_bytes"]
    assert names == ALL[:len(names)], f"unexpected model inputs {names}"
    nfeat = len(names)
    win = deque(maxlen=10)
    cell_prbs = float("nan")
    fo = open(a.out, "w", newline=""); w = csv.writer(fo)
    w.writerow(["report_unix", "wall_unix", "p", "alarm", "threshold", "cell_util", "dl_cqi", "ul_sinr", "dl_mbps", "ul_mbps",
                "ul_error_pct", "dl_buffer_bytes", "buffer_growth", "bufrule_alarm", "latency_ms"])
    print(f"xapp_lite: model {a.pkg} ({nfeat} inputs: {', '.join(names)}), predicts: {card['output']}", flush=True)
    print(f"xapp_lite: alarm threshold {th} = {thr:.4f}; following {a.replay or a.gnb_log}", flush=True)
    n = 0
    for line in follow(a.replay or a.gnb_log, a.replay is not None):
        if "[METRICS" not in line or "Scheduler" not in line:
            continue
        m = TS.match(line)
        if not m:
            continue
        kv = dict(KV.findall(line))
        if "Scheduler cell" in line:
            cell_prbs = num(kv.get("pdsch_rbs_per_slot", "nan")) * num(kv.get("nof_dl_slots", "nan"))
            continue
        if "Scheduler UE" not in line:
            continue
        t_rep = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp()
        ok, nok = num(kv.get("ul_nof_ok", "nan")), num(kv.get("ul_nof_nok", "nan"))
        row = [cell_prbs / 13000, num(kv.get("cqi", "nan")), num(kv.get("pusch_snr_db", "nan")),
               unit(kv.get("dl_brate"), "bps") / 1e6, unit(kv.get("ul_brate"), "bps") / 1e6,
               nok / (ok + nok) * 100 if (ok + nok) > 0 else float("nan"), unit(kv.get("dl_bs"))]
        win.append(row)                                    # all 7 values are logged; the model gets the ones it was trained on
        if len(win) < 10:
            continue
        x = np.array([win], dtype=np.float32)[:, :, :nfeat]
        t0 = time.time(); p = float(sess.run(["p"], {"kpm": x})[0][0]); lat = (time.time() - t0) * 1000
        growth = win[-1][6] - win[0][6]
        alarm, bufalarm = int(p >= thr), int(growth >= a.bufrule_bytes)
        now = time.time()
        tmp = a.alarm_file + ".tmp"
        with open(tmp, "w") as fa:
            fa.write(f"{alarm} {p:.5f} {thr:.5f} {growth:.0f} {bufalarm} {t_rep:.3f} {now:.3f}\n")
        os.replace(tmp, a.alarm_file)
        w.writerow([f"{t_rep:.3f}", f"{now:.3f}", f"{p:.5f}", alarm, f"{thr:.5f}"] + [f"{v:.4f}" for v in row] + [f"{growth:.0f}", bufalarm, f"{lat:.2f}"])
        n += 1
        if n % 40 == 0:
            fo.flush()
            if not a.replay:
                print(f"  report {n}: p={p:.3f} alarm={alarm} buffer={row[6]/1e6:.2f} MB", flush=True)
    fo.close()
    print(f"xapp_lite: {n} predictions written to {a.out}")


if __name__ == "__main__":
    main()
