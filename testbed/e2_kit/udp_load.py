#!/usr/bin/env python3
"""Fixed-rate UDP load generator for the E6 testbed runs (single UE).

Like `iperf3 -u -b <rate>` (fixed rate, no congestion control), but the rate can change
WITHOUT stopping the stream, so there are no gaps at the moments congestion starts.
Both ends log bytes per 250 ms bin on the machine's clock (bin = floor(unix_time / 0.25)),
so the logs line up with the gNB metrics.

  recv     run inside the UE's namespace; logs bytes received per bin -> dl_served_bytes
  send     run on the host/core side towards the UE's IP; follows a rate schedule and
           logs bytes sent per bin -> dl_offered_bytes
  capacity send at a high rate for a while and report what got through (Mbps)

Examples (single UE in netns ue1, UE IP 10.45.1.2):
  sudo ip netns exec ue1 python3 udp_load.py recv --port 5201 --out recv_run1.csv
  python3 udp_load.py capacity --dst 10.45.1.2 --rate 80 --seconds 20 --recv-csv recv_cap.csv
  python3 udp_load.py send --dst 10.45.1.2 --cap 30 --minutes 7 --seed 1 --out send_run1.csv

Schedule (send): cycles of LOW (40-80 % of capacity, 10-40 s), RAMP (linear increase over 8-20 s) and HIGH
(120-300 %, 10-30 s), random but reproducible with --seed. Congestion therefore builds up gradually, as in a real
cell. With one UE a bin is starved (delivered/offered < 0.5) only when offered > ~2x capacity, so roughly half of
the ramps end in starvation and the rest only saturate the cell.
"""
import argparse
import csv
import os
import random
import socket
import struct
import sys
import time

BIN = 0.25
PKT = 1200                       # UDP payload bytes (fits the default 1500 MTU of the tunnel)
HDR = struct.Struct("!QdI")      # seq, send time, phase id


def binid(t):
    return int(t // BIN)


# ------------------------------------------------------------------ receiver
def recv(a):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    s.bind(("0.0.0.0", a.port))
    s.settimeout(0.05)
    f = open(a.out, "w", newline=""); w = csv.writer(f)
    w.writerow(["bin_abs", "t_unix", "rx_bytes", "rx_pkts", "lost_pkts", "mean_delay_ms"])
    cur, nbytes, npk, dsum, last_seq, lost = binid(time.time()), 0, 0, 0.0, None, 0
    print(f"recv: listening on UDP {a.port}, writing {a.out} (Ctrl+C to stop)", flush=True)
    try:
        while True:
            try:
                data = s.recv(65535); now = time.time()
            except socket.timeout:
                data, now = None, time.time()
            b = binid(now)
            while b > cur:                                   # close finished bins (also empty ones)
                w.writerow([cur, f"{cur*BIN:.2f}", nbytes, npk, lost, f"{dsum/npk*1e3:.2f}" if npk else ""])
                f.flush(); cur += 1; nbytes = npk = lost = 0; dsum = 0.0
            if data:
                seq, ts, _ = HDR.unpack_from(data)
                nbytes += len(data); npk += 1; dsum += now - ts
                if last_seq is not None and seq > last_seq + 1:
                    lost += seq - last_seq - 1
                last_seq = seq if last_seq is None else max(last_seq, seq)
    except KeyboardInterrupt:
        pass
    f.close(); print("recv: stopped")


# ------------------------------------------------------------------ sender
def make_cross_schedule(minutes, seed, on_mbps, on_s, off_s):
    """Background (cross) traffic to the same UE that NO controller manages: OFF / ON bursts. Seeded, so every controller
    of the same seed faces the same bursts at the same times (relative to the run start)."""
    rnd = random.Random(1000 + seed); sched, t = [], 0.0
    while t < minutes * 60:
        off = rnd.uniform(*off_s); on = rnd.uniform(*on_s); r = rnd.uniform(*on_mbps)
        sched += [(off, 0.0, 0.0, "off"), (on, r, r, "on")]; t += off + on
    return sched


def make_schedule(cap, minutes, seed, low, high, dur, ramp=(8, 20)):
    """Cycles of LOW (steady) -> RAMP (linear increase) -> HIGH (steady) -> back to LOW.
    Entries: (duration_s, rate_start_mbps, rate_end_mbps, kind). Congestion builds up gradually during RAMP,
    as in a real cell, so the KPMs can show it coming. HIGH targets span 120-300 % of capacity: only some ramps
    go past ~200 % and starve the UE, so a saturated cell is not automatically a starved one."""
    rng = random.Random(seed)
    sched, t = [(10.0, 0.5 * cap, 0.5 * cap, "warmup")], 10.0
    while t < minutes * 60:
        lo = rng.uniform(*low) / 100 * cap
        hi = rng.uniform(*high) / 100 * cap
        d_lo, d_ramp, d_hi = rng.uniform(*dur), rng.uniform(*ramp), rng.uniform(dur[0], dur[1] * 0.75)
        sched += [(d_lo, lo, lo, "low"), (d_ramp, lo, hi, "ramp"), (d_hi, hi, hi, "high")]
        t += d_lo + d_ramp + d_hi
    return sched


def make_onoff_schedule(cap, minutes, seed, on, off_pct, on_s, off_s):
    """ADDED 25 Nov (E2 experiment): intermittent VICTIM. ON on_s s at on% of capacity, OFF off_s s at off_pct %.
    Starts with OFF. Seeded (Random(20000 + seed)) so every controller of a seed sees the same victim demand."""
    rng = random.Random(20000 + seed)
    sched, t = [(10.0, off_pct / 100 * cap, off_pct / 100 * cap, "warmup")], 10.0
    while t < minutes * 60:
        d_off, d_on = rng.uniform(*off_s), rng.uniform(*on_s)
        r = rng.uniform(*on) / 100 * cap
        sched += [(d_off, off_pct / 100 * cap, off_pct / 100 * cap, "off"), (d_on, r, r, "on")]
        t += d_off + d_on
    return sched


class Controller:
    """Closed-loop rate control. The SAME rule for every trigger, so only the trigger's timing differs:
    on a trigger (checked every 250 ms, at most one back-off per second) the sending rate is halved (m <- m/2, floor 0.1);
    without a trigger it recovers additively (m <- m + recover per 250 ms, up to 1). Sent rate = demand x m.
    Triggers:  none        never (uncontrolled baseline)
               reactive    a stall is already happening: the UE's packets waited > 200 ms in the latest complete bin
                           (receiver log) - the same event the predictor forecasts, observed instead of predicted
               predictive  the live model's alarm (xapp_lite alarm file): "a stall starts within 1 s"
               bufrule     simple non-ML rule: gNB DL buffer grew by >= 250 kB over the last 10 reports (alarm file)
               static      no feedback at all: a fixed speed limit (sent = min(demand, --static-mbps)); fairness baseline"""

    def __init__(self, mode, alarm_file, recv_csv, recover):
        self.mode, self.alarm_file, self.recv_csv, self.recover = mode, alarm_file, recv_csv, recover
        self.m, self.last_backoff, self.tx_hist, self.rx, self.stale = 1.0, 0.0, {}, {}, 0
        self._rf = None

    def _read_recv(self):
        if self._rf is None:
            if not self.recv_csv or not os.path.exists(self.recv_csv):
                return
            self._rf = open(self.recv_csv); self._rf.readline()
        for line in self._rf.readlines():
            p = line.strip().split(",")
            if len(p) >= 6 and p[0].isdigit():
                self.rx[int(p[0])] = float(p[5]) if p[5] else 0.0          # mean delay (ms) of that bin

    def trigger(self, cur_bin):
        if self.mode in ("none", "static"):
            return 0
        if self.mode == "hybrid":                      # ADDED 25 Nov (conference): model alarm OR observed stall
            self._read_recv()                          # observed stall: exactly the reactive test below
            done = [b for b in range(cur_bin - 4, cur_bin) if b in self.rx]
            stall = bool(done) and self.rx[done[-1]] > 200.0
            alarm = 0                                  # model alarm: exactly the predictive test below
            try:
                f = open(self.alarm_file).read().split()
                if time.time() - float(f[6]) <= 2.0:
                    alarm = int(f[0])
                else:
                    self.stale += 1
            except (OSError, ValueError, IndexError):
                self.stale += 1
            return int(stall or bool(alarm))
        if self.mode == "reactive":
            self._read_recv()
            done = [b for b in range(cur_bin - 4, cur_bin) if b in self.rx]
            return int(bool(done) and self.rx[done[-1]] > 200.0)
        try:
            f = open(self.alarm_file).read().split()
            alarm, bufalarm, wall = int(f[0]), int(f[4]), float(f[6])
        except (OSError, ValueError, IndexError):
            self.stale += 1; return 0
        if time.time() - wall > 2.0:                       # predictor not updating -> no alarm
            self.stale += 1; return 0
        return alarm if self.mode == "predictive" else bufalarm

    def step(self, cur_bin, tx_bytes_of_closed_bin):
        self.tx_hist[cur_bin - 1] = tx_bytes_of_closed_bin
        trig = self.trigger(cur_bin)
        if self.mode == "static":
            return 0
        now = time.time()
        if trig and now - self.last_backoff >= 1.0:
            self.m = max(0.1, self.m * 0.5); self.last_backoff = now
        elif not trig:
            self.m = min(1.0, self.m + self.recover)
        return trig


def send(a, schedule, log_path):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8 << 20)
    dst = (a.dst, a.port)
    f = open(log_path, "w", newline=""); w = csv.writer(f)
    w.writerow(["bin_abs", "t_unix", "phase", "phase_kind", "rate_mbps", "offered_bytes_nominal", "tx_bytes", "tx_pkts",
                "control", "m", "trigger"])
    ctl = Controller(getattr(a, "control", "none"), getattr(a, "alarm_file", None), getattr(a, "recv_csv", None),
                     getattr(a, "recover", 0.025))
    trig = 0
    pad = bytes(PKT - HDR.size)
    seq = 0
    t0 = time.time()
    total = sum(x[0] for x in schedule)
    print(f"send: {len(schedule)} phases, {total/60:.1f} min -> {a.dst}:{a.port}, log {log_path}", flush=True)
    cur = binid(t0); txb = txp = 0
    phase_end = t0; credit = 0.0; last = t0
    try:
        for pid, (dur, r0, r1, kind) in enumerate(schedule):
            phase_start = phase_end; phase_end += dur
            print(f"  phase {pid:3d} {kind:6s} {r0:7.2f} -> {r1:7.2f} Mbps over {dur:5.1f} s", flush=True)
            while True:
                now = time.time()
                if now >= phase_end:
                    break
                dem = (r0 + (r1 - r0) * (now - phase_start) / dur) * 1e6 / 8               # demand (linear in time)
                if ctl.mode == "static":                                                  # fixed speed limit, no feedback
                    ctl.m = min(1.0, a.static_mbps * 1e6 / 8 / max(dem, 1.0))
                bps = dem * ctl.m
                credit = min(credit + (now - last) * bps, max(bps * 0.01, PKT))   # at most 10 ms burst (FIX 25 Nov: >= 1 packet, else rates < 0.96 Mbit/s sent nothing)
                last = now
                while credit >= PKT:
                    s.sendto(HDR.pack(seq, time.time(), pid) + pad, dst)
                    seq += 1; credit -= PKT; txb += PKT; txp += 1
                b = binid(time.time())
                while b > cur:
                    rr = rate_at(schedule, t0, cur)
                    w.writerow([cur, f"{cur*BIN:.2f}", rr[0], rr[2], f"{rr[1]:.3f}", int(rr[1] * 1e6 * BIN / 8), txb, txp,
                                ctl.mode, f"{ctl.m:.3f}", trig])
                    f.flush(); cur += 1
                    trig = ctl.step(cur, txb); txb = txp = 0
                time.sleep(0.0005)
    except KeyboardInterrupt:
        print("send: interrupted")
    f.close(); print(f"send: done, {seq:,} packets" + (f"; predictor unavailable in {ctl.stale} checks" if ctl.stale else ""))
    return seq


def rate_at(schedule, t0, b):
    """Nominal (phase id, rate, kind) at the middle of bin b."""
    t = b * BIN + BIN / 2 - t0; acc = 0.0
    for pid, (d, r0, r1, k) in enumerate(schedule):
        if t < acc + d:
            return pid, r0 + (r1 - r0) * max(0.0, t - acc) / d, k
        acc += d
    return len(schedule) - 1, schedule[-1][2], schedule[-1][3]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("recv"); r.add_argument("--port", type=int, default=5201); r.add_argument("--out", required=True)
    for name in ("send", "capacity", "cross"):
        p = sub.add_parser(name)
        p.add_argument("--dst", required=True, help="UE IP, e.g. 10.45.1.2")
        p.add_argument("--port", type=int, default=5201)
    op = sub.add_parser("onoff", help="ADDED 25 Nov: intermittent victim (ON/OFF)")
    op.add_argument("--dst", required=True); op.add_argument("--port", type=int, default=5201)
    op.add_argument("--cap", type=float, required=True); op.add_argument("--minutes", type=float, default=10)
    op.add_argument("--seed", type=int, default=1); op.add_argument("--on", type=float, nargs=2, default=[60, 90])
    op.add_argument("--off-pct", type=float, default=5); op.add_argument("--on-s", type=float, nargs=2, default=[20, 40])
    op.add_argument("--off-s", type=float, nargs=2, default=[10, 30]); op.add_argument("--out", required=True)
    xp = sub.choices["cross"]
    xp.add_argument("--minutes", type=float, default=6); xp.add_argument("--seed", type=int, default=1)
    xp.add_argument("--on-mbps", type=float, nargs=2, default=[6, 10]); xp.add_argument("--on-s", type=float, nargs=2, default=[10, 25])
    xp.add_argument("--off-s", type=float, nargs=2, default=[15, 30]); xp.add_argument("--out", required=True)
    sp = sub.choices["send"]
    sp.add_argument("--cap", type=float, required=True, help="measured capacity in Mbps (from 'capacity')")
    sp.add_argument("--minutes", type=float, default=7)
    sp.add_argument("--seed", type=int, default=1)
    sp.add_argument("--low", type=float, nargs=2, default=[40, 80], help="LOW phase range, %% of capacity")
    sp.add_argument("--high", type=float, nargs=2, default=[120, 300], help="HIGH phase range, %% of capacity")
    sp.add_argument("--dur", type=float, nargs=2, default=[10, 40], help="phase duration range, s")
    sp.add_argument("--out", required=True)
    sp.add_argument("--control", choices=["none", "reactive", "predictive", "bufrule", "static", "hybrid"], default="none")
    sp.add_argument("--static-mbps", type=float, default=16.0, help="static: fixed sending limit (Mbps)")
    sp.add_argument("--alarm-file", default="/tmp/congestion_alarm", help="written by xapp_lite.py (predictive / bufrule)")
    sp.add_argument("--recv-csv", default=None, help="the receiver's CSV (reactive)")
    sp.add_argument("--recover", type=float, default=0.025, help="additive recovery of the rate factor per 250 ms")
    cp = sub.choices["capacity"]
    cp.add_argument("--rate", type=float, default=80, help="Mbps, well above the expected capacity")
    cp.add_argument("--seconds", type=float, default=20)
    cp.add_argument("--recv-csv", required=True, help="the CSV the receiver is writing")
    a = ap.parse_args()

    if a.mode == "recv":
        recv(a)
    elif a.mode == "onoff":
        a.control = "none"
        send(a, make_onoff_schedule(a.cap, a.minutes, a.seed, a.on, a.off_pct, a.on_s, a.off_s), a.out)
    elif a.mode == "cross":
        send(a, make_cross_schedule(a.minutes, a.seed, a.on_mbps, a.on_s, a.off_s), a.out)
    elif a.mode == "send":
        sched = make_schedule(a.cap, a.minutes, a.seed, a.low, a.high, a.dur)
        send(a, sched, a.out)
    else:
        t_start = time.time()
        send(a, [(a.seconds, a.rate, a.rate, "capacity")], "capacity_send.csv")
        time.sleep(1.0)
        rows = [r for r in csv.DictReader(open(a.recv_csv)) if float(r["t_unix"]) >= t_start + 5
                and float(r["t_unix"]) < t_start + a.seconds - 1]
        if not rows:
            sys.exit("no receiver rows in the window - is 'recv' running and writing that CSV?")
        mbps = sorted(int(r["rx_bytes"]) * 8 / BIN / 1e6 for r in rows)
        med = mbps[len(mbps) // 2]
        print(f"\nCAPACITY: median {med:.2f} Mbps delivered while offering {a.rate} Mbps "
              f"(bins used: {len(mbps)}). Use --cap {med:.1f} for 'send'.")


if __name__ == "__main__":
    main()
