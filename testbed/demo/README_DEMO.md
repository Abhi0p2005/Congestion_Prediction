# Live demo: congestion prediction on the srsRAN testbed

One command, one browser tab. The demo writes only to `demo/live/` (an older `live/` is renamed `live_<time>/`) and to
`/tmp/demo_control`, `/tmp/congestion_alarm*`; it never touches collected experiment data. Do not run it while an
experiment is collecting (it restarts the RAN stack).

## Start
```bash
cd ~/Desktop/oran-work/demo
sudo ./demo.sh single      # ~1 min: core -> gNB -> UE, predictor, closed-loop sender, dashboard
#   or
sudo ./demo.sh multi       # ~2 min: core -> gNB -> 3 UEs -> broker (slow-down x3), per-UE predictor, victim/aggressor traffic
```
Open **http://localhost:8080** (Firefox on the VM). `./demo.sh status` shows what is running.

## What is on the screen (per UE)
- **Status line** (plain English): green "OK: no stall expected", amber "ALARM: the model expects a stall within ~1 s",
  red "STALL: packets are waiting > 200 ms".
- **Model probability p** (purple) against the **alarm threshold** (dashed amber, 0.0139 = 5 % false-alarm budget).
- **Sent vs received** (Mbit/s, last 60 s): grey dashed = what the application wants, blue = what is sent after control,
  green = what arrives.
- **Packet delay** with the **200 ms stall line**.
- **The 6 standard KPMs** the model reads (cell utilisation, DL CQI, UL SINR, DL/UL rate, UL error %), latest report.
- Header: mode, **controller buttons none / predictive** (single mode only), units note.

## What to point at
**Single UE (the closed loop, real time):**
1. Start with controller **none**. The traffic schedule ramps up every ~30-60 s; when it goes past the cell's capacity the
   delay climbs above 200 ms (red STALL) and received < sent.
2. Note p rising above the threshold (amber ALARM) about 1 s BEFORE the delay crosses 200 ms: that is the prediction.
3. Click **predictive**. Now each alarm halves the sending rate (rate factor shown next to the controller); sent drops
   just before the queue builds, the delay stays low, stalls (almost) disappear. Click **none** again to compare.
   (Measured on this testbed: stall time 50.6 % none vs 0.1 % predictive vs 11.3 % reacting after the stall.)

**Multi-UE (3 UEs on one cell, slow-down x3, monitoring only):**
1. UE1 is the **victim** (steady demand, 80 % of the cell), UE2/UE3 are **aggressors** (bursts). When the aggressors burst,
   the scheduler gives every UE ~1/3 of the cell, so the victim's received rate falls below half of what it wants:
   it is starved by contention while its own KPMs still move.
2. The predictor runs one 10-report window per UE with the **E7 model** (`multi_ue/e7/e7_live_starvation_buf`): trained on
   the multi-UE data, inputs = the 6 standard KPMs + the gNB DL buffer occupancy (from the gNB metrics; not a 3GPP KPM).
   Leave-one-run-out on E7: PR-AUC 0.62 (6 KPMs alone: 0.15), ~86 % of starvation onsets caught at a 5 % false-alarm
   budget, warning ~1.2 s ahead (radio time). Point at the amber ALARM on an aggressor or the victim shortly before its
   received rate drops below half of its demand. Monitoring only: no controller acts in this mode.
3. Rates in the KPM panel are per radio second (3x the wall-clock rates in the traffic chart).

## Stop
```bash
sudo ./demo.sh stop        # traffic, predictor, dashboard and the RAN stack
```

## Troubleshooting
| symptom | fix |
|---|---|
| "Waiting for the first predictions" for > 30 s | the predictor needs 10 gNB reports; check `live/xapp.log` and that `/tmp/gnb.log` grows (`tail -f /tmp/gnb.log`) |
| stack does not come up | see `live/testbed_start.log`; `docker ps` (core healthy?); run the clock health check in the release README; power-cycle the VM after a host sleep |
| dashboard not reachable | `live/dashboard.log`; port 8080 busy -> `python3 dashboard.py --port 8090 --live live` |
| multi: one UE missing / pingable=0 | srsUE RLC fault after heavy overload -> `sudo ./demo.sh multi` again |
| delay values huge (seconds) | the queue is full; that is the stall the demo is about. With **predictive** (single) it drains within seconds |
| controller buttons do nothing | single mode only; check `cat /tmp/demo_control` and `live/sender.log` ("controller none -> predictive") |

Files: `demo.sh` (start/stop), `dashboard.py` (standard library HTTP server + inline SVG page), `demo_sender.py` (the
original `udp_load.py` sender with a live controller switch), `live/` (logs of the current demo).
