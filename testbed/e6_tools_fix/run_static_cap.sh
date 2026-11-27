#!/usr/bin/env bash
# Fairness check for the closed-loop result: a FIXED speed limit (no prediction, no feedback) at several levels.
# Answers: "does predictive only win because it sends less?"  Same traffic schedules (seeds) as run_closed_loop.sh.
# Usage:  sudo ./run_static_cap.sh [cap_mbps=24] [minutes=6] ["14 16 18"] ["1 2"]      (6 runs, about 40 min)
# Send back: the whole static_cap/ folder.
set -u
CAP=${1:-24}; MIN=${2:-6}; LIMITS=${3:-"14 16 18"}; SEEDS=${4:-"1 2"}
UE_NS=ue1; UE_IP=10.45.1.2; PORT=5201
DIR=$(cd "$(dirname "$0")" && pwd); TOOL="python3 $DIR/udp_load.py"; OUT=$DIR/static_cap; mkdir -p "$OUT"
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
ip netns exec $UE_NS ip addr | grep -q "$UE_IP" || { echo "UE IP $UE_IP not in netns $UE_NS - is the UE attached?"; exit 1; }
echo "run,seed,control,static_mbps,cap_mbps,t_start_unix,t_end_unix,send_csv,recv_csv" > "$OUT/manifest.csv"
for s in $SEEDS; do for L in $LIMITS; do
  run="cl_s${s}_static${L}"; echo "=== $run ($MIN min, limit $L Mbps)"
  ip netns exec $UE_NS $TOOL recv --port $PORT --out "$OUT/${run}_recv.csv" > /dev/null 2>&1 & RPID=$!; sleep 1
  t0=$(date +%s.%N)
  $TOOL send --dst $UE_IP --port $PORT --cap "$CAP" --minutes "$MIN" --seed $s --control static --static-mbps $L \
       --out "$OUT/${run}_send.csv" | grep -v "^  phase"
  t1=$(date +%s.%N); sleep 1; kill $RPID 2>/dev/null
  echo "$run,$s,static,$L,$CAP,$t0,$t1,${run}_send.csv,${run}_recv.csv" >> "$OUT/manifest.csv"; sleep 15
done; done
python3 "$DIR/closed_loop_analysis.py" "$OUT" || true
echo "done. Send back the whole folder: $OUT"
