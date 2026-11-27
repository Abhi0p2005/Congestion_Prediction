#!/usr/bin/env python3
"""Headless multi-UE ZMQ broker for srsRAN Project gNB + srsUE.

A block-for-block copy of the OFFICIAL srsRAN tutorial flowgraph (multi_ue_scenario.grc,
srsRAN_Project_docs, "srsRAN gNB with srsUE" -> Multi-UE Emulation), without the Qt GUI.

Downlink:  gNB TX (REQ source :2000) -> THROTTLE -> per-UE gain -> UE RX (REP sink :2X00)
Uplink:    UE TX (REQ source :2X01) -> per-UE gain -> ADD -> gNB RX (REP sink :2001)

The one thing the official graph has that the old broker_zmq.py did not is the THROTTLE:
the whole emulation runs slower than real time (slow-down ratio 4 by default) so that a
VM can keep the gNB and all UEs in step.

Start this LAST:  Open5GS -> gNB -> ALL UEs -> this broker.

Usage:  python3 multi_ue_broker.py --ues 3
        python3 multi_ue_broker.py --ues 2 --slow-down 6 --pathloss 0 10
"""
import argparse
import signal
import sys
import time

from gnuradio import blocks, gr, zeromq


class MultiUEBroker(gr.top_block):
    def __init__(self, n_ues, samp_rate, slow_down, pathloss_db, timeout=100, hwm=-1):
        gr.top_block.__init__(self, "multi_ue_broker", catch_exceptions=True)
        item = gr.sizeof_gr_complex

        gnb_tx = zeromq.req_source(item, 1, "tcp://127.0.0.1:2000", timeout, False, hwm)
        gnb_rx = zeromq.rep_sink(item, 1, "tcp://127.0.0.1:2001", timeout, False, hwm)
        throttle = blocks.throttle(item, samp_rate / slow_down, True)
        self.connect(gnb_tx, throttle)

        # uplink: sum of all UEs (Add needs >= 2 inputs, so a single UE goes through a plain copy)
        summer = blocks.add_cc(1) if n_ues > 1 else blocks.copy(item)
        self.connect(summer, gnb_rx)

        self._keep = [gnb_tx, gnb_rx, throttle, summer]
        for i in range(1, n_ues + 1):
            g = 10 ** (-pathloss_db[i - 1] / 20.0)
            # downlink
            dl = blocks.multiply_const_cc(g)
            ue_rx = zeromq.rep_sink(item, 1, f"tcp://127.0.0.1:{2000 + 100 * i}", timeout, False, hwm)
            self.connect(throttle, dl, ue_rx)
            # uplink
            ue_tx = zeromq.req_source(item, 1, f"tcp://127.0.0.1:{2001 + 100 * i}", timeout, False, hwm)
            ul = blocks.multiply_const_cc(g)
            self.connect(ue_tx, ul, (summer, i - 1) if n_ues > 1 else summer)
            self._keep += [dl, ue_rx, ue_tx, ul]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ues", type=int, default=3, help="number of UEs (ports 2100/2101, 2200/2201, ...)")
    ap.add_argument("--srate", type=float, default=11.52e6, help="must match base_srate in gNB and UE configs")
    ap.add_argument("--slow-down", type=float, default=4.0, help="emulation runs this many times slower than real time")
    ap.add_argument("--pathloss", type=float, nargs="*", default=None,
                    help="path loss in dB per UE (official example: 0 10 20); default 0 for all")
    a = ap.parse_args()
    pl = a.pathloss if a.pathloss else [0.0] * a.ues
    if len(pl) != a.ues:
        sys.exit(f"--pathloss needs {a.ues} values")

    tb = MultiUEBroker(a.ues, a.srate, a.slow_down, pl)

    def stop(*_):
        print("\nstopping broker"); tb.stop(); tb.wait(); sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print(f"broker: {a.ues} UE(s), srate {a.srate/1e6:.2f} MHz, slow-down x{a.slow_down:g}, pathloss {pl} dB")
    for i in range(1, a.ues + 1):
        print(f"  UE{i}: RX tcp://127.0.0.1:{2000+100*i} (broker binds)  TX tcp://127.0.0.1:{2001+100*i} (UE binds)")
    print("  gNB: TX tcp://127.0.0.1:2000 (gNB binds)  RX tcp://127.0.0.1:2001 (broker binds)")
    tb.start()
    print("running - Ctrl+C to stop")
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
