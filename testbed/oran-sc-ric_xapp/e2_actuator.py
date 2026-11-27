#!/usr/bin/env python3
"""E2 actuator xApp (multi-UE E2 experiment, 25 Nov 2026). Thin actuator: the trigger logic runs on the host.

Polls a desired-state file (JSON, written atomically by the host controller), e.g.
    {"seq": 12, "caps": {"1": 20, "2": 20}}      # gNB-CU-UE-F1AP-ID -> max PRB ratio (%), 100 = no cap
Whenever the value for a UE changes it sends E2SM-RC Style 2 Action 6 "Slice-level PRB quota" (min 0, max = value,
dedicated 100, ack requested) to that UE. Every printed line (commands, RIC_CONTROL_ACK / FAILURE from the library) is
prefixed with the unix time in ms, so command -> ack -> effect latencies can be measured.
Run inside python_xapp_runner:  python3 -u /opt/xApps/e2_actuator.py --ctl /opt/xApps/e2ctl/desired.json
"""
import argparse
import json
import os
import signal
import sys
import threading
import time

from lib.xAppBase import xAppBase


class TS:
    """stdout wrapper: prefix every line with unix time (ms)."""
    def __init__(self, s):
        self.s, self.buf, self.lock = s, "", threading.Lock()

    def write(self, x):
        with self.lock:
            self.buf += x
            while "\n" in self.buf:
                line, self.buf = self.buf.split("\n", 1)
                self.s.write(f"{time.time():.3f} {line}\n")
            self.s.flush()

    def flush(self):
        self.s.flush()


sys.stdout = TS(sys.stdout)


class Actuator(xAppBase):
    def __init__(self, config, http_server_port, rmr_port):
        super().__init__(config, http_server_port, rmr_port)

    @xAppBase.start_function
    def start(self, e2_node_id, ctl, init_ues):
        applied = {}
        for u in init_ues:                                   # known initial state: no cap
            print(f"CMD ue={u} max=100 min=0 seq=init")
            self.e2sm_rc.control_slice_level_prb_quota(e2_node_id, int(u), 0, 100, dedicated_prb_ratio=100, ack_request=1)
            applied[str(u)] = 100
            time.sleep(0.05)
        last_seq = None
        while self.running:
            try:
                d = json.load(open(ctl))
            except (OSError, ValueError):
                time.sleep(0.02); continue
            if d.get("seq") != last_seq:
                last_seq = d.get("seq")
                for u, mx in d.get("caps", {}).items():
                    mx = int(mx)
                    if applied.get(u) != mx:
                        print(f"CMD ue={u} max={mx} min=0 seq={last_seq}")
                        self.e2sm_rc.control_slice_level_prb_quota(e2_node_id, int(u), 0, mx, dedicated_prb_ratio=100, ack_request=1)
                        applied[u] = mx
            time.sleep(0.02)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=""); ap.add_argument("--http_server_port", type=int, default=8090)
    ap.add_argument("--rmr_port", type=int, default=4560)   # RIC_CONTROL_ACK is routed to 10.0.2.20:4560 (routes.rtg)
    ap.add_argument("--e2_node_id", default="gnbd_001_001_00019b_0")
    ap.add_argument("--ran_func_id", type=int, default=3); ap.add_argument("--ctl", default="/opt/xApps/e2ctl/desired.json")
    ap.add_argument("--init_ues", default="", help="comma list of F1AP IDs reset to max 100 at start")
    a = ap.parse_args()
    x = Actuator(a.config, a.http_server_port, a.rmr_port)
    x.e2sm_rc.set_ran_func_id(a.ran_func_id)
    for sg in (signal.SIGQUIT, signal.SIGTERM, signal.SIGINT):
        signal.signal(sg, x.signal_handler)
    print(f"e2_actuator: node {a.e2_node_id}, ctl {a.ctl}, pid {os.getpid()}")
    x.start(a.e2_node_id, a.ctl, [u for u in a.init_ues.split(",") if u])
