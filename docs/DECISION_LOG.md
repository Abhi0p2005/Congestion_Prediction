# Multi-UE pipeline: results summary and decision log

(Updated as the pipeline runs. Times are IST on the testbed VM.)

## Decision log

| When | Decision | Reason |
|---|---|---|
| 24 Nov 15:15 | Skipped a separate 30-min "baseline memory" test; memory is logged every 30 s in every E7 run instead | The first 30-min test was cut by a ~3.8 h VM pause (host slept at ~15:21) |
| 24 Nov 19:10 | Added `/etc/NetworkManager/conf.d/99-unmanaged-docker.conf` (NetworkManager must not manage `br-*`, `veth*`, `docker0`); `start_mue.sh` re-adds 10.53.1.1 / restarts the core container if the bridge is broken | After the resume NetworkManager detached the core's veth and removed 10.53.1.1 |
| 24 Nov 19:40 | Stopped work until the host was fixed (user powered the VM off/on, AC power, best performance, sleep off) | After the host woke, clock reads took 4.2 us and syscalls 4.7 us (normal ~0.05/0.2 us); multi-UE ran at 0.13x instead of 0.50x. After the power cycle: 0.17 us / 0.76 us, SD2 = 0.496x |
| 24 Nov 19:50 | `closed_loop_kit.zip` was not found in `~/Desktop/oran-work`; the newest kit on the VM (`~/Downloads/closed_loop_kit(1).zip`) was unzipped into `e6_tools_kit_new/`. It is byte-identical to `e6_tools/` and has no `run_cross_traffic.sh` and no `udp_load.py cross` mode | The kit with the cross-traffic script has not reached the VM |
| 24 Nov 20:00 | E7 uses 3 UEs (1 victim at 60-90 % of capacity + 2 aggressors), victim rotated across runs; fallback to 2 UEs if 3 are not stable within 1 h (user's decision) | 2-UE trial: the gNB's proportional-fair scheduler gives the victim half the cell when the aggressor is HIGH, so a 60-90 % victim gets ratio 0.75-0.8 and is never starved (min 0.52, 0 onsets) |
| 24 Nov 20:00 | `e7_check.py` "uncontended" check redefined: bins with total offered <= capacity and no HIGH phase in the previous 20 bins | The first definition (<= 70 % of capacity) matched almost no bins, because victim + aggressor LOW is already 74-94 % |
| 24 Nov 20:00 | Label definition unchanged everywhere (ratio < 0.5, 2-bin hysteresis, onset 4 bins ahead) | User's rule |
| 24 Nov 20:35 | scikit-learn installed with `pip --no-deps --target multi_ue/.pylib_ana` (scikit-learn 1.5.2, joblib 1.4.2, threadpoolctl 3.5.0); analysis runs with `PYTHONPATH=multi_ue/.pylib_ana`. System numpy/scipy untouched | sklearn was missing; `python3-venv` is not installed, and the system Python carries GNU Radio/onnxruntime with a numpy pin |
| 24 Nov 20:38 | MISTAKE (mine): an analysis smoke test (8-thread GBT) ran for ~10 min during the 30-min 3-UE stability test and slowed the emulation to 0.42-0.48x (then 0.53-0.57x while the throttle caught up). Rule since then: no heavy compute while the stack collects | The stability verdict (releases/swap/gaps) is unaffected, the time-scale statistic of that test is contaminated |
| 24 Nov 20:40 | Phase 3 kit: `e6_tools_p3/` = copy of `e6_tools` without result folders; `run_cross_traffic.sh` and `udp_load.py cross` RECONSTRUCTED there from the handoff (controllers none/reactive/predictive/static16, cross flow ON/OFF 30-60 % of capacity, 15-45 s phases) | Original script not on the VM; copy also keeps `run_closed_loop.sh` from overwriting `e6_tools/closed_loop/manifest.csv` |
| 24 Nov 21:00 | ORIGINAL kit (ML side) found at `~/Desktop/closed_loop_kit.zip` (identical md5 0ed2a788... to `~/Downloads/closed_loop_kit(2).zip`, added 20:53) and unzipped to `e6_tools_orig/` (`e6_tools/` untouched). Phase 3 uses ONLY the original `run_cross_traffic.sh` and `udp_load.py`, copied into `e6_tools_p3/`; my reconstructions kept as `*_reconstructed` (not used) | User instruction |
| 24 Nov 21:00 | Diff `e6_tools_orig/udp_load.py` vs `e6_tools/udp_load.py` (used for closed-loop seeds 1-2): ONLY additions = `make_cross_schedule()` + the `cross` subcommand (ON 6-10 Mbps absolute, 10-25 s; OFF 15-30 s; seed 1000+s). `Controller`, `send()`, `make_schedule()` byte-identical. `run_closed_loop.sh`, `xapp_lite.py`, `closed_loop_analysis.py`, `testbed_live_stall_kpm/` identical; README_CLOSED_LOOP.md only adds the cross-traffic section | No difference that affects comparability with seeds 1-2 |
| 24 Nov 21:00 | Cross-traffic controllers = the script's defaults: static16, predictive, reactive, bufrule (reversed order on even seeds) | User instruction; note the reconstruction had used none/reactive/predictive/static16 |
| 24 Nov 21:05 | 3-UE stability verdict: STABLE (30 min at 110 %, SD2): no RRC release, 3/3 UEs attached and pingable, delivered 91 % each, longest gap 0.75 s. The two 4 s report pauses (20:32) and the swap jumps (20:29-38, 20:55: gNB 564 MB swapped) coincide with my smoke test and with Firefox being opened to fetch the kit; swap was flat 20:40-20:54 with the stack alone | Stability criteria met; external disturbances identified. Firefox closed again |
| 24 Nov 21:10 | SD3 instead of SD2 for E7 | With 3 UEs + UL streams SD2 ran CPU-bound at 0.469x median (p5 0.435, CV 0.08). SD3: 0.333x, p5-p95 0.331-0.335, CV 0.00 under full overload |
| 24 Nov 21:10 | E7 capacity = 9.33 Mbps wall at SD3 (3 x 3.11, = 28.0 Mbps radio, same radio capacity as SD2 and as 2 UEs) ; UL stream per UE = 2/SD Mbps wall (= 2 Mbps radio, as E6) | Measured 2-min flood |
| 24 Nov 21:15 | Victim range kept at 60-90 % (label unchanged). With 3 UEs the fair share 1/3 keeps a victim <= 66.7 % at ratio >= 0.5, so seeds 1, 3, 4, 8 (64.0/67.1/67.1/66.8 %) will show (almost) no victim starvation; seeds 2, 5, 6, 7, 9, 10 can | Physics of proportional-fair scheduling; reported, not tuned away |
| 24 Nov 21:20 | Tool fixes: all senders of a run stop together; pre-run health check waits up to ~5 min for queues to drain before a restart; time offset from per-RNTI correlations; uncontended check = n/a when a run has no uncontended bins; NEW outage check (offered > 0 but 0 delivered for >= 12 bins) + srsUE RLC error count | Found in trials 3-5 |
| 24 Nov 21:25 | Known srsUE fault: under heavy overload (trial5: victim 88.7 % + 2 aggressors up to 200 %) srsUE logged RLC AM errors ("Current SO larger than SO_start + segment_length") and afterwards the user plane of all 3 UEs was dead (GTP-U reached the gNB, nothing came back); run_e7.sh detected it before the next run and restarted the stack automatically | Every run is checked for zero-delivery outages so a dead bearer is never mistaken for starvation |
| 24 Nov 21:43 | Closed Firefox again (re-opened ~21:37, 1.8 GB; E7 run 1 swap +377 MB, gNB itself not swapped) | Standing instruction: no GUI apps during runs; user away |
| 24 Nov 21:42 | Unattended pipeline `multi_ue/run_overnight_v2.sh` started (setsid -f, parent = init; log FINAL/overnight.log). v1 was stopped while still waiting in step A (log kept as overnight_v1.log) because v2 also re-runs seeds missing from the manifest and is fully detached from the Claude session | User away 3-4 h; the chain must survive this session |
| 24 Nov 21:47 | E7 restarted from seed 1 WITHOUT uplink streams (UL_MBPS=0) for all seeds; the first collection (UL 0.667 Mbps wall per UE) was stopped and kept as `multi_ue/e7/runs_ul1_aborted/` (run 1 invalid: srsUE UE2 segfault after 28 s froze the lockstep emulation, all UEs then received nothing; run 2 aborted after a few seconds). Overnight script switched v2 -> v3 (retries also UL_MBPS=0) while v2 was still waiting in step A | Crash backtrace: srsran::rlc_am_nr_tx::build_retx_pdu_without_segmentation <- mac_nr::new_grant_ul (srsUE 23.04 UL RLC AM retransmission), triggered by UL data + 33-50 % UL BLER through the broker. The 30-min 3-UE test without UL never crashed. The E7 spec has no UL stream (it was my addition for E6 parity); UL KPMs are still filled by RLC status/BSR traffic |
| 24 Nov 22:15 | Kept the original udp_load.py sender unchanged; documented a quirk: its burst credit is capped at 10 ms of the current rate, so a rate below 0.96 Mbps (1 packet of 1200 B per 10 ms) sends NOTHING. Aggressor LOW phases draw 10-30 % of 9.33 Mbps = 0.93-2.8 Mbps, so draws below ~10.3 % (~1.5 % of LOW phases) send nothing (E7 seed 2: UE1 offered 0 bytes for 12 s at 22:04:19-31, gNB buffer 0, no error). Those bins have offered = 0, are dropped by the converter and appear as GAPS in that UE's series (e7_check 'gaps' FAIL), never as starvation; windows never cross a gap | Protocol unchanged mid-collection; no effect on labels (no fake starvation) |
| 24 Nov 23:43 | Phase 3 single-UE capacity: burst probe 25.31 Mbps vs earlier 37.4 -> changed, cap 24 x 25.31/37.4 = 16.2 (speed 0.904x) | Rule: probe within 37.4 +-10 % -> 24, else scale 24 by the ratio |
| 24 Nov 23:43 | Phase 3 cap = 16.2 Mbps by the user's rule (burst probe 25.31 Mbps, not within 37.4 +-10 % -> 24 x 25.31/37.4). CONCERN for the user: single-UE speed is 0.904x (faster than ~0.87x before) and the handoff says the old 37.4 probe overestimated a sustained ~24 Mbps, so the probe may have changed rather than the cell. Seeds 3-4 and the cross-traffic runs at cap 16.2 are therefore NOT directly comparable with closed-loop seeds 1-2 at cap 24 | Rule followed as specified; flagged instead of overridden |
| 24 Nov 23:50 | E7 validation: all 10 seeds valid (no outage, no dead bearer, no retries). e7_check ALL_OK FAIL on 3 runs, all explained: s1 victim 64 % never < 0.5 (fair share); s2/s3 aggressor UE1 sender quirk (0 bytes offered for some seconds -> 1 gap, 28-35 bins without a UE1 row); s3 'uncontended' median 0.67 for the victim over only 29 bins (the check excludes recent HIGH phases but not RAMP or the victim's own backlog - check limitation) | Data kept as valid; nothing re-run |
| 24 Nov 23:50 | Fixed a bug in my e7_check.py (variable clash wrote run=0 in the per-UE label table / labels_per_run.csv); re-ran the check niced (seconds of one core) during Phase 3; previous output kept as FINAL/e7_check.before_runfix.md | Counts were correct, only the run names were lost |
| 25 Nov 00:40 | Cross-traffic result (cap 16.2, 2 seeds x 6 min per controller): stall time static16 0.0 %, predictive 0.27 %, bufrule 1.7 %, reactive 7.7 %; goodput 12.9 / 12.1 / 14.1 / 14.3 Mbps. Interpretation (cautious): the fixed 16 Mbps limit never stalled although 6-10 Mbps bursts competed, so the real sustained capacity was well above 16 + bursts (~25 Mbps, consistent with the 25.3 probe). With cap 16.2 the demand schedule was too low to stress the fixed limit, so this session does NOT answer 'predictive beats vs matches a fixed limit'; it should be repeated at the measured sustained capacity (~25) | Reported as measured; no claim drawn |
| 25 Nov 11:58 | Overnight chain did NOT finish: the VM was paused from outside at 00:41:53 (NetworkManager 'sleeping', no guest suspend logged, GNOME idle-suspend = nothing) and resumed 11:53. After the resume the clock was degraded again (time.time 11.3 us, getppid 5.6 us). Closed-loop seeds 3-4 at cap 16.2 were interrupted inside run cl_s3_none and stopped; folder renamed e6_tools_p3/closed_loop_cap16_INTERRUPTED_by_VM_pause (not used). Cross-traffic at cap 16.2 (complete, before the pause) renamed e6_tools_p3/cross_traffic_cap16_lightload. E7 analysis and packaging (steps F-H) never ran | Host-side pause; data after it would be invalid |
| 25 Nov 12:32 | VM power-cycled by the user; health check passed (time.time 0.256 us, getppid 0.81 us) | Required after the overnight pause |
| 25 Nov 12:34 | E7 analysis run with the stack stopped (75 s, 24 105 windows); FINAL/E7_RESULTS.md written by e7_report.py (wording from CIs only) | Planned step F of the overnight chain |
| 25 Nov 12:34 | FINAL_for_ML.zip built (8.0 MB) WITHOUT cap-24 sessions; cap-16.2 cross traffic labelled LIGHTLOAD, cap-16.2 closed loop labelled UNUSABLE | User instruction |
| 25 Nov 12:34 | Cap-24 re-runs started detached (multi_ue/run_cap24.sh, log FINAL/cap24.log) in a fresh copy e6_tools_cap24/ (scripts md5-identical to the original kit), watchdog deadline 17:00 | User instruction (cap 24 fixed, never overwrite) |
| 25 Nov 13:00 | Demo dashboard maps RNTI 0x4601/2/3 -> UE1/2/3 by attach order (verified in all 10 E7 runs and all 3-UE starts); live correlation mapping dropped | At saturation all UEs get equal fair shares, so a live correlation cannot tell them apart |
| 25 Nov 13:35 | Bug (mine) in run_cap24.sh: the rsync exclude 'closed_loop*' also skipped closed_loop_analysis.py, so the cross-traffic script's final analysis failed ('can't open file'). Data complete (8 runs in manifest). Added the original file (md5 3b01f7e2..., identical) to e6_tools_cap24/ while closed-loop seed 3 was running (file addition, no script edited) and ran the analysis niced | No data affected |
| 25 Nov 13:35 | Cross traffic at cap 24 (2 seeds x 6 min per controller): stall time predictive 3.99 %, static16 8.45 %, bufrule 9.20 %, reactive 14.74 %; p95 delay 124 / 310 / 285 / 361 ms; loss 4.88 / 0.00 / 0.07 / 0.00 %; goodput 13.57 / 14.94 / 15.38 / 15.86 Mbps | Reported as measured: predictive halves the stall time of the best fixed limit under changing capacity, at the cost of 4.9 % loss and ~9 % less goodput (trade-off, 2 seeds only) |
| 25 Nov 14:31 | Cap-24 re-runs complete, no VM pause (single-UE speed 0.908x). Closed loop seeds 3-4: stall time none 47.4 %, reactive 10.9 %, bufrule 4.4 %, predictive 0.67 %. Pooled seeds 1-4 (16 runs): none 48.9 %, reactive 11.1 %, bufrule 5.3 %, predictive 0.40 % (p95 delay 2013 / 303 / 209 / 43 ms; goodput 19.8 / 17.4 / 17.2 / 15.6 Mbps). FINAL/FINAL_cap24.zip (8.8 MB) | Seeds 3-4 reproduce the 15-Nov seeds 1-2 result |
| 25 Nov 14:45 | Exported the E7 live model multi_ue/e7/e7_live_starvation_buf/ (6 standard KPMs + gNB DL buffer occupancy; not a 3GPP KPM): 3 HistGBT (e7_analysis settings, seeds 0-2) on all 10 runs, ONNX with in-graph float64 NaN-aware window features; LORO PR-AUC 0.624 [0.527, 0.717], thresholds p >= 0.4732 / 0.0974 / 0.0252 at 1/5/10 % false alarms (events caught 75 / 86 / 88 %; victims 35 / 57 / 57 %, aggressors 97 / 99 / 100 %; warning 0.93 / 1.18 / 1.34 s). ONNX vs sklearn: median |diff| 1.6e-8, 0.12 % of windows > 1e-3, max 0.024, alarm-decision flips 0 / 0 / 1 of 24 105. Replay via xapp_lite_multi: median 0.050 ms per prediction. Used by demo.sh multi | ML-side request. Two failed export attempts kept (float/double type mismatch; float32 split thresholds flipped decisions, max diff 0.109 -> fixed by writing exact float64 thresholds via nodes_values_as_tensor) |
| 25 Nov 17:08 | CONFIRMED (user's observation): during cap-24 closed loop seeds 3-4 TWO predictors existed. The original scripts start xapp_lite.py as `(cd "$DIR" && python3 ...) & XPID=$!`, so `kill $XPID` kills the subshell, not the predictor: the cross-traffic predictor kept running until 14:30 (23 440 rows in cross_traffic_cap24/xapp_predictions.csv, 12:38-14:30). The closed-loop session's own predictor crashed at 13:32:09 (race on /tmp/congestion_alarm.tmp, FileNotFoundError), so from then on the leftover predictor alone wrote the alarm file. Same model, threshold and gNB log, so the controllers saw equivalent alarms; results kept, but the predictions of seeds 3-4 are in cross_traffic_cap24/xapp_predictions.csv (rows after 13:31:55), not in closed_loop_cap24/ | Provenance note; fixed for the conference sessions |
| 25 Nov 17:08 | Conference kit e6_tools_conf/ = copy of e6_tools_cap24 (md5-identical to the original kit), changed ONLY by: (1) udp_load.py: new controller 'hybrid' (trigger = model alarm OR observed stall, each test copied verbatim from the predictive and reactive branches; same back-off) + 'hybrid' in the --control choices; (2) run_closed_loop.sh: optional 4th argument = controller list (default order unchanged); (3) both run scripts: `exec python3 xapp_lite.py` so $XPID is the predictor and is really killed; (4) closed_loop_analysis.py: 'hybrid' added to the table order. Diffs in FINAL/conf_kit_diff.txt | User request |
| 25 Nov 17:08 | Offline unit test of the hybrid trigger (replay of cross_traffic_cap24 cl_s2_predictive and cl_s2_reactive: recorded alarms + receiver logs, bin by bin): hybrid == (predictive OR reactive) in 1598/1598 bins for both runs | Before live use |
| 25 Nov 17:10 | Conference sessions started detached (e6_tools_conf/conf_sessions.sh, master log FINAL/conf_master.log, one log per session): a) closed loop hybrid seeds 1-4, b) cross traffic seeds 3-6 x {static16, predictive, reactive, bufrule, hybrid}, c) cross traffic hybrid seeds 1-2, d) TCP context CUBIC/BBR seeds 1-2; before every session: clock check, kill all xapp_lite/udp_load/iperf3, rm /tmp/congestion_alarm*, close Firefox; predictor PIDs logged every 30 s (session a: exactly 1, PID 5004) | User request |
| 25 Nov 17:40 | Conference session a (closed loop hybrid, seeds 1-4) complete: 4 runs, stall time 0.26 %, p95 delay 36 ms, loss 0 %, goodput 15.8 Mbit/s; exactly one predictor throughout | - |
| 25 Nov 19:43 | VM FROZE during session b (cross traffic seed 6, controller reactive) and was hard-restarted by the user. Previous-boot journal: from 19:40:34 the kernel reports `blk_mq_run_work_fn hogged CPU` (escalating to 4096x), `mpt_fault_reset_work [mptbase]` (VMware LSI virtual disk controller resets) and e1000 watchdog stalls, RT throttling activated 19:40:45, Docker could not signal the core container, open5gs-scpd segfault 19:49:31; no OOM, no swap use. Shortly before: anacron daily jobs (19:34:52) and Firefox launched from the desktop (19:34:54). Likely cause: virtual-disk I/O stall on the host side, triggered/worsened by that disk activity | Not provable from inside the guest; anacron timer stopped for this boot, Firefox closed before every session |
| 25 Nov 19:56 | Session b recovery: 17 runs complete (in manifest) kept; the run in progress (cl_s6_reactive, no manifest line) renamed *_INVALID_vmfreeze (kept, not used); folder renamed cross_traffic_s3456/. The 3 missing pairs (seed 6: reactive, predictive, static16) re-run in a separate session (cross_traffic_s3456_part2/, kept) and their run files copied + manifest rows appended into cross_traffic_s3456/ (the original script rewrites its manifest, so it cannot run into the existing folder). Part 1's gNB log was lost (extracted only at session end; /tmp is cleared at boot) | User instruction |
| 25 Nov 19:57 | conf_sessions_v2.sh started detached (b2 missing pairs -> c hybrid seeds 1-2 -> d TCP context -> analysis -> FINAL_conf.zip), same rules (clock check, one predictor, cleanup, Firefox closed) | - |
| 25 Nov 20:15 | E2 control groundwork (user request: try E2 harder). Read-only findings: srsRAN DU implements E2SM-RC Style 2 Action 6 'Slice-level PRB quota' (per-UE min/max/dedicated PRB ratio, lib/e2/e2sm/e2sm_rc/e2sm_rc_control_action_du_executor.cpp); the installed oran-sc-ric (all images local) has simple_rc_xapp.py using control_slice_level_prb_quota() with E2 node gnbd_001_001_00019b_0 = our gnb_id 411; gNB e2 addr 10.0.2.10 = RIC e2term. The old note says only 'E2 agent crashed the gNB during bring-up' (no log kept; the intended start order was core -> RIC -> gNB). e2_test/e2_feasibility.sh started detached: it WAITS for the conference chain, then RIC up -> single-UE gNB with E2 on (copies, only enable_du_e2/bind_addr changed) -> steady 19.2 Mbit/s + simple_rc_xapp cycling max PRB ratio 30/50/70/100 % -> per-phase UE throughput/PRBs -> everything stopped | Never runs during collection; for a RAN-side action in multi-UE (cap the aggressors' PRB ratio on the victim's alarm) single-UE feasibility is needed first |
| 25 Nov 21:04 | Conference chain finished: FINAL/FINAL_conf.zip (12 MB, 270 files), FINAL/CONF_RESULTS.md (tables with 30-s block-bootstrap CIs + generated bullets + hand-written reading notes: BBR context, predictive vs static16 CIs overlap, hybrid lowest but overlapping with predictive, source-side only) | - |
| 25 Nov 21:05 | E2 WORKS: with the RIC started BEFORE the gNB, the single-UE gNB runs with enable_du_e2: true (bind_addr 10.0.2.1): 'E2AP: Connection to Near-RT-RIC on 10.0.2.10:36421 completed', E2 setup OK, UE attached. The old 'E2 crashes the gNB' was most likely the start order (no RIC listening) | e2_test/run_20261125_210410 |
| 25 Nov 21:06 | E2 test v1 did not exercise RC control (my bug: output dir root-owned, the sender (user oran) died with PermissionError, the test ended before the xApp sent anything); v2 = v1 + oran-owned dir + fixed 150 s duration | e2_test/e2_feasibility_v2.sh |
| 25 Nov 21:10 | E2SM-RC Slice-level PRB quota (Style 2 Action 6) VERIFIED end to end: simple_rc_xapp (oran-sc-ric) sent 20 RIC Control Requests to gnbd_001_001_00019b_0 / UE 0, all acknowledged; at 19.2 Mbit/s offered the UE got max-ratio 30/50/70/100 % -> DL PRBs per report 3702/6159/8395/11075 (28.5/47.4/64.6/85.2 % of 13000) and 9.7/16.2/22.1/28.9 Mbit/s, identical in all 5 cycles; effect within the 5-s phase | First RAN-side control result; e2_test/run_20261125_210622_v2/effect_summary_utc.txt |
| 25 Nov 22:05 | FOUND (E2 smoke test): `pkill -INT` never stopped background senders - bash starts background jobs of a non-interactive script with SIGINT ignored, so Python never installs its KeyboardInterrupt handler. In run_e7.sh this meant the 'stop all senders when the first finishes' step did nothing: remaining senders ran to their own schedule end (up to +52 s after t_end). Data after t_end is ignored by the converter, BUT leftover senders overlapped the START of 3 E7 runs: s3 3 s, s5 3 s, s8 9 s wall (~4-12 reports) on one UE's port, so that UE's receiver may have counted bytes its own sender did not offer in those first seconds. All other runs and all later parts unaffected; E7 not re-run, caveat documented | E2 collector fixed: SIGTERM + run-start cleanup + dead-user-plane check limited to the run window |
| 25 Nov 22:05 | Multi-UE E2 trial (3 UEs SD3 + RIC): F1AP 0/1/2 = RNTI 0x4601/2/3; both aggressors capped at 20 % -> victim 9.6 -> 16.6 Mbit/s radio, delivered/offered 0.51 -> 0.82 (10 %: 22.7 Mbit/s, 30 %: no effect - fair share ~28 %); 13/13 commands acked (ack 2-7 ms, gNB receipt 0.6-3 ms); effect visible in the 1st-2nd gNB report: median 0.75 s wall = 0.25 s radio (max 1.05 s wall); memory peak 6.4 GB used, 1.18 GB available, swap +26 MB. Chosen action: cap 20 % | e2_multi/trial_20261125_213436_3ue/trial_summary.txt |
| 25 Nov 22:05 | Victim predictor (step 2): victim PR-AUC own6 0.132 [0.080, 0.241], own6 + other UEs' standard KPMs (ctx16, mean/max of others) 0.134 [0.083, 0.250], own6 + DL buffer (buf7) 0.256 [0.139, 0.458], load average 0.091. ctx16 CI lower bound 0.083 <= 0.091 -> buf7 used (gNB metric, not a 3GPP KPM); exported multi_ue/e7/e2_victim_model (5 % victim threshold p >= 0.0757; ONNX vs sklearn median 1.6e-8, 0 flips at 1/5 %) | User's decision rule |
| 25 Nov 22:05 | E2 kit e2_kit/: udp_load.py = conference version + 'onoff' victim mode + fix of the < 0.96 Mbit/s rate quirk (burst credit >= 1 packet; verified on loopback 0.467 Mbit/s: original 0, fixed sends); e2_controller.py (one predictor, triggers none/static/reactive/predictive/hybrid, cap 20 %, release after 12 reports = 3 s radio); e2_actuator.py in the RIC xApp folder (E2SM-RC Slice-level PRB quota, every command and ack timestamped); e2_collect.sh (Latin-square controller order) | Release hold interpreted in radio time (12 reports), consistent with the label horizon |
| 25 Nov 22:04 | E2 smoke test 2 (1.5 min, hybrid): all senders stop within 1 s of t_end, run valid, 15/15 E2 commands acked, aggressors capped 59 % | Validates the SIGTERM / window fixes |
| 25 Nov 22:07 | Multi-UE E2 collection started detached (e2_kit/e2_collect.sh, log FINAL/e2_collect.log): 5 seeds x {none, static, reactive, predictive, hybrid} x 10 min, Latin-square order, RIC before gNB, actuator restarted per run, caps released before each run ends, dead-user-plane runs re-run once; e2_after.sh waits and then runs e2_analysis.py -> FINAL/E2_RESULTS.md + FINAL/FINAL_e2.zip. Expected end ~02:50 (deadline 04:30) | User plan steps 3-6 |
| 26 Nov 01:17 | E2 collection PAUSED cleanly at the user's request (PC to be switched off): stopped in the pause after run 17 (s4 hybrid); 17/25 runs complete and valid (seeds 1-3 x 5 controllers, s4 predictive, s4 hybrid); actuator stopped, caps released, stack and RIC stopped; analysis waiter stopped (would have analysed partial data). NOT suspended (suspend/resume degrades the VM clock). Remaining 8 pairs (s4: none, static, reactive; s5: all five) via e2_kit/e2_collect_resume.sh after a cold boot | Runs on two days with identical configs/scripts; noted as a caveat |
| 26 Nov 11:50 | Resumed after a cold boot (clock 0.089 us). At the cold start ric_e2mgr exited ('dial tcp 10.0.2.12:6379: connection refused': started before its redis/dbaas was ready), so E2 Setup never completed and RIC control requests were not acknowledged (0/3 init acks). Run e2_s4_none (controller none: sends no controls; fresh gNB without caps) kept as valid | My health check only tested the SCTP connection; yesterday's 17 runs all had acks == commands |
| 26 Nov 12:05 | e2_collect_resume_v2.sh: RIC started in dependency order (dbaas first, wait for 6379, then all; 7/7 containers required, one retry), e2mgr must be running, and every run's actuator must get 3/3 acks for its init commands (else stack restart + one retry, else skip). First run s4_static: 3/3 acks after the stack restart | Prevents runs with silently inactive E2 control |
| 26 Nov 12:40 | BUG (mine) in e2_controller.py: race between the controller opening the victim's send/recv CSV and the sender flushing its header (written only with the first data row). When the controller read the empty header, it ignored every later row, so 'starved' was always 0. Affected: e2_s3_hybrid (hybrid degraded to predictive-only), e2_s4_reactive (never triggered, 0 % capped), e2_s4_static (unaffected: static ignores the signal). All other runs read both logs. Victim metrics in the analysis come from the traffic logs, not from the controller, so valid runs are unaffected. Fix: header accepted only as a complete line, partial trailing lines kept (unit-tested; md5 before/after in FINAL/e2_controller_md5.txt); file fixed in place between runs (the running controller had its code loaded). e2_finish.sh: after the resume, mark e2_s3_hybrid and e2_s4_reactive invalid (manifest backup manifest.before_race_fix.csv), re-run those 2 pairs with the fix (suffix _resume), then analysis + zip | The two invalid runs are replaced, not discarded silently |
| 26 Nov 12:42 | The two 'more than one controller/predictor' warnings in e2_collect_resume_v2.log (12:33:56, 12:34:41) are false positives: the collector counts processes whose command line contains the controller's file name, and my own shell commands at those times (fix + unit test, launch of e2_finish.sh) contained it. Only one controller process ran (PID 39707, run e2_s5_hybrid, which had read both traffic logs correctly) | Verified with ps |
| 26 Nov 13:51 | e2_finish.sh re-ran the 2 race-affected pairs (e2_s3_hybrid_resume, e2_s4_reactive_resume: both valid, controller read both traffic logs, 3/3 init acks, 67/67 and 139/139 acks). The resume script's own final step then re-ran the same pairs AGAIN (it saw the originals marked invalid): e2_s3_hybrid_retry completed (valid, kept as an unused extra replicate), the second duplicate was stopped before it started (between runs). The analysis uses the first valid run per (seed, controller) in name order = the *_resume runs | Duplicates add no information to the design; documented, not deleted |
| 26 Nov 14:03 | E2 collection complete: 25 (seed, controller) pairs valid (23 original + 2 *_resume replacements); stack and RIC stopped; analysis + FINAL_e2.zip running | - |
| 26 Nov 14:15 | E2 experiment complete: FINAL/FINAL_e2.zip (17 MB), FINAL/E2_RESULTS.md (+ hand-written reading notes). Victim starvation: none 39.0 %, static 0.0 %, reactive 3.3 %, predictive 4.3 %, hybrid 0.9 %; hybrid keeps +24 % aggressor / +12 % cell goodput vs static; predictive vs reactive CIs overlap; victim p95 delay stays ~8.9 s even under static (starvation avoided, queueing delay not) | - |
| 26 Nov 14:20 | Demo tests: single (live switch none -> predictive works after fixing the control-file write: the dashboard (user oran) could not replace a root-owned file in sticky /tmp; first attempt kept as screenshot_single_FAILED_switch_still_none.png) and multi (3 UEs, per-UE predictions with the E7 buffer model, roles and RNTI mapping correct). Screenshots demo/screenshot_single_none.png, screenshot_single_predictive.png, screenshot_multi.png | - |
| 26 Nov 14:35 | FOUND (affects ALL live-predictor results): the gNB-log follower in the ORIGINAL xapp_lite.py (and copied into my xapp_lite_multi.py and e2_controller.py) yields partially written lines; a truncated metrics line gives NaN inputs. Live predictions with NaN cell_util/CQI: 5.2 % in every single-UE session (15-Nov closed loop, cap-24, conference) and 5.8-7.5 % of victim reports in the E2 runs. Offline replay of the saved gNB logs with complete lines (no NaN) vs the recorded live predictions: alarm decisions differ in 4.65 % (closed loop s1-2), 5.81 % (cap-24 cross traffic), 4.89 % (conference hybrid) of reports; the live predictor alarmed ~5 % LESS often than with correct inputs. All sessions share the defect, so comparisons between controllers/sessions are consistent; predictive/hybrid ran with a slightly handicapped predictor (effect on stall time not measured). Fixed in xapp_lite_multi.py and e2_controller.py (partial lines buffered); the original e6_tools/xapp_lite.py is left unchanged | Needs the ML side's decision whether to re-run predictive/hybrid sessions |
| 26 Nov 14:40 | User decision: re-run predictive and hybrid with the FIXED log reader in every session that used the faulty reader (same seeds/protocol), keep the old runs labelled *_oldreader, recompute all tables old vs new. Inventory: xapp_lite.py (original) drove single-UE steady s1-2 (15 Nov), s3-4 (cap 24), steady hybrid s1-4, cross traffic s1-2 (cap 24), s3-6 and hybrid s1-2 (conference); e2_controller.py (same follower) drove all E2 runs; xapp_lite_multi.py (same follower) was used only for the demo and latency replays (no study data); E7 used no live predictor. bufrule is ALSO affected (its buffer alarm comes from the same predictor process) - re-run as an extra if time allows | - |
| 26 Nov 14:42 | Fixed kit e6_tools_fix/ = conference kit + xapp_lite.py follower fix only (diff FINAL/fixreader_xapp_lite_diff.txt; unit test: a line written in 2 parts is yielded once, complete). Chain e6_tools_fix/fix_sessions.sh started detached: A1 steady s1-4 x {predictive, hybrid}; A2 cross s1-6 x {predictive, hybrid}; B E2 s1-5 x {predictive, hybrid} with the fixed e2_controller (runs_fixreader/); C extra bufrule; D fix_compare.py -> FINAL/FIXREADER_RESULTS.md + FINAL_fixreader.zip. First check: 0 NaN in 200 live predictions (old reader ~5 %) | Old runs kept in place; copies labelled *_oldreader |
| 26 Nov 20:12 | Fixed-reader re-runs complete (A1 steady 8 runs, A2 cross 12, B E2 10, C bufrule extra 10; all valid; 0 % NaN live inputs; E2 10/10 runs with every command acked). Results in FINAL/FIXREADER_RESULTS.md (old vs new side by side, per seed) and FINAL/FINAL_fixreader.zip: all predictor-driven controllers improved; predictive vs static16 under changing capacity now separated (0.46 % [0.18, 0.80] vs 5.75 % [2.77, 9.24]); E2 predictive vs reactive still overlapping; stack and RIC stopped | Use the 'new' rows for the paper |
| 26 Nov 22:45 | Same-session baseline control (reviewer/friend request): re-run the NON-predictor controllers in the fixed-reader setup, same seeds and protocol - steady s1-2 {none, reactive}, cross s1-3 {static16, reactive}, E2 s1-2 {none, static, reactive} (original Latin-square order positions). Rule fixed BEFORE the runs (control_check.py): stable if old and new 95 % block-bootstrap CIs on the same seeds overlap for the primary metric (stall % / victim starvation %) AND goodput (cell goodput for E2); conservative (both metrics). If a table is not stable, its remaining baseline seeds are re-run (steady s3-4, cross s4-6, E2 s3-5) into *_control_ext so every controller in that table comes from the new session. Chain e6_tools_fix/control_sessions.sh (reuses the fix_sessions.sh helpers); results by fix_compare_v2.py (v1 report kept as FIXREADER_RESULTS_v1.md); E2 extension in a separate folder so the collector's retry step cannot duplicate earlier runs | Checks whether the old-vs-new gains could be session drift |
| 26 Nov 23:55 | Control results so far: steady stable (none 50.6 vs 49.1 %, reactive 11.3 vs 10.9 %); cross stable BY THE RULE (CIs overlap) but static16 seed 1 did not reproduce (old 17.62 % stall, new 0.70 %; seeds 2-3: 0.00/0.00, 5.08/4.44). Because the headline predictive-vs-static16 comparison leans on that seed, cross seeds 4-6 {static16, reactive} are ALSO re-run in the new session (cross_ext_after.sh, starts only after control_sessions.sh has finished) so the whole changing-capacity table comes from comparable sessions. Deviation from the pre-set rule in the safe direction (more data); both verdicts reported | Safest option; avoids an over-claim |
| 27 Nov 02:10 | Same-session control done: all baselines stable by the pre-set rule (steady, cross, E2). static16 cross re-run on all 6 seeds (seed 1 had not reproduced): new 2.37 % [0.60, 4.61] vs old 5.75 %. Because overlapping CIs do not decide a comparison, direct A-B differences computed (fix_diffs.py, block bootstrap unpaired and paired by seed, new session only): predictive vs static16 -1.91 stall points [-4.30, -0.10], goodput -1.31 Mbit/s; hybrid vs static16 -2.06 [-4.36, -0.27]; E2 hybrid vs reactive -3.09 [-3.96, -2.20], predictive vs reactive n.s. Earlier headline (0.46 vs 5.75 %) over-stated the gap - corrected in FIXREADER_RESULTS.md and DONE_FINAL.txt | Honest reporting; no over-claim |
## Hardware and VM (for the report)

Testbed VM: VMware (full virtualization), 8 vCPUs (1 socket x 8 cores, 1 thread per core), 8 GB RAM configured (7894 MiB visible), 2 GB swap, 78 GB disk; host CPU 13th Gen Intel Core i7-13620H (hybrid: 6 performance + 4 efficiency cores, 16 threads), laptop. The VMware .vmx settings are on the host and not visible from the guest; the values above are what the guest sees. Collected 25 Nov 2026 while a single-UE session was running (free -m therefore shows the stack's memory use).

```
$ lscpu | head -20
Architecture:                            x86_64
CPU op-mode(s):                          32-bit, 64-bit
Address sizes:                           45 bits physical, 48 bits virtual
Byte Order:                              Little Endian
CPU(s):                                  8
On-line CPU(s) list:                     0-7
Vendor ID:                               GenuineIntel
Model name:                              13th Gen Intel(R) Core(TM) i7-13620H
CPU family:                              6
Model:                                   186
Thread(s) per core:                      1
Core(s) per socket:                      8
Socket(s):                               1
Stepping:                                2
BogoMIPS:                                5836.79
Flags:                                   fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ss ht syscall nx pdpe1gb rdtscp lm constant_tsc arch_perfmon rep_good nopl xtopology tsc_reliable nonstop_tsc cpuid tsc_known_freq pni pclmulqdq ssse3 fma cx16 pcid sse4_1 sse4_2 x2apic movbe popcnt aes xsave avx f16c rdrand hypervisor lahf_lm abm 3dnowprefetch pti ssbd ibrs ibpb stibp fsgsbase tsc_adjust bmi1 avx2 smep bmi2 erms invpcid rdseed adx smap clflushopt clwb sha_ni xsaveopt xsavec xgetbv1 xsaves avx_vnni arat umip gfni vaes vpclmulqdq rdpid movdiri movdir64b fsrm md_clear serialize flush_l1d arch_capabilities
Hypervisor vendor:                       VMware
Virtualization type:                     full
L1d cache:                               384 KiB (8 instances)
L1i cache:                               256 KiB (8 instances)

$ lsb_release -a
Distributor ID:	Ubuntu
Description:	Ubuntu 22.04.5 LTS
Release:	22.04
Codename:	jammy

$ nproc
8

$ free -m
               total        used        free      shared  buff/cache   available
Mem:            7894        5430         236          48        2227        2104
Swap:           2047         824        1223

$ hypervisor / VM view from the guest
vmware
VMware Virtual Platform
vCPUs (guest): 8, sockets x cores: 1 x 8
RAM (guest): 7894 MiB visible (8 GB configured)
```


## Trial results (Phase 1)

- Trial 1 (19:21, VM degraded): one report every 2.6 s instead of 0.5 s; invalid, kept in `multi_ue/e7/trial/` as evidence only.
- Trial 2 (19:55, healthy, 2 UEs, seed 1, victim UE1 at 64 %): report period 0.500 s; RNTI mapping corr 1.00, gNB/UE bytes 1.03-1.04;
  0 gaps, 0 missing rows; uncontended median ratio 0.998 / 1.000; victim never starved (fair share), aggressor starved 24 % of bins, 3 onset events.
- Trial 3 (21:00, 3 UEs, SD2, seed 1): all checks pass, but the emulation was CPU-bound (0.47x), which made the cell slower than assumed; superseded.
- Trial 4 (21:10, 3 UEs, SD3, seed 1, victim 64 %): rows/gaps/uncontended/mapping PASS; victim min ratio 0.509 (fair share), no victim starvation.
- Trial 5 (21:18, 3 UEs, SD3, seed 2, victim 88.7 %): ALL PASS; victim < 0.5 in 99.5 % of aggressor-HIGH bins. Details: FINAL/trial_check.md.

## Phase 2: E7 collection
- First start 21:24 with UL streams: aborted 21:46 (see decision table; kept in runs_ul1_aborted/).
- Restarted 21:46 (detached, `multi_ue/e7/runs/session.log`): 3 UEs, SD3, capacity 9.33 Mbps wall, NO UL stream, seeds 1-10, 10 min each,
  victim rotates UE1/UE2/UE3.

## Overnight pipeline results

### Step log (FINAL/overnight.log)

```
[2026-11-24 21:46:39] STEP A_wait_e7 START
[2026-11-24 23:40:44] STEP A_wait_e7 END rc=0 (6845 s)
[2026-11-24 23:40:44] STEP B_validate_retry START
[2026-11-24 23:40:58] STEP B_validate_retry END rc=0 (14 s)
[2026-11-24 23:40:58] STEP C_convert_check START
[2026-11-24 23:41:13] STEP C_convert_check END rc=0 (15 s)
[2026-11-24 23:41:13] STEP D_single_ue_setup START
[2026-11-24 23:43:11] STEP D_single_ue_setup END rc=0 (118 s)
[2026-11-24 23:43:11] STEP E1_cross_traffic START
[2026-11-25 00:36:52] STEP E1_cross_traffic END rc=0 (3221 s)
[2026-11-25 00:36:52] STEP E2_closed_loop_s34 START
```

### E7 collection: every attempt

| run | seed | victim | victim % | status | restarts before | emulation speed | swap growth (MB) | peak used (MB) | starved bins / onset events per UE |
|---|---|---|---|---|---|---|---|---|---|
| e7_20261124_215048_s1_v1 | 1 | UE1 | 64.0 | ok | 1 | 0.333 (0.333-0.334) | -1 | 6124 | UE1(v) 0/0; UE2(a) 368/10; UE3(a) 385/10 |
| e7_20261124_220200_s2_v2 | 2 | UE2 | 88.7 | ok | 0 | 0.333 (0.333-0.334) | -2 | 6089 | UE1(a) 376/10; UE2(v) 767/3; UE3(a) 379/12 |
| e7_20261124_221254_s3_v3 | 3 | UE3 | 67.1 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6067 | UE1(a) 345/11; UE2(a) 411/11; UE3(v) 717/7 |
| e7_20261124_222346_s4_v1 | 4 | UE1 | 67.1 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6073 | UE1(v) 754/3; UE2(a) 393/11; UE3(a) 341/10 |
| e7_20261124_223437_s5_v2 | 5 | UE2 | 78.7 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6080 | UE1(a) 430/11; UE2(v) 793/5; UE3(a) 393/11 |
| e7_20261124_224600_s6_v3 | 6 | UE3 | 83.8 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6055 | UE1(a) 348/11; UE2(a) 338/10; UE3(v) 714/9 |
| e7_20261124_225651_s7_v1 | 7 | UE1 | 69.7 | ok | 0 | 0.333 (0.333-0.334) | -2 | 6067 | UE1(v) 707/7; UE2(a) 354/10; UE3(a) 346/10 |
| e7_20261124_230745_s8_v2 | 8 | UE2 | 66.8 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6078 | UE1(a) 394/10; UE2(v) 578/41; UE3(a) 373/11 |
| e7_20261124_231836_s9_v3 | 9 | UE3 | 73.9 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6078 | UE1(a) 396/10; UE2(a) 335/10; UE3(v) 755/4 |
| e7_20261124_232927_s10_v1 | 10 | UE1 | 77.1 | ok | 0 | 0.333 (0.333-0.334) | 0 | 6079 | UE1(v) 740/5; UE2(a) 377/10; UE3(a) 371/11 |

Attempts: 10, invalid/failed: 0, seeds with a valid run: 10/10.

### Attach (start_mue.sh, all of 24-25 Nov): 20/20 tries succeeded; first-try success 20/20 starts; median time to attach 6 s.

### Cross traffic at cap 16.2 = LIGHT-LOAD session (single UE, original script; not the planned cap-24 test)

| controller | runs | minutes | stall_time_pct | p95_delay_ms | median_delay_ms | loss_pct | goodput_mbps | demand_served_pct | starved_vs_demand_pct | backoffs | mean_rate_factor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| reactive | 2 | 12.32 | 7.71 | 255.01 | 9.09 | 0.0 | 14.28 | 72.28 | 13.46 | 64 | 0.83 |
| bufrule | 2 | 12.32 | 1.72 | 128.84 | 9.08 | 0.0 | 14.12 | 71.52 | 13.90 | 65 | 0.83 |
| predictive | 2 | 12.32 | 0.27 | 18.02 | 9.02 | 0.0 | 12.14 | 61.46 | 23.81 | 106 | 0.74 |
| static16 | 2 | 12.32 | 0.0 | 17.12 | 9.05 | 0.0 | 12.91 | 65.41 | 21.07 | 0 | 0.80 |

### Closed loop seeds 3-4 at cap 16.2: UNUSABLE (interrupted by a VM pause at 00:41, only cl_s3_none partially ran)

(missing: /home/oran/Desktop/oran-work/e6_tools_p3/closed_loop_cap16_INTERRUPTED_by_VM_pause/closed_loop_summary.csv)

### Cross traffic at cap 24 (single UE, original script)

| controller | runs | minutes | stall_time_pct | p95_delay_ms | median_delay_ms | loss_pct | goodput_mbps | demand_served_pct | starved_vs_demand_pct | backoffs | mean_rate_factor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| reactive | 2 | 12.32 | 14.74 | 361.03 | 10.08 | 0.0 | 15.86 | 54.23 | 31.79 | 118 | 0.69 |
| bufrule | 2 | 12.32 | 9.20 | 285.44 | 9.75 | 0.07 | 15.38 | 52.57 | 33.82 | 126 | 0.68 |
| predictive | 2 | 12.32 | 3.99 | 124.41 | 9.07 | 4.88 | 13.57 | 46.37 | 44.57 | 163 | 0.60 |
| static16 | 2 | 12.32 | 8.45 | 310.05 | 9.18 | 0.0 | 14.94 | 51.07 | 35.75 | 0 | 0.69 |

### Closed loop seeds 3-4 at cap 24 (single UE, original script)

| controller | runs | minutes | stall_time_pct | p95_delay_ms | median_delay_ms | loss_pct | goodput_mbps | demand_served_pct | starved_vs_demand_pct | backoffs | mean_rate_factor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| none | 2 | 13.58 | 47.35 | 1971.75 | 55.71 | 31.46 | 19.58 | 67.95 | 21.91 | 0 | 1.0 |
| reactive | 2 | 13.58 | 10.86 | 305.20 | 9.13 | 0.0 | 17.63 | 61.10 | 25.44 | 98 | 0.76 |
| bufrule | 2 | 13.58 | 4.39 | 184.55 | 9.11 | 0.0 | 17.47 | 60.57 | 26.47 | 101 | 0.76 |
| predictive | 2 | 13.58 | 0.67 | 40.08 | 9.06 | 0.0 | 15.66 | 54.33 | 33.28 | 130 | 0.70 |

### Closed loop seeds 1-4 pooled at cap 24 (1-2 from e6_tools/closed_loop, 3-4 from cap-24 re-run)

| controller | runs | minutes | stall_time_pct | p95_delay_ms | median_delay_ms | loss_pct | goodput_mbps | demand_served_pct | starved_vs_demand_pct | backoffs | mean_rate_factor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| none | 4 | 25.89 | 48.89 | 2013.19 | 133.02 | 31.44 | 19.75 | 68.01 | 20.97 | 0 | 1.0 |
| reactive | 4 | 25.9 | 11.05 | 302.89 | 9.37 | 0.01 | 17.36 | 59.77 | 26.96 | 201 | 0.75 |
| bufrule | 4 | 25.90 | 5.34 | 209.03 | 9.25 | 0.09 | 17.19 | 59.18 | 27.46 | 206 | 0.75 |
| predictive | 4 | 25.90 | 0.40 | 43.42 | 9.06 | 0.0 | 15.58 | 53.63 | 33.22 | 261 | 0.69 |

### Closed loop seeds 1-2 (original session, 15 Nov, cap 24)

| controller | runs | minutes | stall_time_pct | p95_delay_ms | median_delay_ms | loss_pct | goodput_mbps | demand_served_pct | starved_vs_demand_pct | backoffs | mean_rate_factor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| none | 2 | 12.31 | 50.59 | 2025.01 | 241.33 | 31.42 | 19.93 | 68.07 | 19.93 | 0 | 1.0 |
| reactive | 2 | 12.32 | 11.26 | 300.84 | 9.77 | 0.02 | 17.06 | 58.32 | 28.64 | 103 | 0.73 |
| bufrule | 2 | 12.32 | 6.40 | 233.05 | 9.51 | 0.20 | 16.88 | 57.68 | 28.54 | 105 | 0.73 |
| predictive | 2 | 12.32 | 0.10 | 48.87 | 9.06 | 0.0 | 15.48 | 52.87 | 33.14 | 131 | 0.68 |

### Phase 3 capacity decision

```
single-UE speed: 0.904x real time
burst probe 25.31 Mbps vs earlier 37.4 -> changed, cap 24 x 25.31/37.4 = 16.2
```

### Per-UE live predictor (xapp_lite_multi.py, replay)

```
xapp_lite_multi: model ../../e6_tools/testbed_live_stall_kpm (6 inputs), threshold 5pct = 0.0139; following runs/e7_20261124_220200_s2_v2/gnb.log
xapp_lite_multi: 2482 predictions over 3 RNTIs -> results/xapp_multi_replay.csv; inference latency ms: median 0.024, p99 0.080, max 1.074
```

