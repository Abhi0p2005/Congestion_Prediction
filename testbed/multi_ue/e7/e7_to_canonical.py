#!/usr/bin/env python3
"""Convert E7 multi-UE runs (run_e7.sh) into canonical per-UE CSVs. Based on e6_to_canonical.py (single UE).

Input   --runs-dir   folder with manifest.csv and one sub-folder per run (written by run_e7.sh):
                     <run>/gnb.log (the gNB log segment of that run), <run>/send_ue<i>.csv, <run>/recv_ue<i>.csv
Output  --out        e7_<run>.csv (all UEs of the run, one row per UE per gNB report), <run>_mapping.json,
                     conversion_report.txt

ONE BIN = ONE gNB METRICS REPORT (250 slots = 250 ms radio time). With the multi-UE broker the radio runs SD times
slower than real time (SD = slow-down, recorded in the manifest and in column `sd`), so one report spans ~SD x 0.25 s
wall clock. Bytes offered/received/delay are counted over each report's exact wall-clock span (interpolated from the
250 ms traffic logs), so the delivered/offered ratio, the label and the horizon are in radio time automatically.

UNITS:  dl_offered_bytes / dl_served_bytes / dl_buffer_bytes are bytes (unit-free).
        dl_mbps / ul_mbps are the gNB's own rates, i.e. per RADIO second (= SD x the wall-clock rate), exactly what a
        live xApp reading the gNB metrics sees. t_s is radio time (bin x 0.25 s). Traffic rates in the manifest
        (capacity, victim demand) are wall-clock Mbps.

Per row: cell_util / cell_granted_prbs are cell-wide (Scheduler cell line); dl_cqi, ul_sinr, dl_mbps, ul_mbps,
ul_error_pct, dl_buffer_bytes come from the UE's own RNTI line; dl_offered/served_bytes, dl_delay_ms from the UE's
traffic logs. Extra columns vs E6: ue_id, rnti, role (victim/aggressor), sd, phase_kind (the UE's own sender phase).

RNTI -> UE mapping: for every RNTI seen in the run, the correlation between its gNB DL bytes per report and each UE's
received bytes per report; RNTIs are assigned greedily by correlation, never giving one UE two RNTIs that are
present at the same time (so a re-attach with a new RNTI maps to the same UE). Score and byte agreement
(gNB DL bytes / UE received bytes, ~1.0-1.1 with headers) are reported per RNTI; weak matches are flagged.

Usage:  python3 e7_to_canonical.py --runs-dir runs --out canonical [--run <name> ...]
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TRAFFIC_BIN = 0.25
RADIO_BIN = 0.25
PRB_PER_BIN = 13000
UNITS = {"": 1, "k": 1e3, "M": 1e6, "G": 1e9}
TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+)")
KV = re.compile(r"(\w+)=([^\s]+)")


def rate_bps(v):
    m = re.match(r"^([0-9.]+)([kMG]?)bps$", v or "")
    return float(m.group(1)) * UNITS[m.group(2)] if m else np.nan


def with_units(v):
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
            t = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp()
            kv = dict(KV.findall(line))
            if "Scheduler cell" in line:
                cell.append({"tc": t, "prbs": num(kv.get("pdsch_rbs_per_slot", "nan")) * num(kv.get("nof_dl_slots", "nan"))})
            elif "Scheduler UE" in line:
                ue.append({"t": t, "rnti": kv.get("rnti"), "cqi": num(kv.get("cqi", "nan")),
                           "dl_bps": rate_bps(kv.get("dl_brate")), "ul_bps": rate_bps(kv.get("ul_brate")),
                           "pusch_snr_db": num(kv.get("pusch_snr_db", "nan")),
                           "ul_ok": num(kv.get("ul_nof_ok", "nan")), "ul_nok": num(kv.get("ul_nof_nok", "nan")),
                           "dl_bs": with_units(kv.get("dl_bs", "nan"))})
    if not cell or not ue:
        return None, None
    cell = pd.DataFrame(cell).sort_values("tc").reset_index(drop=True)
    period = float(np.median(np.diff(cell.tc.values)))
    d = np.diff(cell.tc.values, prepend=cell.tc.values[0] - period)
    cell["span"] = np.where((d > 0.5 * period) & (d < 1.5 * period), d, period)
    steps = np.maximum(1, np.rint(np.diff(cell.tc.values) / period)).astype(int)   # missing report / pause = gap
    cell["k"] = np.concatenate([[0], np.cumsum(steps)])
    ue = pd.DataFrame(ue).sort_values("t")
    rep = pd.merge_asof(ue, cell, left_on="t", right_on="tc", direction="nearest", tolerance=0.05)
    rep = rep.dropna(subset=["tc"]).drop_duplicates(["rnti", "k"]).reset_index(drop=True)
    return rep, period


def cumulative(df, col):
    t = np.concatenate([[df.bin_abs.iloc[0] * TRAFFIC_BIN], (df.bin_abs.values + 1) * TRAFFIC_BIN])
    c = np.concatenate([[0.0], np.cumsum(df[col].values.astype(float))])
    return t, c


def span_bytes(rep_t, span, tc):
    t, c = tc
    return np.interp(rep_t, t, c) - np.interp(rep_t - span, t, c)


def load_ue_logs(rd, n):
    ues = {}
    for i in range(1, n + 1):
        s = pd.read_csv(rd / f"send_ue{i}.csv").sort_values("bin_abs")
        v = pd.read_csv(rd / f"recv_ue{i}.csv").sort_values("bin_abs")
        ues[i] = dict(send=s, tx=cumulative(s, "tx_bytes"), rx=cumulative(v, "rx_bytes"),
                      npk=cumulative(v, "rx_pkts"),
                      dsum=cumulative(v.assign(dp=v.mean_delay_ms.fillna(0) * v.rx_pkts), "dp"))
    return ues


def convert_run(row, rd, out):
    run = row["run"]; n = int(row["n_ues"]); sd = float(row["sd"])
    lines = []
    rep, period = parse_gnb_log(rd / "gnb.log")
    if rep is None:
        return [f"{run}: no Scheduler cell/UE lines in gnb.log - skipped"], None
    t0, t1 = float(row["t_start_unix"]), float(row["t_end_unix"])
    ues = load_ue_logs(rd, n)
    lines.append(f"{run}: {rep.k.max() + 1} report slots, period {period:.3f} s wall ({period / RADIO_BIN:.2f}x real time; SD={sd:g}), "
                 f"RNTIs {sorted(rep.rnti.unique())}")
    if abs(period / RADIO_BIN - sd) > 0.15 * sd:
        lines.append(f"  WARNING: report period does not match SD={sd:g} (emulation not throttle-bound?)")

    # --- time offset between the gNB log (naive, printed as UTC) and unix time: total DL vs total received
    tot = rep.groupby("k").agg(t=("t", "first"), span=("span", "first"), dl=("dl_bps", "sum")).reset_index()

    # score = mean over RNTIs of the best correlation (per-RNTI DL vs any UE's received bytes). Per-UE series vary far
    # more than the cell total, which is flat when the cell is saturated (total-vs-total gave weak, biased offsets).
    per_r = {r: g for r, g in rep.groupby("rnti")}

    def score(off):
        cs = []
        for r, g in per_r.items():
            x = g[(g.t + off > t0 + 2) & (g.t + off < t1 - 2)]
            if len(x) < 40 or np.std(x.dl_bps) == 0:
                continue
            best = -1.0
            for u in ues.values():
                rx = span_bytes((x.t + off).values, x.span.values, u["rx"])
                if np.std(rx) > 0:
                    best = max(best, float(np.corrcoef(x.dl_bps.values, rx)[0, 1]))
            cs.append(best)
        return float(np.mean(cs)) if cs else -2.0
    best = max(((score(tz + sh), tz + sh) for tz in (0.0, -19800.0, 19800.0) for sh in np.arange(-3.0, 3.01, 0.05)))
    corr, off = best
    lines.append(f"  time offset {off:+.2f} s; mean best per-RNTI corr = {corr:.2f}" + ("" if corr >= 0.6 else "  <-- WEAK"))
    rep["tw"] = rep.t + off
    rep = rep[(rep.tw - rep.span >= t0) & (rep.tw <= t1)].copy()

    # --- RNTI -> UE mapping
    cand = []
    pres = {}
    for r, g in rep.groupby("rnti"):
        pres[r] = (g.tw.min(), g.tw.max())
        gb = g.dl_bps.values * RADIO_BIN / 8               # gNB DL bytes in the report (radio-time rate x 0.25 s)
        for i, u in ues.items():
            rx = span_bytes(g.tw.values, g.span.values, u["rx"])
            c = float(np.corrcoef(gb, rx)[0, 1]) if len(g) > 10 and np.std(gb) > 0 and np.std(rx) > 0 else -1.0
            agree = float(gb.sum() / rx.sum()) if rx.sum() > 0 else float("nan")
            cand.append((c, r, i, agree, len(g)))
    cand.sort(key=lambda z: -z[0])
    amap, used = {}, {i: [] for i in ues}
    for c, r, i, agree, nrep in cand:
        if r in amap:
            continue
        a0, a1 = pres[r]
        if any(not (a1 < b0 or b1 < a0) for b0, b1 in used[i]):
            continue
        amap[r] = dict(ue=i, corr=round(c, 3), bytes_gnb_over_ue=round(agree, 3), reports=int(nrep))
        used[i].append(pres[r])
    for r, m in amap.items():
        flag = "" if (m["corr"] >= 0.6 and 0.8 <= m["bytes_gnb_over_ue"] <= 1.3) else "  <-- CHECK"
        lines.append(f"  RNTI {r} -> UE{m['ue']}: corr {m['corr']:.2f}, gNB/UE bytes {m['bytes_gnb_over_ue']:.2f}, {m['reports']} reports{flag}")
    unm = sorted(set(rep.rnti) - set(amap))
    if unm:
        lines.append(f"  unmapped RNTIs (dropped): {unm}")

    roles = {int(row["victim_ue"]): "victim"}
    frames = []
    for r, m in amap.items():
        i = m["ue"]; u = ues[i]
        x = rep[rep.rnti == r].sort_values("k")
        tw, sp = x.tw.values, x.span.values
        off_b = span_bytes(tw, sp, u["tx"]); srv = span_bytes(tw, sp, u["rx"]); npk = span_bytes(tw, sp, u["npk"])
        dly = np.where(npk > 0.5, span_bytes(tw, sp, u["dsum"]) / np.maximum(npk, 1e-9), np.nan)
        s = u["send"]; idx = np.clip(np.searchsorted(s.bin_abs.values * TRAFFIC_BIN, tw - sp / 2) - 1, 0, len(s) - 1)
        tot_ok = x.ul_ok + x.ul_nok
        frames.append(pd.DataFrame({
            "source": "srsran", "experiment": f"srsran_e7/{run}", "trial": int(row["seed"]), "condition": "victim_aggressor",
            "ue": f"UE_{i}", "bin": x.k.values, "t_s": x.k.values * RADIO_BIN, "n_ue_active": 0, "traffic_class": "embb",
            "slicing_enabled": 0, "serving_cell": 1, "cell_granted_prbs": x.prbs.values,
            "cell_util": x.prbs.values / PRB_PER_BIN, "dl_cqi": x.cqi.values, "ul_sinr": x.pusch_snr_db.values,
            "dl_mbps": x.dl_bps.values / 1e6, "ul_mbps": x.ul_bps.values / 1e6,
            "ul_error_pct": np.where(tot_ok > 0, x.ul_nok / tot_ok.where(tot_ok > 0, 1) * 100, np.nan),
            "dl_offered_bytes": np.round(off_b).astype(int), "dl_served_bytes": np.round(srv).astype(int),
            "dl_buffer_bytes": x.dl_bs.values, "dl_delay_ms": dly,
            "ue_id": i, "rnti": r, "role": roles.get(i, "aggressor"), "sd": sd,
            "phase_kind": s.phase_kind.values[idx], "report_unix": np.round(tw, 3),
        }))
    if not frames:
        return lines + ["  no mapped UE rows"], None
    canon = pd.concat(frames)
    canon = canon[(canon.dl_offered_bytes > 0) & canon.cell_granted_prbs.notna()]
    canon["n_ue_active"] = canon.groupby("bin").ue.transform("nunique")
    canon = canon.sort_values(["ue_id", "bin"]).reset_index(drop=True)
    f = out / f"e7_{run}.csv"; canon.to_csv(f, index=False)
    json.dump(dict(run=run, offset_s=off, offset_corr=corr, period_s=period, sd=sd, mapping=amap, unmapped=unm),
              open(out / f"{run}_mapping.json", "w"), indent=1)
    for i, g in canon.groupby("ue_id"):
        ratio = (g.dl_served_bytes / g.dl_offered_bytes).values
        gaps = int((np.diff(g.bin.values) > 1).sum())
        lines.append(f"  UE{i} ({g.role.iloc[0]}): {len(g)} bins, {gaps} gaps, ratio<0.5 in {np.mean(ratio < 0.5):.1%} of bins, "
                     f"median ratio {np.median(ratio):.2f}")
    lines.append(f"  -> {f.name}")
    return lines, canon


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--run", nargs="*", default=None, help="only these runs")
    a = ap.parse_args()
    rd, out = Path(a.runs_dir), Path(a.out); out.mkdir(parents=True, exist_ok=True)
    man = pd.read_csv(rd / "manifest.csv")
    allines = []
    for _, row in man.iterrows():
        if a.run and row["run"] not in a.run:
            continue
        if str(row.get("status", "ok")) != "ok":
            allines.append(f"{row['run']}: status {row['status']} in manifest - skipped"); continue
        lines, _ = convert_run(row, rd / row["run"], out)
        print("\n".join(lines), flush=True); allines += lines
    (out / "conversion_report.txt").write_text("\n".join(allines) + "\n")


if __name__ == "__main__":
    main()
