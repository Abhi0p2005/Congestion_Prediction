# srsRAN O-RAN Testbed Dataset: Congestion, Starvation and Closed-Loop Control

Measurements from a live srsRAN 5G testbed (gNB, srsUE, Open5GS core, ZMQ virtual radio, O-RAN SC near-RT RIC):
per-report gNB KPMs, per-250-ms traffic counters, live predictor outputs and controller actions, for 1 UE and 3 UEs.
Collected 15-27 Nov 2026 for the project **Congestion Prediction for O-RAN** (COEP Technological University, Pune).
Code, models and analysis: the rest of this repository ([top-level README](../README.md)).

| | |
|---|---|
| Runs | 21 single-UE training runs, 106 single-UE closed-loop runs (incl. 4 TCP and 6 static-cap runs), 10 multi-UE (E7) runs, 44 multi-UE E2-RC runs |
| Time resolution | gNB metrics every 250 ms of radio time; traffic counters in 250-ms bins |
| Size | 150 MB (logs and large CSVs gzipped) |
| License | [CC BY 4.0](LICENSE) (this folder only; the code is MIT) |

## Layout

```
e6_single_ue/
  collection/v1_steps | v2_ramps | v3_ramps     21 runs (3 x 7) used to train the single-UE stall predictor
      run<date>_<time>_s<seed>_send.csv / _recv.csv / _ul.txt, runs_manifest.csv,
      gnb_metrics_ws.jsonl.gz (gNB metrics over the websocket), v3: gnb.log.gz
  closed_loop/<date>_<setting>[_oldreader|_fixreader|_control]/
      manifest.csv, cl_s<seed>_<controller>_send.csv / _recv.csv (+ _cross.csv / _crossrecv.csv for cross traffic),
      xapp_predictions.csv(.gz) (live predictor: inputs, p, alarm), xapp_lite.log.gz, gnb_*.log.gz,
      closed_loop_summary.csv
e7_multi_ue/
  runs/<run>/  send_ueN.csv, recv_ueN.csv, gnb.log.gz, mem.csv; runs/manifest.csv
  canonical/   one ML-ready table per run (per UE, per 250-ms bin: KPMs, offered/served bytes, buffer, delay, role)
  labels_per_run.csv, e7_per_run_ue.csv
e2_rc/
  runs_oldreader/ runs_fixreader/ runs_control/   <run>/ send_ueN.csv, recv_ueN.csv, controller.csv,
                  controller.log, actuator.log, gnb.log.gz, mem.csv; manifest.csv per folder
```

## Experiments

| Folder | What | Runs |
|---|---|---|
| `e6_single_ue/collection` | 1 UE, real time, UDP load: v1 steps, v2 ramps (37.4 Mbit/s scale), v3 ramps (24 Mbit/s), 7 min each | 21 |
| `e6_single_ue/closed_loop/*steady*` | steady cell, offered load up to 24 Mbit/s, 6 min, controllers none / reactive / bufrule / predictive / hybrid | 36 |
| `e6_single_ue/closed_loop/*cross*` | changing capacity: cross traffic ON 6-10 Mbit/s for 10-25 s, OFF 15-30 s, controllers static16 / reactive / bufrule / predictive / hybrid | 60 |
| `e6_single_ue/closed_loop/2026-11-15_static_cap` | fixed send limits 14 / 16 / 18 Mbit/s, seeds 1-2 | 6 |
| `e6_single_ue/closed_loop/2026-11-25_tcp_context` | one TCP flow (CUBIC, BBR) under the same cross traffic, iperf3 + 4 Hz ping | 4 |
| `e7_multi_ue` | 3 UEs, slow-down x3, 10 min: 1 victim (steady 60-90 % of capacity) + 2 aggressors (ramped LOW 10-30 % / HIGH 80-200 %), victim rotated | 10 |
| `e2_rc` | 3 UEs + near-RT RIC; xApp caps the aggressors to 20 % PRBs (E2SM-RC Style 2 Action 6); victim intermittent (ON 20-40 s at 60-90 %, OFF 10-30 s at 5 %); controllers none / static / reactive / predictive / hybrid | 44 (2 invalid) |

**Reader flag.** Folders marked `_oldreader` were driven by a live predictor whose log reader sometimes read a
partially written line (about 5 % NaN inputs in `xapp_predictions.csv` / `controller.csv`). `_fixreader` and
`_control` folders use the fixed reader. Controllers that do not use the predictor (none, static, static16, reactive)
are unaffected by the flag. Use the manifests' `status` column: only `ok` runs are valid.

## Columns

**`*_send.csv`** (sender, one row per 250-ms bin): `bin_abs` (absolute bin index), `t_unix` (bin start, VM clock),
`phase`, `phase_kind` (warmup / step / ramp / ON / OFF ...), `rate_mbps` (target rate), `offered_bytes_nominal`,
`tx_bytes`, `tx_pkts`; closed loop also `control` (controller), `m` (rate factor 0.1-1 applied by the controller),
`trigger` (1 = controller fired in this bin).

**`*_recv.csv`** (receiver in the UE namespace): `bin_abs`, `t_unix`, `rx_bytes`, `rx_pkts`, `lost_pkts`,
`mean_delay_ms` (one-way delay; sender and receiver share the VM clock).

**`xapp_predictions.csv`** (single-UE live predictor, one row per gNB report): `report_unix` (gNB timestamp),
`wall_unix`, `p` (model probability), `alarm`, `threshold`, inputs `cell_util`, `dl_cqi`, `ul_sinr`, `dl_mbps`,
`ul_mbps`, `ul_error_pct`, `dl_buffer_bytes`, `buffer_growth` (over 10 reports), `bufrule_alarm`, `latency_ms`.

**`controller.csv`** (E2-RC host controller, per victim report): `p`, `alarm`, `offered_B`, `received_B`, `starved`,
`trigger`, `capped`, `seq` (E2 command sequence), `latency_ms` and the 7 inputs.

**`canonical/*.csv`** (E7, per UE per bin): `source, experiment, trial, condition, ue, bin, t_s, n_ue_active,
traffic_class, slicing_enabled, serving_cell, cell_granted_prbs, cell_util, dl_cqi, ul_sinr, dl_mbps, ul_mbps,
ul_error_pct, dl_offered_bytes, dl_served_bytes, dl_buffer_bytes, dl_delay_ms, ue_id, rnti, role, sd, phase_kind,
report_unix`. Same KPM names and units as the simulation / TRACTOR tables of the ML side.

**`gnb*.log.gz`**: srsRAN gNB log with `[METRICS ]` lines (MAC cell, Scheduler cell, Scheduler UE). Scheduler UE lines
carry `cqi`, `pusch_snr_db`, `dl_brate`, `ul_brate`, `ul_nof_ok`, `ul_nof_nok`, `dl_bs` (DL buffer) per RNTI.

## KPM definitions and labels

- `cell_util` = `pdsch_rbs_per_slot * nof_dl_slots / 13000`; `dl_cqi` = `cqi`; `ul_sinr` = `pusch_snr_db`;
  `dl_mbps` / `ul_mbps` = gNB `dl_brate` / `ul_brate` (per radio second); `ul_error_pct` = `ul_nof_nok / (ok + nok) * 100`;
  `dl_buffer_bytes` = `dl_bs` (not a 3GPP KPM).
- **Stall** (single UE): bin mean delay > 200 ms. **Starvation** (multi-UE): delivered / offered < 0.5 in a bin, with a
  2-bin hysteresis. **Onset**: not starved now, starved 4 bins (1 s radio) later.
- Multi-UE runs are slowed down x3 by the ZMQ broker: 1 s wall = 1/3 s radio; gNB rates are per radio second,
  traffic counters per wall second.

## Setup

Cell: NR band 3 FDD, 10 MHz, 15 kHz SCS (52 PRB), ZMQ virtual radio, single cell. srsRAN Project gNB `d2f4b70dda`,
srsUE `eea87b1d8`, Open5GS v2.7.0, oran-sc-ric `621ade2` (i-release). Ubuntu 22.04 VM, 8 vCPU, 8 GB RAM.
Scripts, versions and known issues: [`testbed/README.md`](../testbed/README.md).

## Known limitations

- Emulated radio (ZMQ): no fading or real RF impairments; one cell.
- Multi-UE: no uplink data streams (srsUE crash under UL load); UL BLER through the broker 33-50 %.
- Rates below 0.96 Mbit/s are not sent by the sender (offered = 0 in those bins; treated as gaps).
- Single runs can differ between sessions (one static16 run: 17.6 % vs 0.7 % stall); compare within a session.
- Not included: raw UE logs, pcaps, multi-UE stability attempts, interrupted exploratory sessions, runs flagged
  INVALID (VM freeze).

## Citation

If you use this dataset, please cite the repository: Congestion Prediction for O-RAN, COEP Technological
University, Pune, 2026, https://github.com/Abhi0p2005/Congestion_Prediction.

The ML side also uses the [TRACTOR](https://github.com/genesys-neu/TRACTOR) dataset, which is not part of this
folder; get it from its authors under its own license.
