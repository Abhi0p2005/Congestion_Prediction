#!/usr/bin/env python3
"""Host-side E2 controller (multi-UE E2 experiment, 25 Nov 2026). The ONLY predictor process of a run.

Follows the gNB metrics log (250 ms radio reports). For every report of the VICTIM (UE1, RNTI 0x4601) it computes:
  p        ONNX model on the victim's last 10 reports (inputs as in the package's model card), alarm = p >= threshold
  starved  observed starvation: delivered / offered bytes of the victim over the last report span (SD x 0.25 s wall,
           from the victim's udp_load send/recv logs) < 0.5
Trigger by mode:  none = never | static = always | reactive = starved | predictive = alarm | hybrid = alarm OR starved
Action (same for all modes): on a trigger cap every aggressor (gNB-CU-UE-F1AP-IDs --aggr) to max --cap % PRBs;
release (max 100 %) after --hold-reports reports (default 12 = 3 s radio time) without a trigger.
The desired caps are written atomically to --ctl (read by the e2_actuator xApp in the RIC container).
Log: one CSV row per victim report (--out).
"""
import argparse
import csv
import json
import os
import re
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


class Tail:
    """Incremental reader of a growing udp_load CSV -> {bin_abs: bytes_column}."""
    def __init__(self, path, col):
        self.path, self.col, self.f, self.hdr, self.d = path, col, None, None, {}

    def poll(self):
        # FIX 26 Nov 12:35: the writer flushes its header only with the first data row; accept the header only as a
        # complete line (else retry later) and keep a partial trailing line for the next poll.
        if self.f is None:
            if not os.path.exists(self.path):
                return
            self.f = open(self.path); self.part = ""
        if self.hdr is None:
            pos = self.f.tell(); line = self.f.readline()
            if not line.endswith("\n") or self.col not in line:
                self.f.seek(pos); return
            self.hdr = line.strip().split(",")
        data = self.part + self.f.read()
        lines = data.split("\n"); self.part = lines.pop()
        for line in lines:
            p = line.strip().split(",")
            if len(p) == len(self.hdr) and p[0].isdigit():
                self.d[int(p[0])] = float(p[self.hdr.index(self.col)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", required=True, choices=["none", "static", "reactive", "predictive", "hybrid"])
    ap.add_argument("--gnb-log", default="/tmp/gnb.log"); ap.add_argument("--pkg", required=True)
    ap.add_argument("--threshold", default="5pct"); ap.add_argument("--victim-rnti", default="0x4601")
    ap.add_argument("--aggr", default="1,2"); ap.add_argument("--cap", type=int, default=20)
    ap.add_argument("--hold-reports", type=int, default=12); ap.add_argument("--sd", type=float, default=3.0)
    ap.add_argument("--ctl", required=True); ap.add_argument("--send-csv", required=True); ap.add_argument("--recv-csv", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    card = json.load(open(os.path.join(a.pkg, "model_card.json")))
    names = card["input"]["features_in_order"]
    thr = float(card["alarm_thresholds_on_p"][a.threshold])
    sess = ort.InferenceSession(os.path.join(a.pkg, "model.onnx"), providers=["CPUExecutionProvider"])
    aggr = [x for x in a.aggr.split(",") if x]
    seq = 0

    def write_ctl(capped):
        nonlocal seq
        seq += 1
        tmp = a.ctl + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"seq": seq, "caps": {u: (a.cap if capped else 100) for u in aggr}}, f)
        os.replace(tmp, a.ctl)

    capped = a.mode == "static"
    write_ctl(capped)
    tx, rx = Tail(a.send_csv, "tx_bytes"), Tail(a.recv_csv, "rx_bytes")
    win = deque(maxlen=10); last_k = None; k = -1; cell_prbs = float("nan"); last_trig = -10 ** 9
    nspan = max(1, int(round(a.sd)))                         # wall bins per report
    fo = open(a.out, "w", newline=""); w = csv.writer(fo)
    w.writerow(["wall_unix", "report_unix", "k", "p", "alarm", "offered_B", "received_B", "starved", "trigger", "capped", "seq",
                "latency_ms"] + names)
    f = open(a.gnb_log, errors="replace"); f.seek(0, os.SEEK_END)
    print(f"e2_controller: mode {a.mode}, model {a.pkg} ({len(names)} inputs), threshold {a.threshold} = {thr:.4f}, "
          f"cap aggressors {aggr} to {a.cap} %, hold {a.hold_reports} reports, pid {os.getpid()}", flush=True)
    part = ""                                           # FIX 26 Nov: never use a partially written line
    while True:
        line = f.readline()
        if not line:
            time.sleep(0.02); continue
        if not line.endswith("\n"):
            part += line; continue
        line, part = part + line, ""
        if "[METRICS" not in line or "Scheduler" not in line:
            continue
        kv = dict(KV.findall(line))
        if "Scheduler cell" in line:
            cell_prbs = num(kv.get("pdsch_rbs_per_slot", "nan")) * num(kv.get("nof_dl_slots", "nan")); k += 1
            continue
        if kv.get("rnti") != a.victim_rnti:
            continue
        t0 = time.time()
        m = TS.match(line)
        t_rep = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp() if m else float("nan")
        if last_k is not None and last_k != k - 1:
            win.clear()                                       # never cross a gap
        last_k = k
        ok, nok = num(kv.get("ul_nof_ok", "nan")), num(kv.get("ul_nof_nok", "nan"))
        allv = {"cell_util": cell_prbs / 13000, "dl_cqi": num(kv.get("cqi", "nan")), "ul_sinr": num(kv.get("pusch_snr_db", "nan")),
                "dl_mbps": unit(kv.get("dl_brate"), "bps") / 1e6, "ul_mbps": unit(kv.get("ul_brate"), "bps") / 1e6,
                "ul_error_pct": nok / (ok + nok) * 100 if (ok + nok) > 0 else float("nan"), "dl_buffer_bytes": unit(kv.get("dl_bs"))}
        row = [allv.get(n, float("nan")) for n in names]
        win.append(row)
        p = float("nan"); alarm = 0
        if len(win) == 10:
            p = float(sess.run(["p"], {"kpm": np.array([win], dtype=np.float32)})[0][0]); alarm = int(p >= thr)
        tx.poll(); rx.poll()
        cur = int(time.time() // 0.25)
        bins = range(cur - nspan, cur)                        # last complete wall bins = one report span
        off = sum(tx.d.get(b, 0) for b in bins); got = sum(rx.d.get(b, 0) for b in bins)
        starved = int(off > 0 and got / off < 0.5)
        trig = {"none": 0, "static": 1, "reactive": starved, "predictive": alarm, "hybrid": int(alarm or starved)}[a.mode]
        new = capped
        if a.mode == "static":
            new = True
        elif trig:
            new = True; last_trig = k
        elif capped and k - last_trig >= a.hold_reports:
            new = False
        if new != capped:
            capped = new; write_ctl(capped)
        w.writerow([f"{time.time():.3f}", f"{t_rep:.3f}", k, f"{p:.5f}", alarm, int(off), int(got), starved, trig, int(capped), seq,
                    f"{(time.time() - t0) * 1000:.2f}"] + [f"{v:.4f}" for v in row])
        if k % 20 == 0:
            fo.flush()


if __name__ == "__main__":
    main()
