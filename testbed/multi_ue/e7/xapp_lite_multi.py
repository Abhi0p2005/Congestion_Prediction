#!/usr/bin/env python3
"""Per-UE live congestion predictor for the multi-UE srsRAN testbed (xapp_lite.py with one window per RNTI).

Follows the gNB metrics log, keeps the last 10 reports of EVERY RNTI (cell_util from the cell line of the same report),
runs the same ONNX package as xapp_lite.py on each RNTI's window after every report and publishes:
  --alarm-file   one JSON line, rewritten atomically after every report:
                 {"report_unix":..., "wall":..., "thr":..., "ues": {"0x4601": {"p":..,"alarm":0/1,"buffer_growth":..,
                  "bufalarm":0/1}, ...}}
  --alarm-dir    (optional) additionally one xapp_lite-format file per RNTI: <dir>/congestion_alarm_<rnti>
                 "<alarm> <p> <thr> <buffer_growth> <bufalarm> <report_unix> <wall>" (read by udp_load.py)
  --out          predictions CSV with an rnti column (dashboard / analysis)
A window is reset when an RNTI misses a report (no window crosses a gap). Note: the ONNX models were trained on
single-UE E6 data at real time; on the throttled multi-UE testbed dl/ul_mbps are per RADIO second (gNB units).

Usage: python3 xapp_lite_multi.py --gnb-log /tmp/gnb.log --pkg ../../e6_tools/testbed_live_stall_kpm --out preds.csv
       python3 xapp_lite_multi.py --replay runs/<run>/gnb.log --pkg ... --out preds.csv   (offline, as fast as possible)
"""
import argparse
import csv
import json
import os
import re
import time
from collections import deque, defaultdict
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
            if st.st_ino != ino or st.st_size < f.tell():
                f.close(); f = open(path, errors="replace"); ino = os.fstat(f.fileno()).st_ino
        except FileNotFoundError:
            pass


def atomic_write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as fa:
        fa.write(text)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gnb-log", default="/tmp/gnb.log")
    ap.add_argument("--replay", default=None)
    ap.add_argument("--pkg", default="testbed_live_stall_kpm")
    ap.add_argument("--alarm-file", default="/tmp/congestion_alarm_multi.json")
    ap.add_argument("--alarm-dir", default=None)
    ap.add_argument("--out", default="xapp_multi_predictions.csv")
    ap.add_argument("--threshold", default=None)
    ap.add_argument("--bufrule-bytes", type=float, default=250e3)
    a = ap.parse_args()
    card = json.load(open(os.path.join(a.pkg, "model_card.json")))
    th = a.threshold or card["recommended_threshold"]
    thr = float(card["alarm_thresholds_on_p"][th]) if th in card["alarm_thresholds_on_p"] else float(th)
    sess = ort.InferenceSession(os.path.join(a.pkg, "model.onnx"), providers=["CPUExecutionProvider"])
    names = card["input"]["features_in_order"]
    ALL = ["cell_util", "dl_cqi", "ul_sinr", "dl_mbps", "ul_mbps", "ul_error_pct", "dl_buffer_bytes"]
    assert names == ALL[:len(names)], f"unexpected model inputs {names}"
    nfeat = len(names)
    wins = defaultdict(lambda: deque(maxlen=10))
    last_k = {}                       # rnti -> index of the cell report it was last seen in
    k = -1; cell_prbs = float("nan"); cur_t = None; state = {}
    if a.alarm_dir:
        os.makedirs(a.alarm_dir, exist_ok=True)
    fo = open(a.out, "w", newline=""); w = csv.writer(fo)
    w.writerow(["report_unix", "wall_unix", "rnti", "p", "alarm", "threshold"] + ALL + ["buffer_growth", "bufrule_alarm", "latency_ms"])
    print(f"xapp_lite_multi: model {a.pkg} ({nfeat} inputs), threshold {th} = {thr:.4f}; following {a.replay or a.gnb_log}", flush=True)
    n = 0; lats = []

    def publish(t_rep):
        if not state:
            return
        now = time.time()
        atomic_write(a.alarm_file, json.dumps({"report_unix": t_rep, "wall": now, "thr": thr, "ues": state}) + "\n")
        if a.alarm_dir:
            for r, s in state.items():
                atomic_write(os.path.join(a.alarm_dir, f"congestion_alarm_{r}"),
                             f"{s['alarm']} {s['p']:.5f} {thr:.5f} {s['buffer_growth']:.0f} {s['bufalarm']} {t_rep:.3f} {now:.3f}\n")

    for line in follow(a.replay or a.gnb_log, a.replay is not None):
        if "[METRICS" not in line or "Scheduler" not in line:
            continue
        m = TS.match(line)
        if not m:
            continue
        kv = dict(KV.findall(line))
        t_rep = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp()
        if "Scheduler cell" in line:
            if cur_t is not None:
                publish(cur_t)
            cell_prbs = num(kv.get("pdsch_rbs_per_slot", "nan")) * num(kv.get("nof_dl_slots", "nan"))
            k += 1; cur_t = t_rep; state = {}
            continue
        if "Scheduler UE" not in line:
            continue
        r = kv.get("rnti", "?")
        if r in last_k and last_k[r] != k - 1:
            wins[r].clear()                                  # missed a report -> never cross a gap
        last_k[r] = k
        ok, nok = num(kv.get("ul_nof_ok", "nan")), num(kv.get("ul_nof_nok", "nan"))
        row = [cell_prbs / 13000, num(kv.get("cqi", "nan")), num(kv.get("pusch_snr_db", "nan")),
               unit(kv.get("dl_brate"), "bps") / 1e6, unit(kv.get("ul_brate"), "bps") / 1e6,
               nok / (ok + nok) * 100 if (ok + nok) > 0 else float("nan"), unit(kv.get("dl_bs"))]
        win = wins[r]; win.append(row)
        if len(win) < 10:
            continue
        x = np.array([win], dtype=np.float32)[:, :, :nfeat]
        t0 = time.perf_counter(); p = float(sess.run(["p"], {"kpm": x})[0][0]); lat = (time.perf_counter() - t0) * 1000
        lats.append(lat)
        growth = win[-1][6] - win[0][6]
        alarm, bufalarm = int(p >= thr), int(growth >= a.bufrule_bytes)
        state[r] = dict(p=p, alarm=alarm, buffer_growth=growth, bufalarm=bufalarm)
        w.writerow([f"{t_rep:.3f}", f"{time.time():.3f}", r, f"{p:.5f}", alarm, f"{thr:.5f}"] + [f"{v:.4f}" for v in row]
                   + [f"{growth:.0f}", bufalarm, f"{lat:.3f}"])
        n += 1
        if n % 80 == 0:
            fo.flush()
            if not a.replay:
                print(f"  {n} predictions; " + ", ".join(f"{q}: p={s['p']:.3f} a={s['alarm']}" for q, s in state.items()), flush=True)
    if cur_t is not None:
        publish(cur_t)
    fo.close()
    if lats:
        l = np.array(lats)
        print(f"xapp_lite_multi: {n} predictions over {len(wins)} RNTIs -> {a.out}; inference latency ms: "
              f"median {np.median(l):.3f}, p99 {np.percentile(l, 99):.3f}, max {l.max():.3f}")


if __name__ == "__main__":
    main()
