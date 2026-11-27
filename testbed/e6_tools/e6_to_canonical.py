#!/usr/bin/env python3
"""Convert one E6 testbed session into the canonical srsRAN CSVs of the dataset handoff (one CSV per run).

Inputs
  --runs-dir  the e6_runs/ folder written by run_e6.sh / udp_load.py
              (runs_manifest.csv, *_send.csv = bytes sent per 250 ms wall-clock bin, *_recv.csv = bytes the UE received)
  --gnb-log   the gNB text log (/tmp/gnb.log) with "[METRICS ] Scheduler cell ..." and "Scheduler UE ..." lines
  --out       output folder (one srsran_<run>.csv per run + conversion_report.txt)

ONE BIN = ONE gNB METRICS REPORT (250 slots = 250 ms of radio time).
A ZMQ testbed can run a little slower than real time (e.g. one report every 0.28 s of wall-clock time instead of 0.25 s).
So bins follow the gNB's report grid, and the bytes offered and received are counted over the exact wall-clock span
of each report, interpolated from the 250 ms traffic logs. This keeps the series gap-free, and the delivered/offered
ratio does not depend on the slow-down. t_s counts radio time (bin x 0.25 s).

Columns (as in HANDOFF.md, "E6: the srsRAN testbed"):
  source=srsran, experiment=srsran/<run>, trial, condition, ue=UE_1, bin, t_s, n_ue_active, traffic_class=embb,
  slicing_enabled=0, serving_cell=1, cell_granted_prbs (= pdsch_rbs_per_slot x nof_dl_slots of the report),
  cell_util (= cell_granted_prbs / 13000), dl_cqi, ul_sinr (pusch_snr_db), dl_mbps, ul_mbps (dl/ul_brate in Mbit/s),
  ul_error_pct (nok / (ok + nok) x 100, empty if no UL transmissions),
  dl_offered_bytes (UDP bytes actually sent towards the UE during the report), dl_served_bytes (bytes the UE received).
A missing gNB report leaves a gap in `bin` (it is not filled).

Time alignment: the traffic logs use unix time; the gNB log prints wall-clock time without a zone. The script tries
UTC and +/-5:30 (IST) plus small shifts, and keeps the offset where the gNB downlink rate best matches the UE's
received rate. The offset and the match are printed; a weak match is flagged.

Usage:  python3 e6_to_canonical.py --runs-dir e6_runs --gnb-log /tmp/gnb.log --out canonical
"""
import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TRAFFIC_BIN = 0.25           # udp_load.py logging interval (wall clock)
RADIO_BIN = 0.25             # one gNB report = 250 slots = 250 ms radio time
PRB_PER_BIN = 13000          # 52 PRBs x 250 slots, fixed by the handoff
UNITS = {"": 1, "k": 1e3, "M": 1e6, "G": 1e9}
TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)")
KV = re.compile(r"(\w+)=([^\s]+)")


def rate_bps(v):
    m = re.match(r"^([0-9.]+)([kMG]?)bps$", v or "")
    return float(m.group(1)) * UNITS[m.group(2)] if m else np.nan


def with_units(v):
    """'2.8M' / '450k' / '0' -> number."""
    m = re.match(r"^([0-9.]+)([kMG]?)$", str(v))
    return float(m.group(1)) * UNITS[m.group(2)] if m else np.nan


def num(v):
    try:
        return float(str(v).rstrip("%"))
    except ValueError:
        return np.nan


def parse_gnb_log(path):
    cell, ue = [], []
    with open(path, errors="replace") as f:
        for line in f:
            if "[METRICS" not in line or "Scheduler" not in line:
                continue
            m = TS.match(line)
            if not m:
                continue
            t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp()   # naive -> treat as UTC
            kv = dict(KV.findall(line))
            if "Scheduler cell" in line:
                cell.append({"t": t, "prbs": num(kv.get("pdsch_rbs_per_slot", "nan")) * num(kv.get("nof_dl_slots", "nan"))})
            elif "Scheduler UE" in line:
                ue.append({"t": t, "rnti": kv.get("rnti"), "cqi": num(kv.get("cqi", "nan")),
                           "dl_bps": rate_bps(kv.get("dl_brate")), "ul_bps": rate_bps(kv.get("ul_brate")),
                           "pusch_snr_db": num(kv.get("pusch_snr_db", "nan")),
                           "ul_ok": num(kv.get("ul_nof_ok", "nan")), "ul_nok": num(kv.get("ul_nof_nok", "nan")),
                           "dl_bs": with_units(kv.get("dl_bs", "nan"))})
    if not cell or not ue:
        sys.exit(f"no '[METRICS ] Scheduler cell/UE' lines found in {path} - is metrics logging (enable_log) on?")
    cell, ue = pd.DataFrame(cell).sort_values("t"), pd.DataFrame(ue).sort_values("t")
    if ue.rnti.nunique() > 1:     # single-UE testbed: keep the UE that carried the traffic
        keep = ue.groupby("rnti").dl_bps.sum().idxmax()
        print(f"note: {ue.rnti.nunique()} RNTIs in the log; keeping {keep} (most DL traffic)")
        ue = ue[ue.rnti == keep]
    # attach the cell report printed together with each UE report (same slot boundary, microseconds apart)
    rep = pd.merge_asof(ue, cell, on="t", direction="nearest", tolerance=0.05).reset_index(drop=True)
    return rep


def cumulative(df, col):
    """Cumulative bytes as a function of wall-clock time, from 250 ms bins (linear inside a bin)."""
    t = np.concatenate([[df.bin_abs.iloc[0] * TRAFFIC_BIN], (df.bin_abs.values + 1) * TRAFFIC_BIN])
    c = np.concatenate([[0.0], np.cumsum(df[col].values.astype(float))])
    return t, c


def report_bytes(rep_t, span, tc):
    """Bytes in (rep_t - span, rep_t]; span may be a scalar or one value per report."""
    t, c = tc
    return np.interp(rep_t, t, c) - np.interp(rep_t - span, t, c)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--gnb-log", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--offset-s", type=float, default=None, help="force the gNB-log time offset in seconds (skip the search)")
    a = ap.parse_args()
    rd, out = Path(a.runs_dir), Path(a.out); out.mkdir(parents=True, exist_ok=True)
    man = pd.read_csv(rd / "runs_manifest.csv")
    rep = parse_gnb_log(a.gnb_log)
    period = float(np.median(np.diff(rep.t.values)))
    d = np.diff(rep.t.values, prepend=rep.t.values[0] - period)
    rep["span"] = np.where((d > 0.5 * period) & (d < 1.5 * period), d, period)   # a missing report -> use the typical span
    lines = [f"gNB log: {len(rep)} UE reports, {pd.to_datetime(rep.t.min(), unit='s')} .. {pd.to_datetime(rep.t.max(), unit='s')} (as UTC)",
             f"gNB report period: {period:.3f} s wall clock (0.250 = real time; {period/RADIO_BIN:.2f}x slower than real time)"]
    if period > 0.5:
        lines.append("  WARNING: much slower than real time (e.g. multi-UE broker in the path) - do not use this data")

    runs = []
    for _, r in man.iterrows():
        s = pd.read_csv(rd / r.send_csv).sort_values("bin_abs"); v = pd.read_csv(rd / r.recv_csv).sort_values("bin_abs")
        runs.append(dict(run=Path(r.send_csv).stem.replace("_send", ""), trial=int(r.seed), t0=float(r.t_start_unix),
                         t1=float(r.t_end_unix), tx=cumulative(s, "tx_bytes"), nominal=cumulative(s, "offered_bytes_nominal"),
                         rx=cumulative(v, "rx_bytes"), send=s,
                         dsum=cumulative(v.assign(dp=v.mean_delay_ms.fillna(0) * v.rx_pkts), "dp"), npk=cumulative(v, "rx_pkts")))

    def served_rate(off):
        tt, gg, rr = [], [], []
        for R in runs:
            m = (rep.t + off > R["t0"] + 1) & (rep.t + off < R["t1"] - 1)
            x = rep[m]
            tt.append(x.t + off); gg.append(x.dl_bps / 1e6)
            rr.append(report_bytes((x.t + off).values, x.span.values, R["rx"]) * 8 / x.span.values / 1e6)
        return np.concatenate(gg) if gg else np.array([]), np.concatenate(rr) if rr else np.array([])

    if a.offset_s is None:
        best = (-2.0, 0.0)
        for tz in (0.0, -5.5 * 3600, 5.5 * 3600):
            for shift in np.arange(-3.0, 3.01, 0.05):
                g, r = served_rate(tz + shift)
                if len(g) < 40 or np.std(g) == 0 or np.std(r) == 0:
                    continue
                c = float(np.corrcoef(g, r)[0, 1])
                if c > best[0]:
                    best = (c, tz + shift)
        corr, off = best
        lines.append(f"time offset applied to gNB log: {off/3600:+.3f} h ({off:+.2f} s); match corr(gNB DL, UE rx) = {corr:.2f}"
                     + ("" if corr >= 0.6 else "  <-- WEAK: check clocks / that the log covers the runs"))
    else:
        off = a.offset_s; lines.append(f"time offset forced: {off:+.2f} s")

    for R in runs:
        x = rep[(rep.t + off - period >= R["t0"]) & (rep.t + off <= R["t1"])].copy()
        if x.empty:
            lines.append(f"{R['run']}: NO gNB reports inside the run window - skipped"); continue
        tw = (x.t + off).values
        sp = x.span.values
        x["offered"] = report_bytes(tw, sp, R["tx"]); x["nominal"] = report_bytes(tw, sp, R["nominal"])
        x["served"] = report_bytes(tw, sp, R["rx"])
        npk = report_bytes(tw, sp, R["npk"]); x["delay"] = np.where(npk > 0, report_bytes(tw, sp, R["dsum"]) / np.maximum(npk, 1e-9), np.nan)
        k = np.concatenate([[0], np.cumsum(np.maximum(1, np.rint(np.diff(x.t.values) / period)))]).astype(int)  # missing report = gap
        tot = x.ul_ok + x.ul_nok
        canon = pd.DataFrame({
            "source": "srsran", "experiment": f"srsran/{R['run']}", "trial": R["trial"], "condition": "alt_low_high",
            "ue": "UE_1", "bin": k, "t_s": k * RADIO_BIN, "n_ue_active": 1, "traffic_class": "embb",
            "slicing_enabled": 0, "serving_cell": 1, "cell_granted_prbs": x.prbs.values,
            "cell_util": x.prbs.values / PRB_PER_BIN, "dl_cqi": x.cqi.values, "ul_sinr": x.pusch_snr_db.values,
            "dl_mbps": x.dl_bps.values / 1e6, "ul_mbps": x.ul_bps.values / 1e6,
            "ul_error_pct": np.where(tot > 0, x.ul_nok / tot.where(tot > 0, 1) * 100, np.nan),
            "dl_offered_bytes": np.round(x.offered.values).astype(int), "dl_served_bytes": np.round(x.served.values).astype(int),
            "dl_buffer_bytes": x.dl_bs.values,      # EXTRA (not an input of the main model): gNB DL buffer occupancy
            "dl_delay_ms": x.delay.values,          # EXTRA: mean one-way delay of the UDP packets received in the bin
        })
        canon = canon[(canon.dl_offered_bytes > 0) & canon.cell_granted_prbs.notna()].drop_duplicates(["experiment", "ue", "bin"])
        f = out / f"srsran_{R['run']}.csv"; canon.to_csv(f, index=False)
        ratio = (canon.dl_served_bytes / canon.dl_offered_bytes).values
        st = ratio < 0.5
        onsets = int((st[1:] & ~st[:-1]).sum())
        gaps = int((np.diff(canon.bin.values) > 1).sum())
        hi = x["nominal"] > 0
        ach = float(np.median(x.offered[hi] / x.nominal[hi])) if hi.any() else float("nan")
        lines.append(f"{R['run']}: {len(canon)} bins, {gaps} gaps; starved (ratio<0.5) {st.mean():.1%} of bins; "
                     f"~{onsets} onsets before hysteresis; cell_util max {canon.cell_util.max():.2f}; "
                     f"sender reached {ach:.0%} of target; -> {f.name}")
        if canon.cell_util.max() > 1.0001:
            lines.append(f"  WARNING: cell_util > 1 in {R['run']}; check the PRB fields")
    txt = "\n".join(lines); print(txt); (out / "conversion_report.txt").write_text(txt + "\n")


if __name__ == "__main__":
    main()
