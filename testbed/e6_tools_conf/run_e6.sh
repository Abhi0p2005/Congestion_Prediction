#!/usr/bin/env bash
# E6 collection session (single UE): N runs of alternating LOW / HIGH downlink load.
# Prerequisites: core + gNB + UE attached (single-UE setup that already works), gNB metrics logging ON
# (your gnb config already has du_report_period: 250 and metrics to /tmp/gnb.log + JSON).
#
# Usage:  sudo ./run_e6.sh capacity                 # step A: measure capacity (about 30 s)
#         sudo ./run_e6.sh runs <cap_mbps> [n_runs] [minutes_per_run]   # step B, e.g. runs 32 7 7
set -u
UE_NS=ue1                 # UE network namespace
UE_IP=10.45.1.2           # UE IP (check: sudo ip netns exec ue1 ip addr show tun_srsue)
HOST_IP=10.53.1.1         # host side, for the optional uplink stream
UL_MBPS=2                 # constant light uplink so the UL KPMs are not empty (0 = off); needs: iperf3 -s on the host
PORT=5201
DIR=$(cd "$(dirname "$0")" && pwd); TOOL="python3 $DIR/udp_load.py"
OUT=$DIR/e6_runs; mkdir -p "$OUT"

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
ip netns exec $UE_NS ip addr | grep -q "$UE_IP" || { echo "UE IP $UE_IP not found in netns $UE_NS - is the UE attached? (edit UE_IP)"; exit 1; }
ping -c2 -W2 $UE_IP >/dev/null || echo "WARNING: cannot ping the UE from the host. With the docker core you may need:  sudo ip ro add 10.45.0.0/16 via 10.53.1.2"

start_recv() { ip netns exec $UE_NS $TOOL recv --port $PORT --out "$1" > /dev/null 2>&1 & echo $!; }

case "${1:-}" in
capacity)
  f=$OUT/capacity_recv.csv; rm -f "$f"; pid=$(start_recv "$f"); sleep 1
  (cd "$OUT" && $TOOL capacity --dst $UE_IP --port $PORT --rate 150 --seconds 25 --recv-csv "$f")
  kill $pid ;;
runs)
  CAP=${2:?capacity in Mbps}; N=${3:-7}; MIN=${4:-7}
  echo "run,seed,cap_mbps,t_start_unix,t_end_unix,send_csv,recv_csv" > "$OUT/runs_manifest.csv.tmp"
  [ -f "$OUT/runs_manifest.csv" ] && tail -n +2 "$OUT/runs_manifest.csv" >> "$OUT/runs_manifest.csv.tmp"
  mv "$OUT/runs_manifest.csv.tmp" "$OUT/runs_manifest.csv"
  for k in $(seq 1 "$N"); do
    run="run$(date +%Y%m%d_%H%M%S)_s$k"; echo "=== $run ($MIN min)"
    rpid=$(start_recv "$OUT/${run}_recv.csv"); sleep 1
    upid=""
    if [ "$UL_MBPS" != "0" ]; then
      ip netns exec $UE_NS iperf3 -c $HOST_IP -u -b ${UL_MBPS}M -t $(( MIN * 60 + 30 )) > "$OUT/${run}_ul.txt" 2>&1 & upid=$!
    fi
    t0=$(date +%s.%N)
    $TOOL send --dst $UE_IP --port $PORT --cap "$CAP" --minutes "$MIN" --seed $k --out "$OUT/${run}_send.csv" | grep -v "^  phase"
    t1=$(date +%s.%N); sleep 1
    kill $rpid 2>/dev/null; [ -n "$upid" ] && kill $upid 2>/dev/null
    echo "$run,$k,$CAP,$t0,$t1,${run}_send.csv,${run}_recv.csv" >> "$OUT/runs_manifest.csv"
    sleep 10      # let the cell drain between runs
  done
  echo "done: files in $OUT (keep /tmp/gnb.log and the metrics JSON from the same time window!)" ;;
*) sed -n 2,8p "$0" ;;
esac
