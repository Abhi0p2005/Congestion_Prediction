#!/usr/bin/env bash
# E7 collection (v2 = v1 + env VICTIM=<ue> to force the victim, used for retries of single seeds): N UEs share one cell; one VICTIM with steady demand, the others AGGRESSORS with ramped bursts.
#
#   sudo ./run_e7.sh [N=2] [SEEDS="1 2 3 4 5 6 7 8 9 10"] [MINUTES=10] [CAP_MBPS=14.0]
#   env: OUT=<runs dir> (default ./runs)   SLOW_DOWN=3 (only used if the stack must be restarted)   UL_MBPS (default 2/SD)
#
# Per run (seed s, position p in SEEDS):
#   victim     = N=2: UE1 for the first half of SEEDS, UE2 for the second half; N>=3: rotates UE1, UE2, UE3, ...
#   victim     steady demand, drawn once per run (Random(s)) from 60-90 % of CAP_MBPS (total cell capacity)
#   aggressor  udp_load.py ramped schedule, --cap CAP_MBPS --low 10 30 --high 80 200 (percent of total capacity),
#              seed 10*s + ue
#   uplink     constant UDP per UE (iperf3), default 2/SLOW_DOWN Mbps wall = 2 Mbps radio time (as E6)
# All rates are WALL-CLOCK Mbps. The radio runs SD x slower (SD recorded in the manifest), so the gNB reports
# SD x these rates per radio second.
# Before every run: UEs must have their IP and answer ping; otherwise start_mue.sh is re-run (with its own retries).
# Every run folder gets: send/recv CSV per UE, the gNB log segment of the run, memory log, iperf3 UL logs.
set -u
N=${1:-2}; SEEDS=${2:-"1 2 3 4 5 6 7 8 9 10"}; MIN=${3:-10}; CAP=${4:-14.0}
HERE=$(cd "$(dirname "$0")" && pwd); MUE=$(cd "$HERE/.." && pwd)
OUT=${OUT:-$HERE/runs}; SLOW_DOWN=${SLOW_DOWN:-3}
UL_USER=${UL_MBPS:-}                      # default per run: 2/SD Mbps wall = 2 Mbps per RADIO second, as E6
TOOL=/home/oran/Desktop/oran-work/e6_tools/udp_load.py
USER_=${SUDO_USER:-root}
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
mkdir -p "$OUT"; chown "$USER_": "$OUT"
MAN=$OUT/manifest.csv
[ -e "$MAN" ] || echo "run,seed,status,n_ues,sd,cap_mbps_total_wall,victim_ue,aggressor_ues,victim_pct,victim_mbps_wall,agg_low,agg_high,ul_mbps_wall,minutes,t_start_unix,t_end_unix,t_start_local,gnb_pid,stack_run_dir,restarts_before,files" > "$MAN"

ue_ip() { echo "10.45.1.$(( $1 + 1 ))"; }
healthy() {   # all N UEs have their IP and answer ping
  local st; st=$("$MUE/start_mue.sh" status)
  echo "$st" | grep -q "UEs_with_IP=$N pingable=$N" && pgrep -x gnb >/dev/null
}
ensure_stack() {
  local tries=0
  for _ in $(seq 1 12); do healthy && return 0; sleep 10; done   # queues of a heavy run can delay pings for a while
  while ! healthy; do
    tries=$((tries + 1)); [ $tries -gt 3 ] && return 1
    echo "  stack not healthy ($("$MUE/start_mue.sh" status)) -> start_mue.sh $N (SLOW_DOWN=$SLOW_DOWN), attempt $tries"
    SLOW_DOWN=$SLOW_DOWN "$MUE/start_mue.sh" "$N" 2>&1 | grep -E "try .*: (ok|fail)|READY|ABORT" | sed 's/^/    /'
    RESTARTS=$((RESTARTS + 1))
  done
}
# iperf3 servers on the host for the UL streams (one port per UE)
for i in $(seq 1 "$N"); do
  ss -ltn | grep -q ":$((5300 + i)) " || iperf3 -s -p $((5300 + i)) -D --logfile /tmp/iperf3_s$i.log
done

npos=$(echo $SEEDS | wc -w); half=$(( (npos + 1) / 2 )); p=0
for s in $SEEDS; do
  p=$((p + 1)); RESTARTS=0
  if ! ensure_stack; then
    echo "run seed $s: stack could not be brought up - stopping the session"; exit 1
  fi
  if [ "$N" -eq 2 ]; then [ $p -le $half ] && V=1 || V=2; else V=$(( (p - 1) % N + 1 )); fi   # N>=3: rotate the victim
  [ -n "${VICTIM:-}" ] && V=$VICTIM                                       # v2: forced victim (retry of a single seed)
  SD=$(grep -o -E 'SLOW_DOWN=[0-9.]+' "$(cat /tmp/mue_current_run)"/try*/settings.txt 2>/dev/null | tail -1 | cut -d= -f2)
  UL_MBPS=${UL_USER:-$(python3 -c "print(round(2/$SD, 3))")}
  VPCT=$(python3 -c "import random; print(f'{random.Random($s).uniform(60, 90):.1f}')")
  VMB=$(python3 -c "print(f'{$CAP * $VPCT / 100:.3f}')")
  AGG=$(for i in $(seq 1 "$N"); do [ $i -ne $V ] && printf '%s ' $i; done)
  run="e7_$(date +%Y%m%d_%H%M%S)_s${s}_v${V}"; RD=$OUT/$run; mkdir -p "$RD"; chown "$USER_": "$RD"
  echo "=== $run: victim UE$V at $VPCT % = $VMB Mbps, aggressors: $AGG, $MIN min, SD=$SD, restarts before: $RESTARTS"
  GPID=$(pgrep -x gnb | head -1); GOFF=$(stat -c %s /tmp/gnb.log)
  rm -f /tmp/mem_log.stop; STOP_FILE=/tmp/mem_log.stop "$MUE/mem_log.sh" "$RD/mem.csv" 30 & MPID=$!
  for i in $(seq 1 "$N"); do
    ip netns exec "ue$i" python3 -u $TOOL recv --port $((5200 + i)) --out "$RD/recv_ue$i.csv" > "$RD/recv_ue$i.console" 2>&1 &
  done
  sleep 2
  for i in $(seq 1 "$N"); do
    if [ "$UL_MBPS" != "0" ]; then
      ip netns exec "ue$i" iperf3 -c 10.53.1.1 -p $((5300 + i)) -u -b ${UL_MBPS}M -t $(( MIN * 60 + 150 )) > "$RD/ul_ue$i.txt" 2>&1 &
    fi
  done
  t0=$(date +%s.%N)
  for i in $(seq 1 "$N"); do
    if [ $i -eq $V ]; then
      sudo -u "$USER_" python3 -u $TOOL send --dst "$(ue_ip $i)" --port $((5200 + i)) --cap "$VMB" --low 100 100 --high 100 100 \
        --minutes "$MIN" --seed "$s" --out "$RD/send_ue$i.csv" > "$RD/send_ue$i.console" 2>&1 &
    else
      sudo -u "$USER_" python3 -u $TOOL send --dst "$(ue_ip $i)" --port $((5200 + i)) --cap "$CAP" --low 10 30 --high 80 200 \
        --minutes "$MIN" --seed $((10 * s + i)) --out "$RD/send_ue$i.csv" > "$RD/send_ue$i.console" 2>&1 &
    fi
  done
  # all UEs must be active for the whole run: when the FIRST sender reaches its schedule end, stop the others
  ns=$N; while [ "$ns" -ge "$N" ]; do sleep 2; ns=$(pgrep -f "^python3 -u /home/oran/Desktop/oran-work/e6_tools/udp_loa[d].py send" | wc -l); done
  pkill -INT -f "^python3 -u /home/oran/Desktop/oran-work/e6_tools/udp_loa[d].py send"; sleep 2
  t1=$(date +%s.%N); sleep 2
  pkill -f "udp_loa[d].py recv"; pkill -f "iperf3 -[c] 10.53.1.1"; touch /tmp/mem_log.stop; wait $MPID 2>/dev/null
  GPID1=$(pgrep -x gnb | head -1)
  if [ "$GPID" = "$GPID1" ]; then status=ok; tail -c +$((GOFF + 1)) /tmp/gnb.log > "$RD/gnb.log"
  else status=gnb_restarted_during_run; cp /tmp/gnb.log "$RD/gnb.log" 2>/dev/null; fi
  for i in $(seq 1 "$N"); do cp /tmp/ue${i}_console.log "$RD/ue${i}_console_tail.log" 2>/dev/null; done
  files=$(cd "$RD" && ls | tr '\n' ' ')
  echo "$run,$s,$status,$N,$SD,$CAP,$V,$(echo $AGG | tr ' ' ';'),$VPCT,$VMB,10-30,80-200,$UL_MBPS,$MIN,$t0,$t1,$(date -d @${t0%.*} +%F_%T),$GPID,$(basename "$(cat /tmp/mue_current_run)"),$RESTARTS,$files" >> "$MAN"
  chown -R "$USER_": "$RD" "$MAN"
  echo "    done: status $status, $(python3 -c "print(f'{($t1-$t0)/60:.1f}')") min; mem: $(python3 "$MUE/mem_summary.py" "$RD/mem.csv" 2>/dev/null | grep -o 'swap_growth [-0-9]*, gnb_res_peak [0-9]*')"
  sleep 20                                      # let the queues drain between runs
done
echo "session done: $MAN"
