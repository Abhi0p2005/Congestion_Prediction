#!/usr/bin/env python3
"""Emulation speed from a gNB log: wall-clock time between 'Scheduler cell' reports (each = 250 slots = 250 ms emulated).
Usage: python3 timescale.py gnb.log [more logs...]
Prints speed = emulated/wall (1.0 = real time): mean, median, p5, p95, interval CV.
Report intervals > 2 s are treated as pauses (VM suspended / clock stepped): listed and excluded from the stats.
"""
import sys, re
from datetime import datetime
import statistics as st

for p in sys.argv[1:]:
    ts = []
    with open(p, "rb") as f:
        for raw in f:
            if b"Scheduler cell" in raw:
                m = re.match(rb"(\d{4}-\d\d-\d\dT[\d:.]+)", raw)
                if m:
                    ts.append(datetime.fromisoformat(m.group(1).decode()).timestamp())
    iv = [b - a for a, b in zip(ts, ts[1:])][5:]  # skip start-up
    pauses = [x for x in iv if x > 2.0]
    iv = [x for x in iv if 0 < x <= 2.0]
    if len(iv) < 10:
        print(f"{p}: too few reports"); continue
    sp = sorted(0.25 / x for x in iv)
    q = lambda a, f: a[int(f * (len(a) - 1))]
    print(f"{p}\n  reports {len(ts)}, active wall {sum(iv):.0f} s, mean speed {0.25*len(iv)/sum(iv):.3f}x real time, "
          f"median {q(sp,.5):.3f}, p5 {q(sp,.05):.3f}, p95 {q(sp,.95):.3f}, interval CV {st.pstdev(iv)/st.mean(iv):.2f}"
          + (f"\n  PAUSES (report gaps > 2 s, excluded): {[round(x, 1) for x in pauses]}" if pauses else ""))
