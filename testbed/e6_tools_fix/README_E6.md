# E6 data collection (single UE): step 1, traffic

## Why not plain iperf3?

- **One UE is "starved" only above about 2× capacity.** It counts as starved when it gets less than half of what it is
  offered, so the overload has to exceed roughly 2× capacity. The handoff's 120–150 % assumed several UEs sharing the cell.
- **A fixed-rate run gives only ONE onset**, at its start. So the rate has to alternate between LOW and HIGH many times
  per run, and **without gaps**: separate iperf3 runs leave a gap at every rate change, which is exactly where the onsets are.

`udp_load.py` does fixed-rate UDP like `iperf3 -u -b`, but changes rate without stopping the stream. It logs
bytes **sent** and **received** per 250 ms bin on the machine's clock (`bin_abs = floor(unix_time / 0.25)`), so the logs
line up with the gNB metrics.

**Tested here:** rates accurate to about 0.02 Mbps up to 60 Mbps. Behind a 20 Mbps bottleneck, capacity measured
20.0 Mbps, HIGH phases were starved 99 % of the time, LOW phases never, and there was one onset per HIGH phase.

## Steps

**0. Single-UE setup running** (core, gNB with metrics logging on, UE attached). Copy this folder to the VM.
Check the settings at the top of `run_e6.sh` (`UE_NS`, `UE_IP`). For the optional uplink stream, run `iperf3 -s` on the host.

**A. Measure capacity** (about 30 s):
```bash
sudo ./run_e6.sh capacity
# -> CAPACITY: median XX.X Mbps ... Use --cap XX.X
```

**B. Collect** 7 runs × about 8 minutes (about 55 minutes):
```bash
sudo ./run_e6.sh runs XX.X 7 7
```
Each run repeats **LOW (40–80 % of capacity, 10–40 s) → RAMP (linear increase over 8–20 s) → HIGH (120–300 %, 10–30 s)**,
with a different random order per run (seed = run number). Congestion builds up gradually, as in a real cell. Only ramps
that go past about 2× capacity starve the UE; the others just saturate the cell, so a busy cell is not automatically a
starved one. (Version 1 used instant jumps, which made onsets impossible to see coming.)

**C. Keep and send:**
- the whole `e6_runs/` folder: `*_send.csv`, `*_recv.csv`, `runs_manifest.csv`
- `/tmp/gnb.log` and the metrics JSON covering the same time

Step 2 (the converter to the canonical CSV) joins these by time.

## Sanity checks while it runs

- `tail -f e6_runs/*_recv.csv`: `rx_bytes` should rise in LOW phases and plateau near capacity in HIGH phases.
- If the UE detaches during HIGH phases, lower `--high` (e.g. `200 250`) and tell the ML side.

## Step 2: convert to the canonical CSV (ML / dataset team, or you)

```bash
python3 e6_to_canonical.py --runs-dir e6_runs --gnb-log /tmp/gnb.log --out canonical
```
- Writes one `srsran_<run>.csv` per run, in the column format of HANDOFF.md, plus `conversion_report.txt`.
- **It needs the gNB text log with metrics lines** (`enable_log: true`). The JSON recording is optional, because the
  text log also has the PRB counts that `cell_util` needs.
- **The time offset between the gNB log and the traffic logs (e.g. UTC vs IST) is found automatically** and printed,
  with a match score. Check that the score is ≥ 0.6.
- **Check that the report shows a gNB report rate of about 4 per second.** 1 per second means the cell ran slower than
  real time (e.g. through the multi-UE broker), and the data should not be used.

- **One bin = one gNB report.** If the VM runs a bit slower than real time (e.g. a report every 0.28 s), bytes offered and
  received are counted over each report's exact time span, so there are no gaps.

Tested here on synthetic runs, including reports every 0.281 s with IST timestamps: offset found (−5.5 h, match 0.99),
no spurious gaps, and one onset per HIGH phase.
