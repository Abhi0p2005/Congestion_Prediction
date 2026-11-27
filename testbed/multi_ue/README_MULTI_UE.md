# Multi-UE srsRAN testbed (2-3 srsUEs on one gNB over ZeroMQ)

Single-UE files in `~/Desktop/oran-work` (gnb_single.yaml, ue1_direct.conf, restart_testbed.sh, e6_tools/) are NOT used or changed.

## Topology
```
Open5GS (docker, 10.53.1.2) -- gNB (srsRAN Project d2f4b70dda, ZMQ) -- multi_ue_broker.py (GNU Radio, throttle) -- srsUE #1 (netns ue1, 10.45.1.2)
                                                                                                             |- srsUE #2 (netns ue2, 10.45.1.3)
                                                                                                             '- srsUE #3 (netns ue3, 10.45.1.4)
```
Ports (127.0.0.1): gNB TX 2000 / RX 2001; UE i RX 2000+100i (broker binds), TX 2001+100i (UE binds).

## Start / stop
```bash
cd ~/Desktop/oran-work/multi_ue
sudo SLOW_DOWN=3 ./start_mue.sh 3     # or: sudo SLOW_DOWN=2 ./start_mue.sh 2
sudo ./start_mue.sh status            # core / gNB / UEs / ping
sudo ./start_mue.sh stop              # RAN side only; the core container keeps running
```
`start_mue.sh` is non-interactive and survives a reboot (verified 24 Nov after a VM power cycle):
1. starts the Open5GS container if needed (`docker start`, else `docker compose up -d 5gc`), waits for "healthy";
   repairs the docker bridge (10.53.1.1) if NetworkManager stripped it;
2. creates the netns ue1..ueN and the host route 10.45.0.0/16 via 10.53.1.2;
3. gNB -> all UEs -> broker LAST (official order), each in tmux session `ran` (read with `sudo tmux capture-pane -p -t ran:gnb`);
   UEs use distinct RACH preambles (8/24/40, srsUE `UE_PREAMBLE_INDEX`);
4. waits for every UE's PDU session; if any UE fails within 90 s, restarts gNB/UEs/broker (MAX_TRIES=3);
5. default route in each netns, host<->UE pings, one gNB metrics line per RNTI.
Every try is saved in `attempts/<time>_<N>ue_sd<SD>/tryK/` and logged in `attempts/attach_log.csv`.

## SLOW_DOWN (broker throttle) and capacity
The emulation runs SLOW_DOWN x slower than real time, so the gNB reports every SD x 0.25 s wall clock and reports rates
per RADIO second (= SD x the wall-clock rate). Measured (8 vCPU VM, host on AC / best performance):

| setting | emulation speed | capacity (wall) | capacity (radio) |
|---|---|---|---|
| 2 UEs, SD2 | 0.500x, CV 0.01 | 14.0 Mbps (7.0 / 7.0) | 28.0 Mbps |
| 2 UEs, SD1 | 0.55x, CPU-bound, unstable | - | - |
| 3 UEs, SD2 | 0.50x idle/flood, but 0.47x (CV 0.08) with UL streams: CPU-bound | 14.06 Mbps | 28.1 Mbps |
| 3 UEs, SD3 (E7) | 0.333x, CV 0.00 | 9.33 Mbps (3 x 3.11) | 28.0 Mbps |

Use the lowest SD whose speed stays exactly 1/SD under load (`python3 timescale.py /tmp/gnb.log`).
The scheduler (QoS-aware proportional fair, default) shares the cell equally between backlogged UEs.

## Memory (8 GB VM, no more possible)
- gNB RES ~2.5 GB: the `buffer_pool` (default `nof_segments 1048576 x segment_size 2048` = 2 GiB, pre-allocated).
  These two are the only memory options of this gNB build; not changed. srsUE ~780 MB each, no memory options.
- Cuts applied: UE logs `all_level = warning`, `all_hex_limit = 0`; all pcaps off (incl. `e2ap_enable`); tracker masked;
  Firefox closed during runs. Desktop session kept (no headless switch was needed).
- Peak with 3 UEs: ~6.9 GB used, >= 0.7 GB available; no swap growth from the stack itself.

| setting | peak used | min available | swap growth during traffic |
|---|---|---|---|
| 2 UEs SD2 (16 min at 110 %, Firefox open) | 6.30 GB | 1.27 GB | +16 MB |
| 3 UEs SD2 (30 min at 110 %) | 6.86 GB | 0.70 GB | 0 MB with the stack alone (+986 MB caused by an analysis job and Firefox) |
| 3 UEs SD3 (4-min trials) | 6.54 GB | 0.98 GB | 0-40 MB |

## Known problems
- Intermittent attach failure (1 of ~20 tries): gNB "ra-ContentionResolutionTimer (64ms) expired before ConRes CE was
  scheduled" -> fixed by the automatic retry. The 64 ms timer is hard-coded in this srsRAN build.
- UL quality through the broker is poor: UL BLER 33-50 % (single UE without broker: ~1 %). Affects ul_error_pct / ul_sinr.
- srsUE (23.04) segfaults in `rlc_am_nr_tx::build_retx_pdu_without_segmentation` (UL RLC AM retransmission) when UEs send
  UL data through the broker (high UL BLER). One crashed UE freezes the whole lockstep emulation. E7 therefore runs without
  UL data streams (UL_MBPS=0).
- Heavy overload (several hundred % of capacity) can trigger an srsUE RLC AM fault ("Current SO larger than SO_start +
  segment_length") that leaves the user plane dead; `start_mue.sh status` shows pingable=0 -> restart.
- After a host sleep/resume the VM can become ~4x slower (clock reads 4 us) -> power-cycle the VM.
- NetworkManager may strip the docker bridge after a resume -> /etc/NetworkManager/conf.d/99-unmanaged-docker.conf.

## Files
start_mue.sh, configs/ (gnb_multi_ue.yaml, ue1-3_zmq.conf, gnb_2ue_debug.yaml), configs_baseline/ (pre-cut copies),
../multi_ue_broker.py, traffic_test.sh, mem_log.sh, mem_summary.py, timescale.py, check_attempt.py, attempts/,
e7/ (run_e7.sh, e7_to_canonical.py, e7_check.py, e7_labels.py, e7_analysis.py, xapp_lite_multi.py).
