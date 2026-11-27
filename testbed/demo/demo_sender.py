#!/usr/bin/env python3
"""Demo sender = the ORIGINAL udp_load.py sender (e6_tools/udp_load.py, imported unchanged) with one addition for the
live demo: the controller can be switched while it runs. Every 250 ms it reads the control file (default /tmp/demo_control,
written by the dashboard button): "none" or "predictive" (also accepts "reactive", "bufrule").
Switching to "none" resets the rate factor to 1 (send the full demand).

Usage: python3 demo_sender.py --dst 10.45.1.2 --port 5201 --cap 24 --minutes 60 --seed 1 --out live/send_ue1.csv \
           --recv-csv live/recv_ue1.csv [--alarm-file /tmp/congestion_alarm] [--control-file /tmp/demo_control]
"""
import argparse
import os
import sys

KIT = os.environ.get("E6_TOOLS", "/home/oran/Desktop/oran-work/e6_tools")
sys.path.insert(0, KIT)
import udp_load as U  # noqa: E402  (original, unchanged)

ap = argparse.ArgumentParser()
ap.add_argument("--dst", required=True); ap.add_argument("--port", type=int, default=5201)
ap.add_argument("--cap", type=float, default=24); ap.add_argument("--minutes", type=float, default=60)
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out", required=True)
ap.add_argument("--recv-csv", default=None); ap.add_argument("--alarm-file", default="/tmp/congestion_alarm")
ap.add_argument("--control-file", default="/tmp/demo_control"); ap.add_argument("--recover", type=float, default=0.025)
a = ap.parse_args()
MODES = ("none", "predictive", "reactive", "bufrule")
_orig_step = U.Controller.step


def step(self, cur_bin, txb):
    try:
        m = open(a.control_file).read().strip()
    except OSError:
        m = self.mode
    if m in MODES and m != self.mode:
        print(f"demo_sender: controller {self.mode} -> {m}", flush=True)
        self.mode = m
        if m == "none":
            self.m = 1.0
    return _orig_step(self, cur_bin, txb)


U.Controller.step = step
try:
    first = open(a.control_file).read().strip()
except OSError:
    first = "none"
args = argparse.Namespace(dst=a.dst, port=a.port, control=first if first in MODES else "none", alarm_file=a.alarm_file,
                          recv_csv=a.recv_csv, recover=a.recover, static_mbps=16.0)
sched = U.make_schedule(a.cap, a.minutes, a.seed, [40, 80], [120, 300], [10, 40])
U.send(args, sched, a.out)
