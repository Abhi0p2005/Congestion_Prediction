# E7 results: per-UE starvation-onset prediction on the multi-UE srsRAN testbed (first pass)

Setup: 3 UEs on one gNB (ZMQ broker, slow-down x3), 10 valid runs x 10 min wall, capacity 9.33 Mbps wall; 1 victim (steady 60-90 % of capacity) + aggressors (ramped 10-30 % / 80-200 %), victim rotated. Label: delivered/offered < 0.5 with 2-bin hysteresis; onset 4 bins (1 s radio) ahead; 10-bin windows; leave-one-run-out, GBT 3 seeds averaged, 95 % CI by resampling runs (200x). 24105 windows.

| model | subset | onset windows | base rate | PR-AUC [95 % CI] | events caught @5 % FA | mean warning (s) |
|---|---|---|---|---|---|---|
| random (base rate) | all | 1109 | 0.0460 | 0.048 [0.040, 0.059] | 93/293 (32 %) | 0.98 |
| random (base rate) | victim | 278 | 0.0345 | 0.038 [0.018, 0.067] | 22/84 (26 %) | 0.91 |
| random (base rate) | aggressor | 831 | 0.0518 | 0.054 [0.050, 0.061] | 69/209 (33 %) | 1.00 |
| load average (mean cell_util) | all | 1109 | 0.0460 | 0.074 [0.065, 0.085] | 62/293 (21 %) | 1.30 |
| load average (mean cell_util) | victim | 278 | 0.0345 | 0.091 [0.068, 0.141] | 22/84 (26 %) | 1.14 |
| load average (mean cell_util) | aggressor | 831 | 0.0518 | 0.072 [0.065, 0.081] | 40/209 (19 %) | 1.39 |
| GBT a_6kpm | all | 1109 | 0.0460 | 0.152 [0.125, 0.198] | 110/293 (38 %) | 1.24 |
| GBT a_6kpm | victim | 278 | 0.0345 | 0.132 [0.080, 0.241] | 40/84 (48 %) | 1.09 |
| GBT a_6kpm | aggressor | 831 | 0.0518 | 0.158 [0.125, 0.204] | 71/209 (34 %) | 1.30 |
| GBT b_6kpm_delay | all | 1109 | 0.0460 | 0.326 [0.283, 0.383] | 176/293 (60 %) | 1.14 |
| GBT b_6kpm_delay | victim | 278 | 0.0345 | 0.216 [0.122, 0.403] | 45/84 (54 %) | 1.23 |
| GBT b_6kpm_delay | aggressor | 831 | 0.0518 | 0.361 [0.326, 0.410] | 120/209 (57 %) | 1.17 |
| GBT c_6kpm_buffer | all | 1109 | 0.0460 | 0.624 [0.527, 0.717] | 253/293 (86 %) | 1.18 |
| GBT c_6kpm_buffer | victim | 278 | 0.0345 | 0.256 [0.139, 0.458] | 48/84 (57 %) | 1.18 |
| GBT c_6kpm_buffer | aggressor | 831 | 0.0518 | 0.724 [0.684, 0.775] | 207/209 (99 %) | 1.17 |
| E6_testbed_live (starvation, 7 inputs) [unchanged] | all | 1109 | 0.0460 | 0.073 [0.068, 0.080] | 31/293 (11 %) | 0.86 |
| E6_testbed_live (starvation, 7 inputs) [unchanged] | victim | 278 | 0.0345 | 0.056 [0.041, 0.085] | 23/84 (27 %) | 0.87 |
| E6_testbed_live (starvation, 7 inputs) [unchanged] | aggressor | 831 | 0.0518 | 0.083 [0.076, 0.091] | 6/209 (3 %) | 0.83 |
| E6_testbed_live_stall_kpm (stall target, 6 KPMs) [unchanged] | all | 1109 | 0.0460 | 0.083 [0.071, 0.102] | 95/293 (32 %) | 1.32 |
| E6_testbed_live_stall_kpm (stall target, 6 KPMs) [unchanged] | victim | 278 | 0.0345 | 0.055 [0.037, 0.077] | 27/84 (32 %) | 1.34 |
| E6_testbed_live_stall_kpm (stall target, 6 KPMs) [unchanged] | aggressor | 831 | 0.0518 | 0.106 [0.086, 0.138] | 68/209 (33 %) | 1.30 |

Notes: 'events caught @5 % FA' uses, per model and subset, the threshold at which alarms cover 5 % of non-onset windows (chosen on the pooled test predictions: an operating point, not a tuned model). Warning time is in radio time.

## Findings (first pass, no tuning on test data)

- Data: victims were starved in 80% of their bins with 84 onset events; aggressors 46% with 210 events. 1 of 10 victim series had no onset: with proportional-fair scheduling a victim below ~67 % of capacity keeps >= 1/3 of the cell and cannot fall below ratio 0.5.
- 6 standard KPMs, victims: GBT 0.132 [0.080, 0.241] and load average 0.091 [0.068, 0.141] are not clearly different (CIs overlap); random = base rate 0.034.
- 6 standard KPMs, aggressors: GBT 0.158 [0.125, 0.204] is higher than load average 0.072 [0.065, 0.081] (CIs do not overlap).
- Extra inputs (all UEs): +delay 0.326 [0.283, 0.383] is higher than 6 KPMs 0.152 [0.125, 0.198] (CIs do not overlap); +buffer 0.624 [0.527, 0.717] is higher than 6 KPMs 0.152 [0.125, 0.198] (CIs do not overlap).
- Pre-trained models scored unchanged (all UEs): E6_testbed_live (starvation, 7 inputs) 0.073 [0.068, 0.080]; E6_testbed_live_stall_kpm (stall target, 6 KPMs) 0.083 [0.071, 0.102] (base rate 0.046). The TRACTOR deployed model (xapp_final/model.onnx) was not on the VM and is not included.

Caveats: one emulated cell (ZMQ, slow-down x3, 8-vCPU VM), 10 runs; UL BLER through the multi-UE broker is 33-50 % (single UE ~1 %), which changes ul_error_pct / ul_sinr relative to E6 and TRACTOR; dl/ul_mbps are per radio second.
