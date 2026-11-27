# E2 results: RAN-side victim protection on the 3-UE srsRAN testbed (E2SM-RC Slice-level PRB quota)

> **Superseded for predictive and hybrid (27 Nov 2026).** These rows used the faulty log reader in e2_controller.py (about 4 % NaN victim inputs) and are kept for the record. Use [FIXREADER_RESULTS.md](FIXREADER_RESULTS.md): predictive 2.43 % and hybrid 0.45 % victim starvation with the fixed reader; baselines re-run in the same session were stable.

Setup: 3 UEs on one gNB (ZMQ broker, slow-down x3, capacity 9.33 Mbit/s wall), near-RT RIC (oran-sc-ric), E2SM-RC Style 2 Action 6. Victim UE1: intermittent (ON 20-40 s at 60-90 % of capacity, OFF 10-30 s at 5 %); aggressors UE2/UE3: ramped (LOW 10-30 % / HIGH 80-200 %). Same schedules per seed for every controller; Latin-square order. Action for every controller: cap both aggressors to max 20 % PRBs per grant; release after 12 reports (3 s radio) without a trigger. Predictor: e2_victim_model (6 standard KPMs + gNB DL buffer occupancy, not a 3GPP KPM), alarm at the 5 % false-alarm threshold on victim windows. Metrics in report-sized windows (0.75 s wall), first 15 s skipped; 95 % CI = 30-s block bootstrap.

## Findings (worded from the CIs)

- Protection: predictive 4.28 [2.36, 6.56] is lower than none 38.98 [32.86, 44.82]; static 0.00 [0.00, 0.00] is lower than none 38.98 [32.86, 44.82].
- Prediction vs a permanent reservation: predictive 4.28 [2.36, 6.56] is higher than static 0.00 [0.00, 0.00]; predictive lower in 0 of 5 seeds; aggressor goodput predictive 5.23 [5.07, 5.41] vs static 4.16 [4.16, 4.16] Mbit/s; capped 68 % vs 100 % of the time.
- Prediction vs reaction (same E2 action): predictive 4.28 [2.36, 6.56] is not clearly different from (CIs overlap) reactive 3.30 [2.66, 4.00]; predictive lower in 2 of 5 seeds.
- Hybrid (alarm OR observed starvation): hybrid 0.88 [0.56, 1.21] is lower than predictive 4.28 [2.36, 6.56]; hybrid 0.88 [0.56, 1.21] is lower than reactive 3.30 [2.66, 4.00].
- Cell efficiency: total goodput none 9.22 [9.10, 9.31], static 8.16 [7.94, 8.36], reactive 9.31 [9.19, 9.40], predictive 9.11 [8.98, 9.24], hybrid 9.11 [8.97, 9.24] Mbit/s (wall clock).
- E2 actuation: 1228 commands, 1300 acks, 0 failures; none 0.0/min, static 0.4/min, reactive 11.5/min, predictive 6.0/min, hybrid 6.6/min. Trial latency (command -> first gNB report with the new allocation): effect latency over 8 commands: median 0.75 s wall = 0.25 s radio (min 0.40, max 1.05 s wall); report period 0.75 s wall = 0.25 s radio (resolution)

## Reading notes (added by hand; the bullets above are generated from the numbers)

1. **The RAN-side action works:** capping the aggressors through the near-RT RIC cut victim starvation from 39 % of the
   time (none) to 0-4 % with every trigger. This is control inside the gNB scheduler via E2SM-RC, not a sender back-off.
2. **Hybrid is the practical winner:** 0.88 % [0.56, 1.21] victim starvation, close to the permanent reservation (static,
   0 %), but with the aggressors capped only 73 % of the time: +24 % aggressor goodput (5.14 vs 4.16 Mbit/s) and +12 %
   cell goodput (9.11 vs 8.16 Mbit/s) compared with static. It is clearly better than reactive and than predictive alone.
3. **Prediction alone does not beat reaction here:** predictive 4.28 % vs reactive 3.30 % (CIs overlap; predictive lower
   in 2 of 5 seeds). The victim predictor is weak (LORO victim PR-AUC 0.256), and sudden victim ON switches cannot be
   predicted. Predictive does send about half the E2 commands of reactive (6.0 vs 11.5 per minute).
4. **Starvation is avoided, queueing delay is not:** the victim's p95 packet delay stays at about 8.9 s even with the
   static reservation (15.4 s with none). The victim's own ON demand (60-90 % of the cell) exceeds what it gets during ON
   phases, so its gNB queue keeps growing; the ratio-based starvation label hides this. A delay-based metric or a larger
   victim share would be needed to claim latency protection.
5. **Cost:** every controller except static keeps cell goodput within 1-2 % of no control (9.1-9.3 Mbit/s).

## Pooled per controller

| controller | runs (seeds) | min | victim starved % (all) | victim starved % (ON) | victim p95 delay ms | victim Mbit/s | aggressor Mbit/s | cell Mbit/s | capped % | E2 cmds (/min) |
|---|---|---|---|---|---|---|---|---|---|---|
| none | 5 (1 2 3 4 5) | 50 | 38.98 [32.86, 44.82] | 66.78 [57.99, 75.06] | 15396 [15393, 15397] | 2.89 [2.80, 2.97] | 6.33 [6.23, 6.42] | 9.22 [9.10, 9.31] | 0 [0, 0] | 0 (0.0) |
| static | 5 (1 2 3 4 5) | 50 | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | 8882 [8875, 8884] | 4.00 [3.79, 4.20] | 4.16 [4.16, 4.16] | 8.16 [7.94, 8.36] | 100 [100, 100] | 20 (0.4) |
| reactive | 5 (1 2 3 4 5) | 50 | 3.30 [2.66, 4.00] | 5.66 [4.60, 6.73] | 15183 [13423, 15365] | 3.72 [3.54, 3.89] | 5.59 [5.43, 5.75] | 9.31 [9.19, 9.40] | 43 [37, 49] | 576 (11.5) |
| predictive | 5 (1 2 3 4 5) | 50 | 4.28 [2.36, 6.56] | 7.32 [4.06, 11.34] | 9827 [8883, 14774] | 3.88 [3.67, 4.08] | 5.23 [5.07, 5.41] | 9.11 [8.98, 9.24] | 68 [63, 73] | 300 (6.0) |
| hybrid | 5 (1 2 3 4 5) | 50 | 0.88 [0.56, 1.21] | 1.50 [0.96, 2.08] | 8885 [8881, 8907] | 3.97 [3.77, 4.17] | 5.14 [4.98, 5.30] | 9.11 [8.97, 9.24] | 73 [68, 77] | 332 (6.6) |

## Victim starvation % per seed

| seed | none | static | reactive | predictive | hybrid |
|---|---|---|---|---|---|
| 1 | 44.9 | 0.0 | 3.4 | 7.8 | 1.0 |
| 2 | 46.4 | 0.0 | 3.1 | 6.5 | 0.5 |
| 3 | 19.0 | 0.0 | 2.3 | 0.3 | 0.0 |
| 4 | 43.6 | 0.0 | 2.9 | 6.0 | 1.6 |
| 5 | 40.6 | 0.0 | 4.7 | 0.7 | 1.2 |

## Caveats

- One emulated cell (ZMQ, slow-down x3, 8-vCPU VM); 5 seeds x 10 min per controller. Rates in Mbit/s wall clock.
- The cap limits PRBs per grant of each aggressor (srsRAN maps the RRM policy ratio to per-UE PDSCH/PUSCH grant-size limits); it is a RAN-side action through the near-RT RIC, unlike the source-side back-off of the earlier closed-loop experiments.
- The predictor's victim warning quality is modest (LORO victim PR-AUC 0.256 [0.139, 0.458], 57 % of victim events at 5 % false alarms).
- Invalid / re-run attempts: 2 (e2_s3_hybrid: invalid_controller_csv_race, e2_s4_reactive: invalid_controller_csv_race).
