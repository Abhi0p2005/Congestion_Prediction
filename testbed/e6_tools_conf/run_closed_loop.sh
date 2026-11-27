#!/usr/bin/env bash
# Closed-loop experiment (single UE): does PREDICTING a stall 1 s ahead and backing off the sender beat
# (a) doing nothing, (b) reacting once a stall is already visible, (c) a simple buffer rule?
# All four controllers use the SAME back-off rule (halve the rate, recover slowly); only the trigger differs.
#
# Prerequisites: exactly the setup used for the E6 collections - core + gNB + UE attached, gNB metrics to /tmp/gnb.log
# (du_report_period 250), python3 with numpy + onnxruntime (pip install onnxruntime numpy).
#
# Usage:  sudo ./run_closed_loop.sh [cap_mbps=24] [minutes_per_run=6] [seeds="1 2"]
#   -> 4 controllers x 2 seeds x 6 min  = about 55 min. Same traffic schedule per seed for every controller.
# Send back: the whole closed_loop/ folder (it includes a copy of the gNB log for this window).
set -u
CAP=${1:-24}; MIN=${2:-6}; SEEDS=${3:-"1 2"}
CTLS=${4:-}                                    # ADDED 25 Nov: optional controller list (default: original order)
UE_NS=ue1; UE_IP=10.45.1.2; PORT=5201; GNB_LOG=/tmp/gnb.log
DIR=$(cd "$(dirname "$0")" && pwd); TOOL="python3 $DIR/udp_load.py"
OUT=$DIR/closed_loop; mkdir -p "$OUT"; ALARM=/tmp/congestion_alarm

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
python3 -c "import onnxruntime, numpy" 2>/dev/null || { echo "missing: pip install onnxruntime numpy"; exit 1; }
ip netns exec $UE_NS ip addr | grep -q "$UE_IP" || { echo "UE IP $UE_IP not in netns $UE_NS - is the UE attached?"; exit 1; }
[ -f "$GNB_LOG" ] || { echo "$GNB_LOG not found - is the gNB running with metrics logging?"; exit 1; }

# 1. live predictor (the "xApp"): follows the gNB log, writes the alarm file + a predictions CSV (dashboard feed)
rm -f $ALARM
(cd "$DIR" && exec python3 xapp_lite.py --gnb-log $GNB_LOG --pkg testbed_live_stall_kpm --alarm-file $ALARM \
      --out "$OUT/xapp_predictions.csv" > "$OUT/xapp_lite.log" 2>&1) & XPID=$!
trap 'kill $XPID 2>/dev/null' EXIT
echo "waiting for the predictor to see 10 gNB reports..."
for i in $(seq 1 40); do [ -f $ALARM ] && break; sleep 0.5; done
[ -f $ALARM ] || { echo "predictor produced nothing - check $OUT/xapp_lite.log and that $GNB_LOG is growing"; exit 1; }
echo "predictor live: $(cat $ALARM)"

echo "run,seed,control,cap_mbps,t_start_unix,t_end_unix,send_csv,recv_csv" > "$OUT/manifest.csv"
T_ALL0=$(date +%s.%N)
for s in $SEEDS; do
  # interleave the order so slow drift of the VM does not favour one controller
  if [ $((s % 2)) -eq 1 ]; then ORDER="none predictive reactive bufrule"; else ORDER="bufrule reactive predictive none"; fi
  [ -n "$CTLS" ] && { ORDER=$CTLS; [ $((s % 2)) -eq 0 ] && ORDER=$(echo $CTLS | tr ' ' '\n' | tac | tr '\n' ' '); }   # ADDED 25 Nov
  for c in $ORDER; do
    run="cl_s${s}_${c}"; echo "=== $run ($MIN min)"
    rm -f "$OUT/${run}_recv.csv"
    ip netns exec $UE_NS $TOOL recv --port $PORT --out "$OUT/${run}_recv.csv" > /dev/null 2>&1 & RPID=$!; sleep 1
    t0=$(date +%s.%N)
    $TOOL send --dst $UE_IP --port $PORT --cap "$CAP" --minutes "$MIN" --seed $s --control $c \
         --alarm-file $ALARM --recv-csv "$OUT/${run}_recv.csv" --out "$OUT/${run}_send.csv" | grep -v "^  phase"
    t1=$(date +%s.%N); sleep 1; kill $RPID 2>/dev/null
    echo "$run,$s,$c,$CAP,$t0,$t1,${run}_send.csv,${run}_recv.csv" >> "$OUT/manifest.csv"
    sleep 15                                   # let the cell drain between runs
  done
done
T_ALL1=$(date +%s.%N)
kill $XPID 2>/dev/null; sleep 1
# keep the gNB log for exactly this session (plus a margin)
python3 - "$GNB_LOG" "$OUT/gnb_closed_loop.log" "$T_ALL0" "$T_ALL1" <<'EOF'
import sys, datetime as dt
src, dst, t0, t1 = sys.argv[1], sys.argv[2], float(sys.argv[3]) - 120, float(sys.argv[4]) + 120
n = 0
with open(src, errors="replace") as f, open(dst, "w") as o:
    for line in f:
        try:
            t = dt.datetime.fromisoformat(line[:26]).replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            continue
        if t0 - 19800 <= t <= t1 + 19800:      # wide window: the log clock may be UTC or IST
            o.write(line); n += 1
print(f"kept {n} gNB log lines")
EOF
python3 "$DIR/closed_loop_analysis.py" "$OUT" || true
echo "done. Send back the whole folder: $OUT"
