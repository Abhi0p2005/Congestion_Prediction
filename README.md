# Congestion Prediction for O-RAN

Predicting and preventing radio-access congestion from standard O-RAN KPMs: models trained on simulation and real
O-RAN telemetry, tested and used for closed-loop control on a live srsRAN 5G testbed with a near-RT RIC.

B.Tech project, COEP Technological University, Pune (2026).

| | |
|---|---|
| **Inputs** | 6 KPMs every 250 ms: cell load, DL CQI, UL SINR, DL rate, UL rate, UL error rate (+ gNB DL buffer in the multi-UE models) |
| **Window** | last 10 reports (2.5 s) |
| **Target** | onset of starvation (delivered/offered < 0.5) or of a stall (packet delay > 200 ms) **1 s ahead** |
| **Data** | OMNeT++/Simu5G simulation, [TRACTOR](https://github.com/genesys-neu/TRACTOR) real O-RAN data, our srsRAN testbed (151 runs) |
| **Control** | sender-side rate control (single UE) and RAN-side PRB caps through E2SM-RC from an xApp (3 UEs) |

## Repository layout

```
ml/            Stage 2 ML: baselines, LSTM, TCN, calibration, ONNX export, Colab notebook (experiments E1-E5)
testbed/       srsRAN testbed: configs, start scripts, live predictors (xApp-lite), traffic generator,
               experiment and analysis scripts, ONNX model packages, demo  -> testbed/README.md
results/       final reports and tables
  FIXREADER_RESULTS.md   latest results: fixed-reader re-runs, same-session baseline control, direct differences
  E7_RESULTS.md          multi-UE per-UE starvation prediction (models, baselines, PR-AUC)
  CONF_RESULTS.md        single-UE closed loop + TCP context (predictor rows superseded by FIXREADER_RESULTS.md)
  E2_RESULTS.md          RAN-side control over E2 (predictor rows superseded by FIXREADER_RESULTS.md)
  tables/                CSV/JSON tables behind the reports; figures/ demo dashboard screenshots
data/          testbed dataset: E6 single UE, E7 multi UE, E2-RC runs (datasheet: data/README.md)
docs/
  EXPERIMENTS.md         every experiment, its design and the number of runs
  DATASET.md             where the data is and what it contains
  DECISION_LOG.md        every decision taken during the experiments, with time and reason
```

The measured testbed data (181 runs, 150 MB, CC BY 4.0) is in [`data/`](data/README.md), with a datasheet describing every file and column.

## Experiments

| ID | Train on | Test / run on | Question | Where |
|---|---|---|---|---|
| E1 | simulator | simulator (held out) | does the model work at all? | `ml/` |
| E2 | simulator | TRACTOR real data | does it transfer to real data? | `ml/` |
| E3 | simulator + 5/10/20 % real | TRACTOR real | how much real data helps? | `ml/` |
| E4 | TRACTOR real | TRACTOR real | upper bound | `ml/` |
| E5 | 4-6 users | 9-10 users | does it extrapolate to higher load? | `ml/` |
| E6 | testbed, 1 UE | live closed loop | can a live predictor prevent stalls? | `testbed/e6_tools*` |
| E7 | testbed, 3 UEs | leave-one-run-out | can per-UE starvation be predicted in a shared cell? | `testbed/multi_ue/e7` |
| E2-RC | E7 model | live, 3 UEs + near-RT RIC | can an xApp protect a victim UE by capping others' PRBs? | `testbed/e2_kit` |

Note: "E2" in `ml/` is the sim-to-TRACTOR transfer experiment; the RAN-control experiment over the E2 interface is
called E2-RC here (its report file is `results/E2_RESULTS.md`).

## Main results

**ML side (test PR-AUC, mean ± 95 % CI over 3 seeds, `ml/results/table_main.csv`):** gradient-boosted trees reach
0.39 on held-out simulation (E1) but transfer poorly to TRACTOR real data (E2: 0.018; base rate 0.004); a simple load
moving average (0.047) is the strongest E2 baseline. Training on real data (E4) gives 0.098 (GBT). LSTM and TCN do not
beat GBT. See `ml/README.md`.

**E7, multi-UE prediction (`results/E7_RESULTS.md`):** with the gNB DL buffer as a 7th input, a GBT predicts per-UE
starvation onset with PR-AUC 0.62 [0.53, 0.72] (base rate 0.046), catching 86 % of onsets at 5 % false-alarm time;
the 6 standard KPMs alone reach 0.15. For the victim UE (fair share, starved by aggressors) PR-AUC is 0.26 [0.14, 0.46].

**E6, single-UE closed loop (`results/FIXREADER_RESULTS.md`, all controllers from the same session):**

| | stall time, steady cell (seeds 1-4) | stall time, changing capacity (seeds 1-6) |
|---|---|---|
| none | 49.1 % | - |
| reactive (after an observed stall) | 10.9 % | 13.0 % |
| fixed limit static16 | - | 2.37 % |
| buffer rule | 3.14 % | 4.57 % |
| **predictive** (model alarm) | **0.02 %** | **0.46 %** |
| **hybrid** (alarm or observed stall) | **0.00 %** | **0.31 %** |

Under changing capacity predictive stalls 1.9 points less than the best fixed limit (95 % CI [0.1, 4.3], lower in 4 of
6 seeds) at 1.3 Mbit/s (about 9 %) less goodput, and 12.5 points less than reactive.

**E2-RC, RAN-side control with 3 UEs:** victim starvation none 39.0 %, reactive 3.3 %, predictive 2.43 %, hybrid 0.45 %,
static reservation 0 % (but aggressors capped 100 % of the time). Hybrid is significantly better than reactive (-3.1
points [-4.0, -2.2]) and predictive; predictive vs reactive is not significant. The victim's p95 queueing delay stays
about 8.9 s under every controller. PRB-cap latency: median 0.25 s radio time.

Confidence intervals: 30-s block bootstrap, 2000 resamples. Baselines re-run in the same session as the final runs were
stable (`results/FIXREADER_RESULTS.md`, "Same-session baseline control").

## Getting started

- **ML:** `pip install -r ml/requirements.txt`, then follow `ml/README.md` (data: the dataset team's processed
  simulation and TRACTOR files; TRACTOR itself from its [official repository](https://github.com/genesys-neu/TRACTOR)
  under its own license).
- **Testbed:** follow `testbed/README.md` (versions, setup on Ubuntu 22.04, reproduction commands, 14 known issues).
- **Data:** see `docs/DATASET.md`.

## Software

srsRAN Project gNB `d2f4b70dda`, srsRAN 4G srsUE `eea87b1d8`, Open5GS v2.7.0, O-RAN SC near-RT RIC (`oran-sc-ric`
`621ade2`, i-release), ZMQ virtual radio, Python 3.10 with scikit-learn 1.5.2 / onnxruntime 1.23.2 (testbed) and
PyTorch (ML side). Full table in `testbed/README.md`.

## Limitations

One emulated cell (ZMQ, no real radio) on an 8-vCPU VM; multi-UE runs are slowed down 3x and have no uplink data
(srsUE crash under UL load, known issue 1); single-run results can vary between sessions (known issue 14).

## License

Code: [MIT](LICENSE). Testbed dataset in `data/`: [CC BY 4.0](data/LICENSE). TRACTOR and srsRAN keep their own licenses.

## References

- [srsRAN Project](https://github.com/srsran/srsRAN_Project), [srsRAN 4G](https://github.com/srsran/srsRAN_4G)
- [oran-sc-ric](https://github.com/srsran/oran-sc-ric) (near-RT RIC used with srsRAN)
- [TRACTOR dataset](https://github.com/genesys-neu/TRACTOR)
- [Open5GS](https://open5gs.org)
