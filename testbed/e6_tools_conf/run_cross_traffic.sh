#!/usr/bin/env bash
# Changing-capacity test: the same closed-loop runs, but a second, UNCONTROLLED stream to the same UE switches on and off
# (6-10 Mbit/s bursts of 10-25 s, gaps of 15-30 s), so the capacity left for our stream keeps changing.
# A fixed limit cannot adapt to that; the controllers with feedback can. Same bursts for every controller of a seed.
#
# Prerequisites: exactly as for run_closed_loop.sh (UE attached, gNB metrics to /tmp/gnb.log, onnxruntime + numpy).
# Usage:  sudo ./run_cross_traffic.sh [cap_mbps=24] [minutes=6] [seeds="1 2"] [controllers="static16 predictive reactive bufrule"]
#   -> 4 controllers x 2 seeds x 6 min = about 55 min.
# Send back: the whole cross_traffic/ folder.
set -u
CAP=${1:-24}; MIN=${2:-6}; SEEDS=${3:-"1 2"}; CTLS=${4:-"static16 predictive reactive bufrule"}
UE_NS=ue1; UE_IP=10.45.1.2; PORT=5201; XPORT=5202; GNB_LOG=/tmp/gnb.log
DIR=$(cd "$(dirname "$0")" && pwd); TOOL="python3 $DIR/udp_load.py"
OUT=$DIR/cross_traffic; mkdir -p "$OUT"; ALARM=/tmp/congestion_alarm

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
python3 -c "import onnxruntime, numpy" 2>/dev/null || { echo "missing: pip install onnxruntime numpy"; exit 1; }
ip netns exec $UE_NS ip addr | grep -q "$UE_IP" || { echo "UE IP $UE_IP not in netns $UE_NS - is the UE attached?"; exit 1; }
[ -f "$GNB_LOG" ] || { echo "$GNB_LOG not found - is the gNB running with metrics logging?"; exit 1; }

rm -f $ALARM
(cd "$DIR" && exec python3 xapp_lite.py --gnb-log $GNB_LOG --pkg testbed_live_stall_kpm --alarm-file $ALARM \
      --out "$OUT/xapp_predictions.csv" > "$OUT/xapp_lite.log" 2>&1) & XPID=$!
trap 'kill $XPID 2>/dev/null' EXIT
echo "waiting for the predictor..."
for i in $(seq 1 40); do [ -f $ALARM ] && break; sleep 0.5; done
[ -f $ALARM ] || { echo "predictor produced nothing - check $OUT/xapp_lite.log"; exit 1; }

echo "run,seed,control,static_mbps,cap_mbps,t_start_unix,t_end_unix,send_csv,recv_csv,cross_csv,cross_recv_csv" > "$OUT/manifest.csv"
T_ALL0=$(date +%s.%N)
for s in $SEEDS; do
  ORDER=$CTLS; [ $((s % 2)) -eq 0 ] && ORDER=$(echo $CTLS | tr ' ' '\n' | tac | tr '\n' ' ')    # reverse order on even seeds
  for c in $ORDER; do
    run="cl_s${s}_${c}"; ctl=$c; lim=""
    case $c in static*) ctl=static; lim=${c#static};; esac
    echo "=== $run ($MIN min, background bursts on)"
    ip netns exec $UE_NS $TOOL recv --port $PORT  --out "$OUT/${run}_recv.csv" > /dev/null 2>&1 & RPID=$!
    ip netns exec $UE_NS $TOOL recv --port $XPORT --out "$OUT/${run}_crossrecv.csv" > /dev/null 2>&1 & XRPID=$!
    sleep 1
    t0=$(date +%s.%N)
    $TOOL cross --dst $UE_IP --port $XPORT --minutes "$MIN" --seed $s --out "$OUT/${run}_cross.csv" > /dev/null 2>&1 & CPID=$!
    $TOOL send --dst $UE_IP --port $PORT --cap "$CAP" --minutes "$MIN" --seed $s --control $ctl ${lim:+--static-mbps $lim} \
         --alarm-file $ALARM --recv-csv "$OUT/${run}_recv.csv" --out "$OUT/${run}_send.csv" | grep -v "^  phase"
    t1=$(date +%s.%N); kill $CPID 2>/dev/null; sleep 1; kill $RPID $XRPID 2>/dev/null
    echo "$run,$s,$ctl,$lim,$CAP,$t0,$t1,${run}_send.csv,${run}_recv.csv,${run}_cross.csv,${run}_crossrecv.csv" >> "$OUT/manifest.csv"
    sleep 15
  done
done
T_ALL1=$(date +%s.%N)
kill $XPID 2>/dev/null; sleep 1
python3 - "$GNB_LOG" "$OUT/gnb_cross_traffic.log" "$T_ALL0" "$T_ALL1" <<'EOF'
import sys, datetime as dt
src, dst, t0, t1 = sys.argv[1], sys.argv[2], float(sys.argv[3]) - 120, float(sys.argv[4]) + 120
n = 0
with open(src, errors="replace") as f, open(dst, "w") as o:
    for line in f:
        try:
            t = dt.datetime.fromisoformat(line[:26]).replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            continue
        if t0 - 19800 <= t <= t1 + 19800:
            o.write(line); n += 1
print(f"kept {n} gNB log lines")
EOF
python3 "$DIR/closed_loop_analysis.py" "$OUT" || true
echo "done. Send back the whole folder: $OUT"
