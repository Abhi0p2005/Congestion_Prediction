#!/usr/bin/env bash
# Re-runs with the FIXED log reader (26 Nov). Same seeds and protocol as the original sessions.
#   A1 steady closed loop  run_closed_loop.sh 24 6 "1 2 3 4" "predictive hybrid"         -> closed_loop_fixreader/
#   A2 cross traffic       run_cross_traffic.sh 24 6 "1 2 3 4 5 6" "predictive hybrid"   -> cross_traffic_fixreader/
#   B  E2 (3 UEs + RIC)    e2_collect_resume_v2.sh, seeds 1-5 x {predictive, hybrid}     -> ../e2_kit/runs_fixreader/
#   C  extra (if time)     bufrule steady s1-4 and cross s1-6                            -> *_bufrule_fixreader/
#   D  fix_compare.py (old vs new tables) -> FINAL/FIXREADER_RESULTS.md + FINAL/FINAL_fixreader.zip; stack + RIC stopped
# Start: sudo setsid -f nohup ./fix_sessions.sh > ../FINAL/fix_master.log 2>&1 < /dev/null
set -u
W=/home/oran/Desktop/oran-work; K=$W/e6_tools_fix; F=$W/FINAL; E=$W/e2_kit
DEADLINE=${DEADLINE:-$(date -d 'today 23:30' +%s)}
log() { echo "[$(date '+%F %T')] $*"; }
left() { echo $(( DEADLINE - $(date +%s) )); }
clock_ok() {
  local us; us=$(python3 -c "import time;n=200000;t=time.perf_counter();[time.time() for _ in range(n)];print(f'{(time.perf_counter()-t)/n*1e6:.3f}')")
  log "clock read $us us"; python3 -c "import sys; sys.exit(0 if $us < 0.3 else 1)"
}
cleanup() {
  pkill -f "xapp_lit[e].py"; pkill -f "udp_loa[d].py"; pkill -f "e2_controlle[r].py"; pkill -x iperf3; sleep 1
  pkill -9 -f "xapp_lit[e].py"; pkill -9 -f "udp_loa[d].py"; pkill -9 -x iperf3
  rm -f /tmp/congestion_alarm /tmp/congestion_alarm.tmp /tmp/congestion_alarm_* 2>/dev/null
  pgrep -x firefox >/dev/null && { log "closing Firefox (no GUI apps during runs)"; pkill -TERM -x firefox; sleep 3; }
  log "cleanup: predictors=$(pgrep -fc 'xapp_lit[e].py') senders=$(pgrep -fc 'udp_loa[d].py') alarm files: $(ls /tmp/congestion_alarm* 2>/dev/null | wc -l)"
}
single_ok() { ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q 10.45.1.2 && ping -c 3 -W 3 10.45.1.2 >/dev/null 2>&1; }
start_single() {
  "$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1
  for k in 1 2 3; do
    log "single-UE start, attempt $k"; bash "$W/restart_testbed.sh" 2>&1 | tail -n 2 | sed 's/^/    /'
    single_ok && { log "single UE attached"; return 0; }
    pkill -9 -x gnb; pkill -9 -x srsue; sleep 5
  done; return 1
}
nan_share() {   # share of live predictions with NaN cell_util or CQI (the symptom of the old reader)
  awk -F, 'NR==1{for(i=1;i<=NF;i++){if($i=="cell_util")c=i; if($i=="dl_cqi")q=i}} NR>1{t++; if($c=="nan"||$q=="nan") n++} END{printf "%d of %d (%.2f %%)", n, t, 100*n/(t?t:1)}' "$1"
}
session() {   # session <name> <final_folder> <produced_folder> <script> <args...>
  local name=$1 final=$2 produced=$3; shift 3
  [ -e "$K/$final" ] && { log "SKIP $name: $final exists"; return 1; }
  [ -e "$K/$produced" ] && { log "SKIP $name: $produced exists - move it first"; return 1; }
  [ "$(left)" -lt 900 ] && { log "SKIP $name: < 15 min to the deadline"; return 1; }
  clock_ok || { log "STOP: VM clock degraded before $name"; exit 2; }
  cleanup
  single_ok || start_single || { log "SKIP $name: single UE not up"; return 1; }
  log "START $name ($*) - log FINAL/fix_$name.log"
  ( cd "$K" && exec "$@" ) > "$F/fix_$name.log" 2>&1 & local pid=$!
  while kill -0 $pid 2>/dev/null; do
    if [ "$(left)" -le 0 ]; then log "DEADLINE during $name: stopping"; pkill -TERM -f "udp_loa[d].py send"; sleep 3; kill $pid; break; fi
    local xp; xp=$(pgrep -f "xapp_lit[e].py" | tr '\n' ' ')
    [ "$(echo $xp | wc -w)" -gt 1 ] && log "  WARNING: more than one predictor [$xp]"
    sleep 30
  done
  wait $pid 2>/dev/null; local rc=$?
  [ -d "$K/$produced" ] && mv "$K/$produced" "$K/$final"
  log "END $name rc=$rc -> $final ($(($(grep -c '' "$K/$final/manifest.csv" 2>/dev/null || echo 1) - 1)) runs); NaN inputs in live predictions: $(nan_share "$K/$final/xapp_predictions.csv" 2>/dev/null)"
  cleanup
}

[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
log "fix_sessions start; deadline $(date -d @$DEADLINE '+%F %T')"
systemctl stop anacron.timer anacron.service 2>/dev/null
clock_ok || { log "STOP: VM clock degraded"; exit 2; }
cleanup; start_single || { log "single-UE setup failed - skipping phase A"; }

# ---------------- A: single UE, predictive + hybrid
session A1_closed_loop closed_loop_fixreader closed_loop ./run_closed_loop.sh 24 6 "1 2 3 4" "predictive hybrid"
session A2_cross_traffic cross_traffic_fixreader cross_traffic ./run_cross_traffic.sh 24 6 "1 2 3 4 5 6" "predictive hybrid"
for d in closed_loop_fixreader cross_traffic_fixreader; do [ -d "$K/$d" ] && python3 "$K/closed_loop_analysis.py" "$K/$d" > "$K/$d/closed_loop_analysis_stdout.txt" 2>&1; done

# ---------------- B: E2 multi-UE, predictive + hybrid (fixed e2_controller), alternating order per seed
pkill -x gnb; pkill -x srsue; sleep 3; cleanup
if [ "$(left)" -gt 3600 ]; then
  O=$E/runs_fixreader
  if [ ! -e "$O/manifest.csv" ]; then
    mkdir -p "$O"; chown oran: "$O"
    echo "run,seed,controller,status,t_start_unix,t_end_unix,gnb_pid,restarts_before,cap_pct,hold_reports,model,threshold,order_pos" > "$O/manifest.csv"
  fi
  log "START B_e2 (seeds 1-5 x predictive/hybrid, fixed controller) - log FINAL/fix_B_e2.log"
  OUT=$O PAIRS="1:predictive:1 1:hybrid:2 2:hybrid:1 2:predictive:2 3:predictive:1 3:hybrid:2 4:hybrid:1 4:predictive:2 5:predictive:1 5:hybrid:2" \
    DEADLINE=$DEADLINE "$E/e2_collect_resume_v2.sh" > "$F/fix_B_e2.log" 2>&1
  log "END B_e2: $(tail -n 1 "$F/fix_B_e2.log")"
else log "SKIP B_e2: < 1 h to the deadline"; fi
"$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1; (cd /home/oran/oran-sc-ric && docker compose stop) >/dev/null 2>&1; cleanup

# ---------------- C: extra - bufrule (also fed by the predictor process) if time allows
if [ "$(left)" -gt 5400 ]; then
  start_single
  session C1_closed_loop_bufrule closed_loop_bufrule_fixreader closed_loop ./run_closed_loop.sh 24 6 "1 2 3 4" "bufrule"
  session C2_cross_traffic_bufrule cross_traffic_bufrule_fixreader cross_traffic ./run_cross_traffic.sh 24 6 "1 2 3 4 5 6" "bufrule"
  for d in closed_loop_bufrule_fixreader cross_traffic_bufrule_fixreader; do [ -d "$K/$d" ] && python3 "$K/closed_loop_analysis.py" "$K/$d" > "$K/$d/closed_loop_analysis_stdout.txt" 2>&1; done
else log "SKIP C (bufrule extra): not enough time before the deadline"; fi

# ---------------- D: analysis + package; everything stopped
pkill -x gnb; pkill -x srsue; "$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1; (cd /home/oran/oran-sc-ric && docker compose stop) >/dev/null 2>&1; cleanup
log "D: analysis (stack stopped)"
python3 "$K/fix_compare.py" > "$F/fix_compare.log" 2>&1; log "  fix_compare rc=$? -> FINAL/FIXREADER_RESULTS.md"
chown -R oran: "$K" "$E" "$F"
log "fix_sessions finished (stack and RIC stopped)"
