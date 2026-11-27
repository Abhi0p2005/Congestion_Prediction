# Congestion Prediction for O-RAN

**Predicting radio-access congestion one second before it happens, from standard O-RAN measurements, and using that
prediction to prevent it on a live 5G network.**

B.Tech project, COEP Technological University, Pune (2026). This repository holds the whole project: the machine
learning on simulated and real O-RAN data, the live srsRAN 5G testbed with a near-RT RIC, every experiment script,
the measured dataset (181 runs) and the final results.

<p align="center">
  <img src="results/figures/dashboard_predictive.png" width="900" alt="Live dashboard with the predictive controller: alarm probability, sent and received rate, packet delay and model inputs">
  <br><em>Live dashboard on the testbed, predictive controller on. Left to right: the model's probability of a stall in the
  next second (spikes cross the alarm threshold), the sender backing off when it does (sawtooth), the packet delay
  staying below the 200 ms stall line, and the KPMs the model reads.</em>
</p>

---

## Contents

1. [The problem](#1-the-problem)
2. [The idea](#2-the-idea)
3. [How the system works](#3-how-the-system-works)
4. [Experiments](#4-experiments)
5. [Results](#5-results)
6. [What we learned](#6-what-we-learned)
7. [Repository layout](#7-repository-layout)
8. [Getting started](#8-getting-started)
9. [Software and hardware](#9-software-and-hardware)
10. [Limitations](#10-limitations)
11. [Team, license, references](#11-team-license-references)

---

## 1. The problem

In a 5G cell, many users share a fixed number of radio resources (PRBs). When demand exceeds what the cell can carry,
packets queue up in the base station: delay grows from a few milliseconds to seconds, video freezes and calls break up.
For a single user this shows up as a **stall** (packet delay above 200 ms); when several users compete, some users get
less than half of what they asked for, which we call **starvation**.

Today's networks mostly react *after* the problem is visible: a scheduler or an operator rule notices a long queue or a
complaint and then acts. By then the queue already holds seconds of data, and draining it takes more time again.

O-RAN opens the base station up: a **near-real-time RAN Intelligent Controller (near-RT RIC)** can read live
measurements from the radio (E2SM-KPM) and send control actions back (E2SM-RC) through applications called **xApps**,
on a timescale of 10 ms to 1 s. That makes it possible to act *before* congestion builds up, if it can be predicted.

## 2. The idea

Train a model that reads a short window of standard radio measurements and predicts whether congestion will **start in
the next second**, then let a controller act on that warning.

| | |
|---|---|
| **Inputs** | 6 standard KPMs, reported every 250 ms: cell load (PRB utilisation), DL CQI, UL SINR, DL rate, UL rate, UL error rate. The multi-UE models add a 7th input: the UE's DL buffer occupancy in the gNB |
| **Window** | the last 10 reports (2.5 s) |
| **Target** | the **onset** of a stall (single UE) or of starvation (per UE, multi-UE): not congested now, congested 4 reports (1 s) later |
| **Models** | baselines (constant, load moving average, logistic regression), gradient-boosted trees (GBT), LSTM, TCN; exported to ONNX for the live predictor |
| **Actions** | single UE: the sender lowers its rate; multi-UE: an xApp caps the PRBs of the other users through E2SM-RC |

Predicting the *onset* (instead of "is the cell congested now?") matters: congestion persists, so a model can look
accurate by repeating the current state. Only the onset gives time to act.

Two questions run through the project:

1. **Does a model trained on simulation work on real networks?** (sim-to-real transfer, `ml/`, experiments E1-E5)
2. **Can a live prediction prevent congestion better than reacting to it?** (testbed, experiments E6, E7, E2-RC)

## 3. How the system works

### The testbed

Everything runs on one Ubuntu VM: an srsRAN 5G base station (gNB), up to three srsUE phones, an Open5GS 5G core and
the O-RAN SC near-RT RIC. The radio link is emulated over ZeroMQ (no RF hardware); with several UEs a broker connects
the gNB to all UEs and slows the emulation down 3x so that the CPU keeps up.

```mermaid
flowchart LR
  subgraph Core["5G core (Docker)"]
    AMF[Open5GS AMF / UPF]
  end
  subgraph RAN["Radio access network"]
    GNB[srsRAN gNB<br/>band 3, 10 MHz, 52 PRB]
    BRK[ZMQ broker<br/>slow-down x3]
    UE1[srsUE 1]
    UE2[srsUE 2]
    UE3[srsUE 3]
  end
  subgraph RIC["near-RT RIC (oran-sc-ric)"]
    E2T[e2term / e2mgr / submgr]
    XAPP[e2_actuator xApp]
  end
  AMF <-- N2 / N3 --> GNB
  GNB <-- ZMQ IQ samples --> BRK
  BRK <--> UE1 & UE2 & UE3
  GNB <-- E2 (SCTP) --> E2T
  E2T <--> XAPP
```

### The prediction and control loop

The predictor follows the gNB's metric reports (the same quantities E2SM-KPM carries), keeps the last 10 reports per
UE, runs the ONNX model on every new report and publishes an alarm. A controller turns alarms into actions.

```mermaid
flowchart LR
  M[gNB metric report<br/>every 250 ms] --> W[window of last<br/>10 reports]
  W --> P["ONNX model<br/>p = P(onset in 1 s)"]
  P -->|p above threshold| A[alarm]
  A --> C1[single UE: sender halves its rate]
  A --> C2[multi-UE: xApp caps the other UEs<br/>to 20 % PRBs via E2SM-RC]
  C1 & C2 -. less load .-> M
```

**Controllers compared** (all with the same back-off: halve the rate at most once per second, floor 10 %, recover
by 2.5 % every 250 ms; the E2 cap is released after 12 reports without a trigger):

| Controller | Acts when | Idea |
|---|---|---|
| none | never | what happens without control |
| static / static16 | always (fixed limit 16 Mbit/s, or aggressors always capped) | reserve capacity in advance; safe but wastes it |
| reactive | a stall or starvation is observed | today's typical approach |
| bufrule | the DL buffer grew by >= 250 kB over 10 reports | a simple hand-made early-warning rule |
| **predictive** | the model raises an alarm | act before the problem |
| **hybrid** | the model alarms **or** a problem is observed | prediction plus a safety net |

The alarm threshold is fixed beforehand at a 5 % false-alarm time on held-out runs; nothing is tuned on the test runs.

## 4. Experiments

| ID | Data / setup | Question | Where |
|---|---|---|---|
| **E1** | train simulator, test simulator (held out) | does the model work at all? | `ml/` |
| **E2** | train simulator, test [TRACTOR](https://github.com/genesys-neu/TRACTOR) real O-RAN data | does it transfer to real data? | `ml/` |
| **E3** | train simulator + 5 / 10 / 20 % real, test TRACTOR | how much real data helps? | `ml/` |
| **E4** | train and test TRACTOR | upper bound with real data | `ml/` |
| **E5** | train 4-6 users, test 9-10 users | does it extrapolate to higher load? | `ml/` |
| **E6** | testbed, 1 UE, real time: 21 training runs, then live closed loop on a steady cell and under changing capacity (cross traffic) | can a live predictor prevent stalls? | `testbed/e6_tools*` |
| **E7** | testbed, 3 UEs sharing a cell: 1 victim + 2 aggressors, 10 runs of 10 min, victim rotated | can per-UE starvation be predicted in a shared cell? | `testbed/multi_ue/e7` |
| **E2-RC** | testbed, 3 UEs + near-RT RIC: an xApp caps the aggressors through E2SM-RC to protect an intermittent victim | can RAN-side control on a prediction protect a user? | `testbed/e2_kit` |

"E2" in `ml/` is the sim-to-TRACTOR experiment; the RAN-control experiment over the E2 interface is called **E2-RC**
(report file `results/E2_RESULTS.md`).

**Scale and rigour.** 181 testbed runs in total (21 training, 106 single-UE closed loop / static / TCP, 10 E7, 44 E2-RC;
full inventory in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)). Every controller sees exactly the same traffic for a given
seed, run order is interleaved, 95 % confidence intervals come from a 30-s block bootstrap, controllers are compared by
a bootstrap CI of their difference, and the baselines were re-run in the same session as the final runs to rule out
drift. Every decision taken during the experiments is logged with its reason in
[docs/DECISION_LOG.md](docs/DECISION_LOG.md).

## 5. Results

### Sim-to-real transfer (ML side, `ml/results/table_main.csv`)

Test PR-AUC, mean over 3 seeds (higher is better; a random guess scores the base rate):

| Model | E1 sim → sim | E2 sim → real | E3 +20 % real | E4 real → real | E5 more users |
|---|---|---|---|---|---|
| base rate (constant) | 0.055 | 0.004 | 0.004 | 0.004 | 0.011 |
| load moving average | 0.066 | **0.047** | 0.047 | 0.047 | 0.036 |
| logistic regression | 0.163 | 0.022 | 0.036 | 0.064 | 0.061 |
| GBT | **0.388** | 0.018 | **0.058** | **0.098** | **0.064** |
| LSTM | 0.324 | 0.017 | 0.041 | 0.055 | 0.059 |
| TCN | 0.311 | 0.022 | 0.042 | 0.068 | 0.061 |

Models learn the simulator well (E1) but **do not transfer zero-shot to real data** (E2): there a simple load average
beats every learned model. Adding some real data helps (E3) and training on real data is best (E4). Neural models do
not beat GBT. Details in [`ml/README.md`](ml/README.md).

### E6: live closed loop, single UE (`results/FIXREADER_RESULTS.md`)

The live stall predictor (GBT, 6 KPMs, trained on 21 testbed runs) catches 94 % of stall onsets at 5 % false-alarm
time with a mean warning of 1.35 s (leave-one-run-out PR-AUC 0.40, base rate 0.014). In closed loop:

| Controller | Stall time, steady cell | Stall time, changing capacity (seeds 1-6) | Goodput, changing capacity |
|---|---|---|---|
| none | 49.1 % ¹ | - | - |
| reactive | 10.9 % ¹ | 13.0 % | 16.6 Mbit/s |
| fixed limit static16 | - | 2.37 % | 15.0 Mbit/s |
| buffer rule | 3.14 % | 4.57 % | 16.4 Mbit/s |
| **predictive** | **0.02 %** | **0.46 %** | 13.7 Mbit/s |
| **hybrid** | **0.00 %** | **0.31 %** | 13.8 Mbit/s |

¹ seeds 1-2 (same-session control); other steady rows seeds 1-4. All rows from the same session.

- Acting on the prediction nearly eliminates stalls: **12.5 points less stall time than reacting** under changing
  capacity (6 of 6 seeds) and 4.1 points less than the buffer rule.
- Against the best fixed limit the gain is real but small: **1.9 points less stall time (95 % CI 0.1-4.3)**, lower in 4 of
  6 seeds, at **1.3 Mbit/s (about 9 %) less goodput**. Prediction buys reliability with some throughput.
- For context: under the same bursts a TCP flow with BBR keeps the ping RTT low on its own, while with CUBIC 98.5 % of
  pings take longer than 200 ms. Prediction matters most for traffic that cannot back off by itself (real-time, fixed-rate) and for control
  inside the RAN.

### E7: predicting starvation in a shared cell (`results/E7_RESULTS.md`)

<p align="center">
  <img src="results/figures/dashboard_multi.png" width="900" alt="Multi-UE dashboard without control: all three UEs stall">
  <br><em>Three UEs sharing one cell with no controller: the victim (UE1) and both aggressors all have packets waiting
  8-15 s. Each row shows one UE's model probability, rates, delay and inputs.</em>
</p>

Per-UE starvation-onset prediction with 3 UEs, leave-one-run-out PR-AUC:

| Model | All UEs | Victim UE |
|---|---|---|
| random (base rate) | 0.048 | 0.038 |
| load average | 0.074 | 0.091 |
| GBT, 6 standard KPMs | 0.152 | 0.132 |
| GBT, 6 KPMs + packet delay | 0.326 | 0.216 |
| **GBT, 6 KPMs + DL buffer** | **0.624 [0.53, 0.72]** | **0.256 [0.14, 0.46]** |

The 6 standard KPMs describe the *cell*, not which *user* will suffer: adding the gNB's per-UE DL buffer quadruples
the score, and the model then catches 86 % of onsets at 5 % false-alarm time. The victim (a user starved by others)
remains much harder to predict than the aggressors.

### E2-RC: protecting a user from inside the RAN (`results/FIXREADER_RESULTS.md`)

An xApp caps the two aggressors to 20 % of the PRBs per grant (E2SM-RC Style 2 Action 6, "slice-level PRB quota").
The cap takes effect within a median 0.25 s of radio time.

| Controller | Victim starved | Aggressors capped | E2 commands/min |
|---|---|---|---|
| none | 39.0 % | 0 % | 0 |
| static (always capped) | 0.0 % | 100 % | 0.4 |
| reactive | 3.3 % | 43 % | 11.5 |
| predictive | 2.43 % | 71 % | 6.6 |
| **hybrid** | **0.45 %** | 74 % | 6.8 |

- **Hybrid protects the victim best among the adaptive controllers**: 3.1 points less starvation than reactive (95 % CI
  2.2-4.0) and 2.0 less than predictive alone, while the aggressors keep 26 % of the time uncapped.
- Prediction alone is **not** significantly better than reacting here (difference 1.1 points, CI includes 0).
- No controller fixes the victim's queueing delay (p95 about 8.9 s): capping the others restores the victim's share but
  does not drain a queue that is already full.

## 6. What we learned

1. **Prediction works on a live network, and acting early beats reacting late.** On the testbed, predictive and hybrid
   control remove almost all stalls that a reactive controller lets through.
2. **Simulation alone is not enough.** Models trained on the simulator did not transfer to real O-RAN data; a load
   average was a stronger baseline there. Real data, even a little, is needed.
3. **Cell-level KPMs cannot tell which user will suffer.** Per-user information (the DL buffer) was the single most
   useful addition for multi-user prediction.
4. **Combine prediction with observation.** The hybrid controller was the most robust in every setting.
5. **Measure carefully.** A bug in the live log reader (about 5 % corrupted inputs) and one non-reproducible baseline run
   changed our numbers; re-running in the same session and comparing differences directly kept the conclusions honest
   (see `results/FIXREADER_RESULTS.md`).

## 7. Repository layout

```
README.md        this file
ml/              machine learning on simulation and TRACTOR (E1-E5): baselines, LSTM, TCN, calibration,
                 ONNX export, Colab notebook                                   -> ml/README.md
testbed/         live testbed: configs, start scripts, broker, live predictors (xApp-lite), traffic generator,
                 experiment and analysis kits for E6 / E7 / E2-RC, ONNX models, the RIC xApp, demo dashboard
                                                                               -> testbed/README.md
data/            the testbed dataset: 181 runs, 150 MB, CC BY 4.0, with a datasheet -> data/README.md
results/         final reports and tables
  FIXREADER_RESULTS.md   latest and final results (use these)
  E7_RESULTS.md          multi-UE prediction in detail
  CONF_RESULTS.md        single-UE closed loop + TCP context (earlier session; predictor rows superseded)
  E2_RESULTS.md          E2-RC (earlier session; predictor rows superseded)
  tables/, figures/      CSV / JSON tables behind the reports, dashboard screenshots
docs/
  EXPERIMENTS.md         every experiment, models, controllers, full run inventory
  DATASET.md             all data sources and where they are
  DECISION_LOG.md        every decision taken during the experiments, with time and reason
```

## 8. Getting started

**Look at the results:** start with [`results/FIXREADER_RESULTS.md`](results/FIXREADER_RESULTS.md) and
[`results/E7_RESULTS.md`](results/E7_RESULTS.md).

**Use the data:** [`data/README.md`](data/README.md) explains every folder and column. Small CSVs are plain text;
logs and large tables are gzipped (`pandas.read_csv` reads `.csv.gz` directly).

**Train models (ML side):**
```bash
pip install -r ml/requirements.txt
python ml/02_baselines.py --data <folder> --exp E2          # see ml/README.md for all steps
```
The simulation and processed TRACTOR tables come from the dataset team; TRACTOR itself is available from its
[authors](https://github.com/genesys-neu/TRACTOR) under its own license and is not re-hosted here.

**Run the testbed:** [`testbed/README.md`](testbed/README.md) covers building srsRAN, the core, the RIC, VM settings,
every experiment command and 14 known issues with workarounds. A quick look without experiments:
```bash
sudo bash restart_testbed.sh                 # core -> gNB -> UE
cd demo && sudo ./demo.sh single             # dashboard at http://localhost:8080
```

## 9. Software and hardware

| Component | Version |
|---|---|
| gNB | srsRAN Project, commit `d2f4b70dda` (release_25_10), ZMQ radio, NR band 3, 10 MHz, 15 kHz SCS, 52 PRB |
| UE | srsRAN 4G srsUE, commit `eea87b1d8` (release_23_11) |
| 5G core | Open5GS v2.7.0 (Docker) |
| near-RT RIC | O-RAN SC `oran-sc-ric` `621ade2` (i-release): e2term 6.0.4, e2mgr 6.0.4, submgr 0.10.1, dbaas 0.6.4 |
| Testbed Python | 3.10, numpy 1.26.4, pandas 2.3.3, onnxruntime 1.23.2, scikit-learn 1.5.2, skl2onnx 1.17.0 |
| ML Python | PyTorch, scikit-learn, ONNX (see `ml/requirements.txt`); TCN batches on a Colab GPU |
| Machine | Ubuntu 22.04.5 VM (VMware), 8 vCPU, 8 GB RAM, on an Intel Core i7-13620H laptop |

## 10. Limitations

- **Emulated radio:** one cell over ZeroMQ, no fading or real RF; results on real radios may differ.
- **Small multi-UE setup:** 3 UEs, emulation slowed down 3x, no uplink data (srsUE crashes under uplink load through the
  broker; testbed known issue 1).
- **Run-to-run variation:** one baseline run did not reproduce between sessions (17.6 % vs 0.7 % stall); final
  comparisons therefore use runs from one session.
- **KPMs from the gNB log:** the live predictor reads the gNB's metric reports directly (the same quantities E2SM-KPM
  carries) rather than through a KPM subscription; control does go through the RIC (E2SM-RC).

## 11. Team, license, references

**Team.** Testbed, live predictors, experiments and dataset: [Abhi0p2005](https://github.com/Abhi0p2005).
Machine learning on simulation and TRACTOR: [Aneesh2110](https://github.com/Aneesh2110). COEP Technological University,
Pune.

**License.** Code: [MIT](LICENSE). Testbed dataset in `data/`: [CC BY 4.0](data/LICENSE). srsRAN, Open5GS, oran-sc-ric
and TRACTOR keep their own licenses.

**Cite.** Congestion Prediction for O-RAN, COEP Technological University, Pune, 2026,
https://github.com/Abhi0p2005/Congestion_Prediction.

**References.**
[srsRAN Project](https://github.com/srsran/srsRAN_Project) ·
[srsRAN 4G](https://github.com/srsran/srsRAN_4G) ·
[oran-sc-ric](https://github.com/srsran/oran-sc-ric) ·
[Open5GS](https://open5gs.org) ·
[TRACTOR dataset](https://github.com/genesys-neu/TRACTOR) ·
[O-RAN Alliance](https://www.o-ran.org)
