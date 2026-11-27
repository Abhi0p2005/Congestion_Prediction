# Testbed: srsRAN O-RAN stack, experiments and live predictors

Everything here ran on one Ubuntu VM. **This folder mirrors the working directory `~/Desktop/oran-work/` of user `oran`**:
copy its contents there (or adapt the paths at the top of the scripts; 32 files contain `/home/oran/...`). srsRAN is
expected in `~/srsRAN_Project/` and `~/srsRAN_4G/`, the near-RT RIC in `~/oran-sc-ric/`. Result folders are written
next to the scripts; the measured data is in the separate dataset repository (see the top-level README).

## Versions used

| component | version |
|---|---|
| OS | Ubuntu 22.04.5 LTS, kernel 6.8.0-149-generic, VMware, 8 vCPU, 8 GB RAM; host Intel Core i7-13620H laptop |
| gNB | srsRAN Project, commit `d2f4b70dda` (tag release_25_10), ZMQ radio |
| UE | srsRAN 4G srsUE, commit `eea87b1d8` (tag release_23_11; binary reports 23.4.0), 5G SA |
| Cell | NR band 3 FDD, 10 MHz, 15 kHz SCS (52 PRB), DL ARFCN 368500, 11.52 MHz sample rate |
| Core | Open5GS v2.7.0 in Docker (`srsRAN_Project/docker`, `docker compose up -d 5gc`, image `docker-5gc`), Docker 29.9.1, Compose v5.6.0 |
| near-RT RIC | O-RAN SC `oran-sc-ric` commit `621ade2` (i-release): e2term 6.0.4, e2mgr 6.0.4, submgr 0.10.1, appmgr 0.5.7, dbaas 0.6.4, rtmgr_sim, python_xapp_runner |
| Broker | GNU Radio 3.10.1.1 (`gnuradio.zeromq`), `multi_ue_broker.py` (official multi-UE flowgraph, headless, with throttle); libzmq 4.3.4 |
| Python | 3.10.12, numpy 1.26.4, pandas 2.3.3, onnxruntime 1.23.2; analysis and export: scikit-learn 1.5.2, skl2onnx 1.17.0, onnx 1.16.2, onnxconverter-common 1.14.0, joblib 1.4.2, threadpoolctl 3.5.0 |
| Traffic | `udp_load.py` (in each kit), iperf3 3.9 (TCP CUBIC / BBR context) |

## Layout

```
restart_testbed.sh, gnb_single.yaml, ue1_direct.conf   single UE, direct ZMQ, real time (core -> gNB -> UE in netns ue1)
multi_ue_broker.py      ZMQ broker: gNB <-> N UEs, throttle = slow-down factor
configs/multi_ue/       gnb_multi_ue.yaml, ue1..3_zmq.conf (logs at warning, pcaps off), gnb_2ue_debug.yaml
configs/multi_ue_baseline/  the same before the memory cuts (UE logs info, e2ap pcap on)
configs/multi_ue_e2/    multi-UE configs with the DU E2 agent on (start the RIC BEFORE the gNB)
configs/core/           subscriber_db.csv (3 test subscribers; public lab test keys, not real SIMs)
configs/system/         99-unmanaged-docker.conf (NetworkManager must not manage the docker bridge)
multi_ue/               start_mue.sh (core + routes + attach with retry), traffic_test.sh, mem_log.sh, timescale.py, ...
multi_ue/e7/            E7 collection (run_e7.sh), converter, checks, labels, analysis, per-UE live predictor
                        (xapp_lite_multi.py), model packages e7_live_starvation_buf/ and e2_victim_model/
e6_tools/               ORIGINAL closed-loop kit from the ML side (udp_load.py, xapp_lite.py, run_e6.sh,
                        run_closed_loop.sh, run_cross_traffic.sh, run_static_cap.sh, ONNX packages + model cards).
                        Kept as used on 15 Nov; its xapp_lite.py has the partial-line bug (known issue 11).
e6_tools_cap24/         the same kit as used for the cap-24 re-runs (seeds 3-4 steady, seeds 1-2 cross traffic)
e6_tools_conf/          conference kit = original kit + 'hybrid' controller + controller list + predictor kill fix
                        + run_tcp_context.sh, conf_analysis.py (block-bootstrap CIs), conf_report.py
e6_tools_fix/           RECOMMENDED single-UE kit: conference kit + fixed log reader in xapp_lite.py, plus the
                        re-run and control orchestration (fix_sessions.sh, control_sessions.sh, cross_ext_after.sh)
                        and analysis (fix_compare_v2.py, control_check.py, fix_diffs.py)
e2_kit/                 multi-UE E2 experiment: e2_controller.py (host, one predictor, fixed reader), e2_collect*.sh,
                        e2_analysis.py, udp_load.py (+ onoff victim mode + low-rate fix)
oran-sc-ric_xapp/       e2_actuator.py: the xApp (copy into ~/oran-sc-ric/xApps/python/)
demo/                   demo.sh single|multi|stop + dashboard.py (http://localhost:8080) + demo_sender.py
```

## Setup from a fresh Ubuntu 22.04 VM

1. Build srsRAN Project at `d2f4b70dda` and srsRAN 4G at `eea87b1d8` with ZMQ support (official build guides,
   `cmake .. -DENABLE_ZEROMQ=ON`). Install `libzmq3-dev`, GNU Radio 3.10 (`gnuradio`), docker + compose, iperf3, tmux.
2. Core: `cd ~/srsRAN_Project/docker && docker compose up -d 5gc`; put `configs/core/subscriber_db.csv` in
   `srsRAN_Project/docker/open5gs/` before the first start (IMSI 001010123456780-782, IPs 10.45.1.2-4).
3. `sudo cp configs/system/99-unmanaged-docker.conf /etc/NetworkManager/conf.d/ && sudo systemctl reload NetworkManager`.
4. Passwordless sudo for the lab user (scripts run gNB/UE/netns as root).
5. near-RT RIC: clone `oran-sc-ric` at `621ade2`, copy `oran-sc-ric_xapp/e2_actuator.py` to `~/oran-sc-ric/xApps/python/`.
6. VM hygiene (important, see known issues): host on AC power / best performance, host sleep and VMware "suspend on host
   sleep" disabled, GNOME auto-suspend off, `systemctl --user mask tracker-miner-fs-3 tracker-extract-3`, no browser
   open during runs. Health check: `python3 -c "import time;n=200000;t=time.perf_counter();[time.time() for _ in range(n)];print((time.perf_counter()-t)/n*1e6,'us')"` must print < 0.3 us.
7. `pip install onnxruntime numpy pandas`; scikit-learn for the analysis (`pip install --target <dir> scikit-learn==1.5.2
   joblib threadpoolctl --no-deps` keeps the system numpy untouched; run with `PYTHONPATH=<dir>`).

## Reproduce

**Single UE (E6 data collection, closed loop):**
```bash
sudo bash restart_testbed.sh                            # core -> gNB -> UE (netns ue1, 10.45.1.2), routes, pings
cd e6_tools_fix
sudo ./run_e6.sh capacity                               # burst probe (overestimates sustained capacity; ~24 Mbps sustained)
sudo ./run_e6.sh runs 24 7 7                            # E6 collection (7 runs x 7 min)
python3 e6_to_canonical.py --runs-dir e6_runs --gnb-log /tmp/gnb.log --out canonical
sudo ./run_closed_loop.sh 24 6 "1 2 3 4" "none reactive bufrule predictive hybrid"      # steady cell
sudo ./run_cross_traffic.sh 24 6 "1 2 3 4 5 6" "static16 reactive bufrule predictive hybrid"   # changing capacity
sudo ./run_static_cap.sh 24 6 "14 16 18" "1 2"          # fixed-limit baselines
sudo ./run_tcp_context.sh                               # TCP CUBIC vs BBR under the same bursts
```
Each script writes a fixed folder (`closed_loop/`, `cross_traffic/`, ...) and REWRITES its manifest: move the old folder
first. The exact re-run and control sessions of the paper are `fix_sessions.sh`, `control_sessions.sh` and
`cross_ext_after.sh` (run detached as root, they log every step and check the VM clock before each session).

**Multi-UE (E7 dataset):**
```bash
cd multi_ue
sudo SLOW_DOWN=3 ./start_mue.sh 3          # core + 3 netns + gNB + 3 UEs + broker (last); retries attach up to 3x
sudo ./traffic_test.sh 3 4 2 flood          # capacity: sum of received rates under overload (3 UEs, SD3: 9.33 Mbps wall)
python3 timescale.py /tmp/gnb.log           # emulation speed must be exactly 1/SD (0.333x) under load
cd e7 && sudo OUT=$PWD/runs SLOW_DOWN=3 UL_MBPS=0 ./run_e7.sh 3 "1 2 3 4 5 6 7 8 9 10" 10 9.33
python3 e7_to_canonical.py --runs-dir runs --out canonical
python3 e7_validate.py --runs-dir runs --canon canonical --expect-seeds "1 2 3 4 5 6 7 8 9 10" --n-ues 3
python3 e7_check.py --runs-dir runs --canon canonical --md e7_check.md --labels-csv results/labels_per_run.csv
PYTHONPATH=<sklearn dir> python3 e7_analysis.py --canon canonical --out results      # stack stopped
python3 e7_report.py --results results --labels results/labels_per_run.csv --manifest runs/manifest.csv --md E7_RESULTS.md
```
Design: 1 victim (steady demand Random(seed) in 60-90 % of capacity) + 2 aggressors (ramped, LOW 10-30 % / HIGH 80-200 %),
victim rotated UE1/UE2/UE3; label = delivered/offered < 0.5, 2-bin hysteresis, onset 4 bins (1 s radio) ahead.

**E2 / RAN-side control (multi-UE):** with `e2_actuator.py` installed in the RIC, `cd e2_kit && sudo ./e2_collect.sh`
(starts the RIC in dependency order, then 3 UEs with `configs/multi_ue_e2`, checks 3/3 E2 acks per run; controllers
none/static/reactive/predictive/hybrid; action = E2SM-RC Style 2 Action 6 "Slice-level PRB quota" capping the aggressors
to 20 % PRBs per grant, released after 12 reports without a trigger), then `python3 e2_analysis.py`.
`e2_collect_resume_v2.sh` re-runs selected `seed:controller:position` pairs (`PAIRS=...`, `OUT=...`).

**Demo:** `cd demo && sudo ./demo.sh single` (or `multi`), open http://localhost:8080, `sudo ./demo.sh stop`.

## Known issues (all observed; workarounds in the scripts)

1. **srsUE RLC AM crash under UL load (multi-UE):** srsUE segfaults in
   `rlc_am_nr_tx::build_retx_pdu_without_segmentation` (UL RLC AM retransmission) when UEs send UL data through the broker
   (UL BLER there is 33-50 % vs ~1 % without broker). One crashed UE freezes the whole lockstep emulation. E7 runs without
   UL data streams (`UL_MBPS=0`); UL KPMs are still filled by RLC status/BSR traffic. Under very heavy DL overload srsUE may
   also log "Current SO larger than SO_start + segment_length" (DL RLC AM) and the user plane can die: `start_mue.sh status`
   shows pingable=0 -> restart (run_e7.sh does this automatically before each run; e7_validate.py flags zero-delivery outages).
2. **Sender rate quirk:** `udp_load.py` caps its burst credit at 10 ms of the current rate, so any rate below 0.96 Mbit/s
   (one 1200-B packet per 10 ms) sends nothing. Affects E7 aggressor LOW phases drawn at 10.0-10.3 % of 9.33 Mbps; those
   bins have offered = 0, are dropped and appear as gaps (never as starvation). Fixed in `e2_kit/udp_load.py`.
3. **Slow-down factor (SD):** the broker throttles the emulation to 1/SD of real time. Use the lowest SD at which the speed
   stays exactly 1/SD under load (`timescale.py`): 2 UEs SD2 (0.500x), 3 UEs SD3 (0.333x; SD2 was CPU-bound at 0.47x).
   gNB rates (dl/ul_mbps) are per RADIO second = SD x wall-clock rates; traffic tools work in wall clock.
4. **Host sleep / VM pause degrades the VM clock:** after the host slept (or VMware suspended the VM) clock reads took
   4-11 us and syscalls 5 us (normal 0.05-0.3 / 0.2-0.8 us); the multi-UE stack then ran at 0.13x instead of 0.50x. Only a
   full VM power-off/on fixed it. The health check above detects it. A pause during a run also breaks the core sessions
   (AMF releases the gNB/UE contexts) -> restart the stack.
5. **NetworkManager strips the docker bridge after a resume** (10.53.1.1 removed, veth detached): install
   `configs/system/99-unmanaged-docker.conf`; `start_mue.sh` re-adds the address / restarts the core container if needed.
6. Intermittent multi-UE attach failure (~1 of 20 starts): gNB "ra-ContentionResolutionTimer (64ms) expired before ConRes
   CE was scheduled" (timer hard-coded in this srsRAN build) -> `start_mue.sh` retries automatically (attach_log.csv).
7. Memory: gNB pre-allocates a 2 GiB `buffer_pool` (only memory options: `buffer_pool: nof_segments / segment_size`),
   srsUE ~780 MB each; 3 UEs fit in 8 GB only with UE logs at warning, pcaps off, tracker masked and no browser open.
8. The single-UE burst probe (`run_e6.sh capacity`) reported 37.4 Mbps on 15 Nov and 25.3 Mbps on 24 Nov while the
   sustained capacity stayed ~24-25 Mbps: do not scale experiment capacities from the probe alone.
9. Proportional-fair scheduling (srsRAN default QoS-aware PF): with N backlogged UEs each gets ~1/N of the cell, so a
   victim is starved (ratio < 0.5) only if its demand exceeds 2/N of capacity (2 UEs: > 100 %, 3 UEs: > 67 %).
10. **RIC start order and e2mgr race:** start the RIC before the gNB (otherwise the gNB's E2 agent fails at bring-up).
    On a cold boot ric_e2mgr can exit ("dial tcp 10.0.2.12:6379: connection refused") because it starts before redis
    (dbaas): start dbaas first, wait for port 6379, then the rest; check that RIC control requests are acknowledged
    (RIC_CONTROL_ACK), not only that SCTP to e2term is up. `e2_collect_resume_v2.sh` does all of this.
11. **Partially written log lines (fixed 26 Nov):** the gNB-log follower of the original xapp_lite.py could read a
    metrics line before it was complete -> NaN inputs in ~5 % of live predictions and ~5 % different alarm decisions.
    Fixed in `e6_tools_fix/xapp_lite.py`, `e2_kit/e2_controller.py` and `multi_ue/e7/xapp_lite_multi.py`; every affected
    session was re-run (results/FIXREADER_RESULTS.md). `e6_tools/`, `e6_tools_cap24/` and `e6_tools_conf/` keep the
    original reader for the record: use `e6_tools_fix/`.
12. **Stopping background senders:** bash starts background jobs of a non-interactive script with SIGINT ignored, so
    `pkill -INT` does not stop udp_load.py; use SIGTERM. Also: `pkill -f <pattern>` matches any command line containing
    the pattern, including your own shell - use bracket patterns (`udp_loa[d].py`).
13. **CSV header race:** a reader that opens a growing udp_load CSV before its header is flushed must not accept an
    empty header (fixed in e2_controller.py).
14. **Session-to-session variation of single runs:** baselines re-run in a later session were stable overall, but one
    run (static16, cross traffic, seed 1) gave 17.6 % stall before and 0.7 % after. Compare controllers within one
    session where possible (control_sessions.sh, fix_diffs.py).
