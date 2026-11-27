# Conference results: closed loop on the single-UE srsRAN testbed (cap 24 Mbit/s, real time)

> **Superseded for predictor-driven controllers (27 Nov 2026).** The predictive, hybrid and bufrule rows below were measured with the faulty log reader (about 5 % NaN inputs) and are kept for the record. Use [FIXREADER_RESULTS.md](FIXREADER_RESULTS.md): fixed-reader re-runs, same-session baseline control and direct differences. In particular, the static16 value (5.75 %) did not reproduce in the new session (2.37 %); predictive vs static16 is -1.9 stall points [-4.3, -0.1].

Controllers act at the traffic source (the sender backs off), not inside the RAN. Same back-off rule for every controller (halve the rate factor, at most once per second, floor 0.1; +0.025 per 250 ms). Stall = mean packet delay > 200 ms.

## Findings (worded from the CIs; no tuning on these runs)

- Steady cell (seeds 1-4): predictive 0.40 % [0.07, 0.82] is lower than none 48.89 % [40.20, 57.23]; hybrid 0.26 % [0.05, 0.54] is not clearly different from (CIs overlap) predictive 0.40 % [0.07, 0.82]; hybrid had lower stall time than predictive in 2 of 4 seeds.
- Changing capacity (seeds 1-6): predictive 1.62 % [0.54, 3.13] is not clearly different from (CIs overlap) static16 5.75 % [2.77, 9.24]; predictive below static16 in 4 of 6 seeds.
- Cost of predictive vs the fixed limit under changing capacity: loss 1.57 % [0.00, 4.03] vs 0.04 % [0.00, 0.09]; goodput 13.74 Mbit/s [13.27, 14.21] vs 15.01 Mbit/s [14.67, 15.33].
- Hybrid (model alarm OR observed stall) under changing capacity: hybrid 0.68 % [0.28, 1.17] is not clearly different from (CIs overlap) predictive 1.62 % [0.54, 3.13]; hybrid 0.68 % [0.28, 1.17] is lower than static16 5.75 % [2.77, 9.24]; hybrid below predictive in 2 of 6 seeds.
- Reacting after the stall is visible: steady reactive 11.05 % [8.79, 13.29] is higher than predictive 0.40 % [0.07, 0.82]; changing capacity reactive 13.06 % [11.15, 14.96] is higher than predictive 1.62 % [0.54, 3.13].
- TCP context (same bursts, one greedy flow, seeds 1-2; RTT from 4 Hz pings, a different metric from the UDP packet delay): bbr: goodput 21.4 Mbit/s, RTT > 200 ms (or lost) 0.0 % of pings, p95 RTT 61 ms (base RTT 31 ms); cubic: goodput 21.9 Mbit/s, RTT > 200 ms (or lost) 98.5 % of pings, p95 RTT 1140 ms (base RTT 31 ms).

## Reading notes (added by hand after the run; the bullets above are generated from the numbers)

1. **TCP context matters for the framing.** On the same bursts a single greedy **BBR** flow got 21.4 Mbit/s with 0.0 % of
   pings above 200 ms (p95 RTT 61 ms), while **CUBIC** got 21.9 Mbit/s but RTT > 200 ms on 98.5 % of pings (bufferbloat).
   Our source-side controllers drive a fixed-rate UDP application and reach 13.7-15.8 Mbit/s with 0.3-1.6 % stall time.
   So a delay-aware end-to-end congestion control already avoids this queueing for elastic TCP traffic, with more throughput;
   the case for the predictor is traffic that cannot use it (real-time / fixed-rate UDP, or control inside the RAN). Ping RTT
   and UDP packet delay are different metrics; the comparison is context, not a head-to-head result.
2. **Predictive vs the best fixed limit (changing capacity):** 1.62 % vs 5.75 % stall time, CIs overlap; predictive lower in
   4 of 6 seeds; static16 varies from 0 % (seeds 2, 4) to 17.6 % (seed 1). Do not claim "beats a fixed limit" yet.
3. **Hybrid** is the lowest stall time in both settings (0.26 % steady, 0.68 % changing capacity, 0 % loss) but not clearly
   different from predictive; it is clearly lower than static16 and reactive under changing capacity.
4. **Predictive's loss** under changing capacity (1.57 %, CI 0-4 %) is concentrated in a few runs; hybrid had 0 % loss.
5. All controllers act at the traffic source; none of these numbers is an E2/RAN-side control result.

Caveats: one emulated cell (ZMQ, single UE, 8-vCPU VM), 2-6 seeds x 6 min per controller; seeds 1-2 of the original four cross-traffic controllers come from the cap-24 session of 25 Nov 12:38, seeds 3-6 and all hybrid runs from 25 Nov 17:40-21:xx; in closed-loop seeds 3-4 (cap 24) the alarms came from a leftover predictor of the preceding session (same model and threshold, see RESULTS_SUMMARY.md); the VM froze at 19:43 during cross-traffic seed 6 (that run was discarded and re-run).


Metrics as closed_loop_analysis.py (250 ms bins, first 15 s skipped, stall = delay > 200 ms). 95 % CI: 30-s block bootstrap (2000x).

## Steady cell (no cross traffic), cap 24

| controller | runs (seeds) | minutes | stall time % | p95 delay ms | loss % | goodput Mbit/s |
|---|---|---|---|---|---|---|
| none | 4 (1 2 3 4) | 25.9 | 48.89 [40.20, 57.23] | 2013 [1985, 2055] | 31.44 [25.40, 36.54] | 19.75 [18.67, 20.78] |
| reactive | 4 (1 2 3 4) | 25.9 | 11.05 [8.79, 13.29] | 303 [276, 328] | 0.01 [0.00, 0.03] | 17.36 [16.48, 18.21] |
| bufrule | 4 (1 2 3 4) | 25.9 | 5.34 [3.76, 7.10] | 209 [171, 245] | 0.09 [0.00, 0.29] | 17.19 [16.35, 17.98] |
| predictive | 4 (1 2 3 4) | 25.9 | 0.40 [0.07, 0.82] | 43 [31, 62] | 0.00 [0.00, 0.00] | 15.58 [14.93, 16.17] |
| hybrid | 4 (1 2 3 4) | 25.9 | 0.26 [0.05, 0.54] | 36 [25, 46] | 0.00 [0.00, 0.00] | 15.84 [15.13, 16.49] |

## Changing capacity (cross traffic 6-10 Mbit/s bursts), cap 24

| controller | runs (seeds) | minutes | stall time % | p95 delay ms | loss % | goodput Mbit/s |
|---|---|---|---|---|---|---|
| static16 | 6 (1 2 3 4 5 6) | 39.0 | 5.75 [2.77, 9.24] | 242 [59, 421] | 0.04 [0.00, 0.09] | 15.01 [14.67, 15.33] |
| reactive | 6 (1 2 3 4 5 6) | 39.0 | 13.06 [11.15, 14.96] | 330 [305, 352] | 0.01 [0.00, 0.02] | 16.37 [15.74, 16.96] |
| bufrule | 6 (1 2 3 4 5 6) | 39.0 | 8.25 [5.93, 10.83] | 289 [222, 425] | 0.31 [0.01, 0.82] | 15.59 [14.85, 16.29] |
| predictive | 6 (1 2 3 4 5 6) | 39.0 | 1.62 [0.54, 3.13] | 47 [29, 83] | 1.57 [0.00, 4.03] | 13.74 [13.27, 14.21] |
| hybrid | 6 (1 2 3 4 5 6) | 39.0 | 0.68 [0.28, 1.17] | 34 [24, 47] | 0.00 [0.00, 0.00] | 13.80 [13.27, 14.33] |

## Stall time % per seed (steady)

| seed | bufrule | hybrid | none | predictive | reactive |
|---|---|---|---|---|---|
| 1 | 5.50 | 0.42 | 43.44 | 0.21 | 9.58 |
| 2 | 7.23 | 0.39 | 57.19 | 0.00 | 12.81 |
| 3 | 3.56 | 0.25 | 47.94 | 1.02 | 10.73 |
| 4 | 5.16 | 0.00 | 46.79 | 0.36 | 10.99 |

## Stall time % per seed (cross)

| seed | bufrule | hybrid | predictive | reactive | static16 |
|---|---|---|---|---|---|
| 1 | 8.67 | 0.92 | 1.83 | 13.11 | 17.62 |
| 2 | 9.69 | 0.00 | 5.98 | 16.25 | 0.00 |
| 3 | 5.97 | 0.70 | 0.00 | 12.38 | 5.08 |
| 4 | 5.05 | 1.07 | 0.89 | 12.05 | 0.00 |
| 5 | 2.25 | 0.79 | 0.79 | 11.96 | 7.20 |
| 6 | 18.25 | 0.61 | 0.43 | 12.74 | 6.10 |

## TCP context (same cross-traffic schedule, one greedy TCP flow, 4 Hz pings)

| run | cc | goodput Mbit/s | retransmits | base RTT ms | RTT median ms | RTT p95 ms | RTT > 200 ms (% of replies) | lost pings | RTT > 200 ms or lost (% of pings) |
|---|---|---|---|---|---|---|---|---|---|
| tcp_s1_cubic | cubic | 21.87 | 6624 | 31.4 | 737.0 | 1178.5 | 98.68 | 0 | 98.68 |
| tcp_s1_bbr | bbr | 21.37 | 3 | 31.2 | 41.6 | 61.8 | 0.07 | 0 | 0.07 |
| tcp_s2_cubic | cubic | 21.91 | 7649 | 30.9 | 649.0 | 1101.9 | 98.34 | 0 | 98.34 |
| tcp_s2_bbr | bbr | 21.48 | 0 | 30.7 | 41.3 | 59.2 | 0.00 | 0 | 0.00 |

