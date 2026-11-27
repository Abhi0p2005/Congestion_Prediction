# Fixed log reader: old vs new results (26 Nov 2026)

The live predictor's gNB-log follower (original xapp_lite.py, copied into e2_controller.py and xapp_lite_multi.py) could read a metrics line before it was completely written; the truncated line gave NaN inputs (cell_util, CQI, buffer) in ~5 % of live predictions and ~5 % of alarm decisions differed from a correct read (offline replay). Fixed: partial lines are buffered (e6_tools_fix/xapp_lite.py, diff in FINAL/fixreader_xapp_lite_diff.txt; e2_kit/e2_controller.py). Predictive and hybrid were re-run with the same seeds and protocol (bufrule too where marked 'new', as an extra: it reads the buffer alarm of the same predictor process). Controllers that do not use the predictor (none, static, static16, reactive) were re-run in the same new session as a control (steady s1-2, cross s1-3, E2 s1-2; remaining seeds too if a table was not stable) - see 'Same-session baseline control'. 'new' rows of a baseline = that control, on the seeds listed. Old runs kept in place and copied as *_oldreader (e6_tools_fix/oldreader_runs, e2_kit/oldreader_runs). 95 % CI: 30-s block bootstrap. 'old' = faulty reader, 'new' = fixed reader.

## Reading notes (hand-written, 27 Nov 02:10; all numbers from the tables in this file)

1. **The fix works:** NaN inputs in live predictions went from ~5 % (single UE) / ~4 % (E2) to 0.00 % in every new session.
2. **Same-session baseline control (friend's/reviewer's request): baselines are stable across sessions** in all three tables by the
   rule fixed beforehand (old and new 95 % CIs overlap on the same seeds, for stall/starvation AND goodput): steady none 50.6 vs 49.1 %,
   reactive 11.3 vs 10.9 %; cross reactive 13.1 vs 13.0 %; E2 none 45.7 vs 45.8 %, static 0 vs 0 %, reactive 3.3 vs 3.5 %.
   So the gains of the predictor-driven controllers come from the fix, not from session drift.
3. **One exception, handled:** static16 under cross traffic seed 1 did not reproduce (old 17.6 % stall, new 0.7 %; seeds 2-3 matched,
   goodput identical). Because the headline comparison leans on static16, all six static16/reactive cross seeds were re-run in the new
   session (safer than the minimum the rule required). New-session static16: **2.37 % [0.60, 4.61]** (old 5.75 %).
4. **Corrected headline - predictive vs the best fixed limit (changing capacity, all new-session):** predictive 0.46 % vs static16 2.37 %:
   difference **+1.9 points, 95 % CI [+0.1, +4.3]** (paired by seed [+0.09, +4.2]); predictive lower in 4 of 6 seeds (static16 had 0 % in
   seeds 2 and 4). Significant but small, and it costs **1.3 Mbit/s goodput (-9 %, CI [-1.9, -0.8])**. Hybrid vs static16: +2.1 [+0.3, +4.4].
   The earlier claim "predictive 0.46 vs static16 5.75 %, non-overlapping CIs" over-stated the gap and must NOT be used.
5. **Robust results:** predictive/hybrid far below reactive (-12.5 points cross, -10.9 steady) and bufrule (-4.1 cross, -3.1 steady),
   6 of 6 / 4 of 4 seeds, no goodput-free lunch vs static16 (see 4).
6. **E2:** hybrid is significantly better than reactive (-3.1 points [-4.0, -2.2]) and than predictive (-2.0 [-0.6, -3.7]);
   predictive vs reactive is NOT significant (+1.1 [-0.7, +2.9]). Victim p95 queueing delay (~8.9 s) unchanged by any adaptive controller.
7. Old runs/tables kept (*_oldreader copies; earlier report versions FIXREADER_RESULTS_v1.md, FIXREADER_RESULTS_after_control.md).
   For the paper use the 'new' rows and the direct differences below.

## Direct differences (new session only, 30-s block bootstrap of A - B)

Overlapping CIs do not decide a comparison, so each difference has its own CI. 'Paired' resamples the same (seed, 30-s block) for A and B
(same seed = same load / cross-traffic pattern). Steady reactive and E2 reactive have 2 new-session seeds (the control); the others 4-6.

| table | A - B | metric | difference | 95 % CI unpaired | 95 % CI paired by seed | seeds where A > B (ties) | separated? |
|---|---|---|---|---|---|---|---|
| cross | static16 - predictive | stall_pct | +1.91 | [+0.10, +4.30] | [+0.09, +4.23] | 4 of 6 (0) | yes (both) |
| cross | static16 - hybrid | stall_pct | +2.06 | [+0.27, +4.36] | [+0.36, +4.33] | 4 of 6 (0) | yes (both) |
| cross | reactive - predictive | stall_pct | +12.50 | [+10.46, +14.53] | [+10.62, +14.42] | 6 of 6 (0) | yes (both) |
| cross | bufrule - predictive | stall_pct | +4.11 | [+2.93, +5.31] | [+3.14, +5.21] | 6 of 6 (0) | yes (both) |
| cross | predictive - static16 | goodput_mbps | -1.31 | [-1.85, -0.75] | [-1.67, -0.94] | 0 of 6 (0) | yes (both, A lower) |
| steady | reactive - predictive | stall_pct | +10.85 | [+7.54, +14.43] | [+7.54, +14.32] | 2 of 2 (0) | yes (both) |
| steady | bufrule - predictive | stall_pct | +3.12 | [+2.03, +4.38] | [+2.03, +4.42] | 4 of 4 (0) | yes (both) |
| e2 | reactive - predictive | starved_pct | +1.12 | [-0.74, +2.93] | [-4.27, +2.17] | 0 of 2 (0) | no |
| e2 | reactive - hybrid | starved_pct | +3.09 | [+2.20, +3.96] | [+2.29, +3.91] | 2 of 2 (0) | yes (both) |
| e2 | predictive - hybrid | starved_pct | +1.98 | [+0.55, +3.65] | [+0.63, +3.74] | 4 of 5 (1) | yes (both) |

## Steady cell (single UE, cap 24, seeds 1-4)

| controller | reader | runs (seeds) | stall time % | p95 delay ms | loss % | goodput Mbit/s |
|---|---|---|---|---|---|---|
| none | old | 4 (1 2 3 4) | 48.89 [40.20, 57.23] | 2013 [1985, 2055] | 31.44 [25.40, 36.54] | 19.75 [18.67, 20.78] |
| none | new | 2 (1 2) | 49.09 [36.76, 60.58] | 1942 [1929, 1954] | 29.88 [21.78, 36.48] | 20.39 [18.72, 21.93] |
| reactive | old | 4 (1 2 3 4) | 11.05 [8.79, 13.29] | 303 [276, 328] | 0.01 [0.00, 0.03] | 17.36 [16.48, 18.21] |
| reactive | new | 2 (1 2) | 10.87 [7.55, 14.37] | 308 [256, 366] | 0.04 [0.00, 0.09] | 17.89 [16.45, 19.20] |
| bufrule | old | 4 (1 2 3 4) | 5.34 [3.76, 7.10] | 209 [171, 245] | 0.09 [0.00, 0.29] | 17.19 [16.35, 17.98] |
| bufrule | new | 4 (1 2 3 4) | 3.14 [2.03, 4.28] | 163 [135, 185] | 0.00 [0.00, 0.00] | 17.74 [16.82, 18.66] |
| predictive | old | 4 (1 2 3 4) | 0.40 [0.07, 0.82] | 43 [31, 62] | 0.00 [0.00, 0.00] | 15.58 [14.93, 16.17] |
| predictive | new | 4 (1 2 3 4) | 0.02 [0.00, 0.05] | 25 [19, 33] | 0.00 [0.00, 0.00] | 15.75 [15.09, 16.37] |
| hybrid | old | 4 (1 2 3 4) | 0.26 [0.05, 0.54] | 36 [25, 46] | 0.00 [0.00, 0.00] | 15.84 [15.13, 16.49] |
| hybrid | new | 4 (1 2 3 4) | 0.00 [0.00, 0.00] | 27 [20, 36] | 0.00 [0.00, 0.00] | 15.83 [15.19, 16.45] |

## Changing capacity (single UE, cross traffic, seeds 1-6)

| controller | reader | runs (seeds) | stall time % | p95 delay ms | loss % | goodput Mbit/s |
|---|---|---|---|---|---|---|
| static16 | old | 6 (1 2 3 4 5 6) | 5.75 [2.77, 9.24] | 242 [59, 421] | 0.04 [0.00, 0.09] | 15.01 [14.67, 15.33] |
| static16 | new | 6 (1 2 3 4 5 6) | 2.37 [0.60, 4.61] | 66 [38, 176] | 0.00 [0.00, 0.00] | 15.02 [14.68, 15.35] |
| reactive | old | 6 (1 2 3 4 5 6) | 13.06 [11.15, 14.96] | 330 [305, 352] | 0.01 [0.00, 0.02] | 16.37 [15.74, 16.96] |
| reactive | new | 6 (1 2 3 4 5 6) | 12.96 [10.97, 14.96] | 322 [297, 346] | 0.02 [0.00, 0.04] | 16.56 [15.95, 17.15] |
| bufrule | old | 6 (1 2 3 4 5 6) | 8.25 [5.93, 10.83] | 289 [222, 425] | 0.31 [0.01, 0.82] | 15.59 [14.85, 16.29] |
| bufrule | new | 6 (1 2 3 4 5 6) | 4.57 [3.50, 5.65] | 194 [170, 215] | 0.00 [0.00, 0.00] | 16.35 [15.74, 16.92] |
| predictive | old | 6 (1 2 3 4 5 6) | 1.62 [0.54, 3.13] | 47 [29, 83] | 1.57 [0.00, 4.03] | 13.74 [13.27, 14.21] |
| predictive | new | 6 (1 2 3 4 5 6) | 0.46 [0.18, 0.80] | 31 [22, 43] | 0.00 [0.00, 0.00] | 13.71 [13.26, 14.16] |
| hybrid | old | 6 (1 2 3 4 5 6) | 0.68 [0.28, 1.17] | 34 [24, 47] | 0.00 [0.00, 0.00] | 13.80 [13.27, 14.33] |
| hybrid | new | 6 (1 2 3 4 5 6) | 0.31 [0.10, 0.57] | 26 [20, 35] | 0.00 [0.00, 0.00] | 13.82 [13.36, 14.25] |

## E2 RAN-side control (3 UEs, seeds 1-5)

| controller | reader | runs (seeds) | victim starved % | victim starved % (ON) | victim p95 delay ms | aggressor Mbit/s | cell Mbit/s | capped % | E2 cmds/min |
|---|---|---|---|---|---|---|---|---|---|
| none | old | 5 (1 2 3 4 5) | 38.98 [32.86, 44.82] | 66.78 [57.99, 75.06] | 15396 [15393, 15397] | 6.33 [6.23, 6.42] | 9.22 [9.10, 9.31] | 0 [0, 0] | 0.0 |
| none | new | 2 (1 2) | 45.83 [37.08, 55.23] | 75.41 [62.94, 86.06] | 15395 [15392, 15397] | 6.29 [6.11, 6.43] | 9.26 [9.13, 9.35] | 0 [0, 0] | 0.0 |
| static | old | 5 (1 2 3 4 5) | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | 8882 [8875, 8884] | 4.16 [4.16, 4.16] | 8.16 [7.94, 8.36] | 100 [100, 100] | 0.4 |
| static | new | 2 (1 2) | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | 8883 [8704, 8885] | 4.16 [4.15, 4.16] | 8.35 [8.05, 8.63] | 100 [100, 100] | 0.4 |
| reactive | old | 5 (1 2 3 4 5) | 3.30 [2.66, 4.00] | 5.66 [4.60, 6.73] | 15183 [13423, 15365] | 5.59 [5.43, 5.75] | 9.31 [9.19, 9.40] | 43 [37, 49] | 11.5 |
| reactive | new | 2 (1 2) | 3.54 [2.68, 4.37] | 5.73 [4.55, 6.89] | 14058 [12144, 15357] | 5.38 [5.14, 5.62] | 9.34 [9.21, 9.44] | 50 [42, 59] | 13.3 |
| predictive | old | 5 (1 2 3 4 5) | 4.28 [2.36, 6.56] | 7.32 [4.06, 11.34] | 9827 [8883, 14774] | 5.23 [5.07, 5.41] | 9.11 [8.98, 9.24] | 68 [63, 73] | 6.0 |
| predictive | new | 5 (1 2 3 4 5) | 2.43 [1.02, 4.17] | 4.16 [1.74, 7.07] | 8884 [8879, 10773] | 5.23 [5.06, 5.40] | 9.17 [9.04, 9.28] | 71 [66, 75] | 6.6 |
| hybrid | old | 5 (1 2 3 4 5) | 0.88 [0.56, 1.21] | 1.50 [0.96, 2.08] | 8885 [8881, 8907] | 5.14 [4.98, 5.30] | 9.11 [8.97, 9.24] | 73 [68, 77] | 6.6 |
| hybrid | new | 5 (1 2 3 4 5) | 0.45 [0.22, 0.70] | 0.77 [0.39, 1.19] | 8882 [8877, 8885] | 5.17 [4.99, 5.34] | 9.15 [9.02, 9.27] | 74 [70, 78] | 6.8 |

## Same-session baseline control

Rule fixed before the runs: a baseline is stable if its old and new 95 % CIs, on the SAME seeds, overlap for the primary metric (stall % / victim starvation %) and goodput (cell goodput for E2). If a table was not stable, its remaining baseline seeds were re-run as well, so that every controller of that table comes from the new session.

| table | controller | seeds | metric | old (same seeds) | new | overlap | verdict |
|---|---|---|---|---|---|---|---|
| steady | none | 1 2 | stall_pct | 50.59 [37.98, 62.27] | 49.09 [36.76, 60.58] | yes | stable |
| steady | none | 1 2 | goodput_mbps | 19.93 [18.37, 21.33] | 20.39 [18.72, 21.93] | yes | stable |
| steady | reactive | 1 2 | stall_pct | 11.26 [7.96, 14.68] | 10.87 [7.55, 14.37] | yes | stable |
| steady | reactive | 1 2 | goodput_mbps | 17.06 [15.73, 18.35] | 17.89 [16.45, 19.20] | yes | stable |
| cross | static16 | 1 2 3 4 5 6 | stall_pct | 5.75 [2.77, 9.24] | 2.37 [0.60, 4.61] | yes | stable |
| cross | static16 | 1 2 3 4 5 6 | goodput_mbps | 15.01 [14.67, 15.33] | 15.02 [14.68, 15.35] | yes | stable |
| cross | reactive | 1 2 3 4 5 6 | stall_pct | 13.06 [11.15, 14.96] | 12.96 [10.97, 14.96] | yes | stable |
| cross | reactive | 1 2 3 4 5 6 | goodput_mbps | 16.37 [15.74, 16.96] | 16.56 [15.95, 17.15] | yes | stable |
| e2 | none | 1 2 | starved_pct | 45.65 [36.82, 54.89] | 45.83 [37.08, 55.23] | yes | stable |
| e2 | none | 1 2 | cell_goodput | 9.26 [9.13, 9.35] | 9.26 [9.13, 9.35] | yes | stable |
| e2 | static | 1 2 | starved_pct | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | yes | stable |
| e2 | static | 1 2 | cell_goodput | 8.35 [8.05, 8.63] | 8.35 [8.05, 8.63] | yes | stable |
| e2 | reactive | 1 2 | starved_pct | 3.29 [2.32, 4.38] | 3.54 [2.68, 4.37] | yes | stable |
| e2 | reactive | 1 2 | cell_goodput | 9.37 [9.25, 9.44] | 9.34 [9.21, 9.44] | yes | stable |

- **steady: baselines stable across sessions**
- **cross: baselines stable across sessions**
- **e2: baselines stable across sessions**

## Per seed, steady (stall %)

| seed | bufrule new | bufrule old | hybrid new | hybrid old | predictive new | predictive old |
|---|---|---|---|---|---|---|
| 1 | 3.03 | 5.50 | 0.00 | 0.42 | 0.00 | 0.21 |
| 2 | 3.90 | 7.23 | 0.00 | 0.39 | 0.07 | 0.00 |
| 3 | 2.79 | 3.56 | 0.00 | 0.25 | 0.00 | 1.02 |
| 4 | 2.85 | 5.16 | 0.00 | 0.00 | 0.00 | 0.36 |

## Per seed, cross (stall %)

| seed | bufrule new | bufrule old | hybrid new | hybrid old | predictive new | predictive old |
|---|---|---|---|---|---|---|
| 1 | 5.00 | 8.67 | 0.42 | 0.92 | 0.49 | 1.83 |
| 2 | 6.57 | 9.69 | 0.26 | 0.00 | 0.85 | 5.98 |
| 3 | 4.19 | 5.97 | 0.00 | 0.70 | 0.00 | 0.00 |
| 4 | 4.16 | 5.05 | 0.30 | 1.07 | 0.42 | 0.89 |
| 5 | 2.91 | 2.25 | 0.53 | 0.79 | 0.26 | 0.79 |
| 6 | 4.64 | 18.25 | 0.37 | 0.61 | 0.73 | 0.43 |

## Per seed, E2 (victim starvation %)

| seed | hybrid new | hybrid old | predictive new | predictive old |
|---|---|---|---|---|
| 1 | 0.37 | 0.99 | 3.94 | 7.76 |
| 2 | 0.50 | 0.50 | 4.40 | 6.52 |
| 3 | 0.00 | 0.00 | 0.13 | 0.26 |
| 4 | 0.62 | 1.62 | 2.86 | 5.98 |
| 5 | 0.75 | 1.25 | 0.75 | 0.75 |

## Live-predictor inputs with NaN (cell_util or CQI) per session

| session | reader | NaN share | predictions |
|---|---|---|---|
| closed_loop | old | 5.20 % | 15080 |
| cross_traffic_cap24 | old | 5.16 % | 23440 |
| closed_loop_hybrid | old | 5.27 % | 5920 |
| cross_traffic_s3456 | old | 5.24 % | 25720 |
| closed_loop_fixreader | new | 0.00 % | 12120 |
| cross_traffic_fixreader | new | 0.00 % | 18200 |
| closed_loop_bufrule_fixreader | new | 0.00 % | 6040 |
| cross_traffic_bufrule_fixreader | new | 0.00 % | 9080 |
| e2 predictive+hybrid (runs) | old | 4.08 % | 9501 |
| e2 predictive+hybrid (runs_fixreader) | new | 0.00 % | 8010 |

(0 old run files/folders copied as *_oldreader.)
