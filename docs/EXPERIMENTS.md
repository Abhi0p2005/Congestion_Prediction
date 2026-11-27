# Experiments and runs

All testbed runs were made on one Ubuntu 22.04 VM (VMware, 8 vCPU, 8 GB RAM) with srsRAN Project gNB `d2f4b70dda`,
srsUE `eea87b1d8`, Open5GS v2.7.0 and the O-RAN SC near-RT RIC (`oran-sc-ric` `621ade2`). Before every session the
VM clock read time was checked (< 0.3 us) and leftover predictors, senders and alarm files were removed.
Every decision, with time and reason, is in [DECISION_LOG.md](DECISION_LOG.md).

## ML side (simulation and TRACTOR), `ml/`

E1-E5: baselines (constant, load moving average, logistic regression, GBT), LSTM and TCN, 3 seeds each, with
`handoff` and `per_source` scaling, calibration and ONNX export. Inputs: 6 KPMs, 10-bin windows, onset 1 s ahead,
whole series held out for validation, PR-AUC as main score. Details: `ml/README.md`, results in `ml/results/`.

## Testbed models

| Package | Inputs | Target | Trained on | Evaluation (leave-one-run-out) |
|---|---|---|---|---|
| `testbed_live_stall_kpm` | 6 KPMs x 10 reports | stall (delay > 200 ms) 4 reports ahead | 21 E6 collection runs | PR-AUC 0.40 (base rate 0.014); 94 % of stalls caught at 5 % false-alarm time, mean warning 1.35 s |
| `e7_live_starvation_buf` | 6 KPMs + DL buffer | per-UE starvation onset 4 reports ahead | 24,105 E7 windows (1,109 onsets) | PR-AUC 0.62 [0.53, 0.72] (base rate 0.046); 86 % caught at 5 % false alarms |
| `e2_victim_model` | 6 KPMs + DL buffer | victim starvation onset | all E7 windows | victim PR-AUC 0.26 [0.14, 0.46] (base rate 0.034) |

All three are gradient-boosted tree ensembles in ONNX (`TreeEnsembleClassifier`); the E7 models are
HistGradientBoosting (learning rate 0.05, 31 leaves, min leaf 20, 300 iterations), 3 seeds averaged.
Alarm thresholds are set at a 5 % false-alarm time on the leave-one-run-out predictions.

## Controllers

- **Single UE (sender-side rate control):** none; static16 (fixed 16 Mbit/s); reactive (backs off after an observed
  stall); bufrule (DL buffer grew by >= 250 kB over 10 reports); predictive (model alarm); hybrid (alarm OR observed
  stall). Same back-off for all: halve the rate factor at most once per second (floor 0.1), +0.025 per 250 ms.
- **E2-RC (RAN-side):** none; static (aggressors always capped); reactive; predictive; hybrid. Action: E2SM-RC Style 2
  Action 6 "Slice-level PRB quota", aggressors capped to 20 % PRBs per grant, released after 12 reports without a
  trigger. Measured cap latency: median 0.25 s radio time.

## Run inventory

| Experiment | Session | Controllers x seeds | Runs |
|---|---|---|---|
| E6 collection | 15 Nov, v1 steps / v2 ramps / v3 ramps, 7 min | 3 x 7 | 21 |
| E6 steady closed loop (24 Mbit/s, 6 min) | 15 Nov (old reader) | none, predictive, reactive, bufrule x s1-2 | 8 |
| | 24 Nov cap-24 (old reader) | same x s3-4 | 8 |
| | 25 Nov conference (old reader) | hybrid x s1-4 | 4 |
| | 26 Nov fixed reader | predictive, hybrid x s1-4; bufrule x s1-4 | 12 |
| | 26 Nov same-session control | none, reactive x s1-2 | 4 |
| E6 changing capacity (cross traffic) | 24 Nov cap-24 (old reader) | static16, predictive, reactive, bufrule x s1-2 | 8 |
| | 25 Nov conference (old reader) | 5 controllers x s3-6; hybrid x s1-2 | 22 |
| | 26 Nov fixed reader | predictive, hybrid x s1-6; bufrule x s1-6 | 18 |
| | 26-27 Nov same-session control | static16, reactive x s1-6 | 12 |
| Static caps | 15 Nov | 14 / 16 / 18 Mbit/s x s1-2 | 6 |
| TCP context | 25 Nov | CUBIC, BBR x s1-2 | 4 |
| E7 multi-UE dataset | 24 Nov, 3 UEs, SD3, 10 min | victim rotated, s1-10 | 10 |
| E2-RC | 25-26 Nov (old reader) | 5 controllers x s1-5 (+1 replicate, 2 invalid re-run) | 28 |
| | 26 Nov fixed reader | predictive, hybrid x s1-5 | 10 |
| | 26-27 Nov same-session control | none, static, reactive x s1-2 | 6 |

**Total: 181 runs** in the dataset (21 training, 106 single-UE closed-loop/static/TCP, 10 E7, 44 E2-RC). The 151 runs
quoted in the reports are the valid runs used in the result tables (100 single-UE closed loop incl. TCP, 10 E7, 41
E2-RC); static-cap runs, the E2-RC replicate and the 2 invalid runs are extra. Not counted: feasibility trials,
multi-UE stability attempts, demo runs, and runs flagged INVALID after a VM freeze (re-run).

## Evaluation

- Labels: stall = bin mean delay > 200 ms; starvation = delivered/offered < 0.5 with 2-bin hysteresis; onset 4 bins ahead.
- Model evaluation: leave-one-run-out, 3 seeds averaged.
- Controller metrics pooled over seeds; 95 % CI from a 30-s block bootstrap (2000 resamples). Controller pairs are
  compared by a bootstrap CI of the difference (unpaired and paired by seed), not by CI overlap.
- Same-session control: baselines re-run next to the final predictor runs; stable if old and new CIs on the same seeds
  overlap for the primary metric and goodput (rule fixed before the runs). Result: stable in all three tables.
