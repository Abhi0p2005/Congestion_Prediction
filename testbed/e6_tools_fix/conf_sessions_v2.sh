#!/usr/bin/env bash
# Conference sessions v2 (after the VM freeze at 19:43, 25 Nov). Same rules as conf_sessions.sh (clock check, one predictor,
# cleanup, Firefox closed, watchdog). Steps:
#   b2) the 3 missing (seed, controller) pairs of session b: run_cross_traffic.sh 24 6 "6" "static16 predictive reactive"
#       (seed 6 is even -> the script reverses the list -> reactive, predictive, static16 = the original order)
#       -> folder cross_traffic_s3456_part2/ (kept), run files COPIED into cross_traffic_s3456/, manifest rows appended,
#       part-2 predictor log / predictions / gNB log copied with suffix _part2
#   c)  run_cross_traffic.sh 24 6 "1 2" "hybrid"         -> cross_traffic_hybrid_s12/
#   d)  run_tcp_context.sh "1 2" "cubic bbr" 6           -> tcp_context/
#   then: stack stopped -> closed_loop_analysis.py on every folder -> conf_analysis.py -> conf_report.py -> FINAL/FINAL_conf.zip
# Start: sudo setsid -f nohup ./conf_sessions_v2.sh > ../FINAL/conf_master_v2.log 2>&1 < /dev/null
set -u
W=/home/oran/Desktop/oran-work; K=$W/e6_tools_conf; F=$W/FINAL
DEADLINE=${DEADLINE:-$(date -d 'today 23:45' +%s)}
log() { echo "[$(date '+%F %T')] $*"; }
left() { echo $(( DEADLINE - $(date +%s) )); }
clock_ok() {
  local us; us=$(python3 -c "import time;n=200000;t=time.perf_counter();[time.time() for _ in range(n)];print(f'{(time.perf_counter()-t)/n*1e6:.3f}')")
  log "clock read $us us"; python3 -c "import sys; sys.exit(0 if $us < 0.3 else 1)"
}
cleanup() {
  pkill -f "xapp_lit[e].py"; pkill -f "udp_loa[d].py"; pkill -x iperf3; sleep 1
  pkill -9 -f "xapp_lit[e].py"; pkill -9 -f "udp_loa[d].py"; pkill -9 -x iperf3
  rm -f /tmp/congestion_alarm /tmp/congestion_alarm.tmp /tmp/congestion_alarm_* 2>/dev/null
  pgrep -x firefox >/dev/null && { log "closing Firefox (no GUI apps during runs)"; pkill -TERM -x firefox; sleep 3; }
  log "cleanup: xapp_lite=$(pgrep -fc 'xapp_lit[e].py') udp_load=$(pgrep -fc 'udp_loa[d].py') iperf3=$(pgrep -xc iperf3) alarm files: $(ls /tmp/congestion_alarm* 2>/dev/null | wc -l)"
}
single_ok() { ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q 10.45.1.2 && ping -c 3 -W 3 10.45.1.2 >/dev/null 2>&1; }
start_single() {
  for k in 1 2 3; do
    log "single-UE start, attempt $k"; bash "$W/restart_testbed.sh" 2>&1 | tail -n 2 | sed 's/^/    /'
    single_ok && { log "single UE attached"; return 0; }
    pkill -9 -x gnb; pkill -9 -x srsue; sleep 5
  done; return 1
}
session() {   # session <name> <final_folder> <produced_folder> <script> <args...>
  local name=$1 final=$2 produced=$3; shift 3
  [ -e "$K/$final" ] && { log "SKIP $name: $final exists (never overwrite)"; return 1; }
  [ -e "$K/$produced" ] && { log "SKIP $name: $produced exists - move it first"; return 1; }
  [ "$(left)" -lt 900 ] && { log "SKIP $name: < 15 min to the deadline"; return 1; }
  clock_ok || { log "STOP: VM clock degraded before $name"; exit 2; }
  cleanup
  single_ok || start_single || { log "SKIP $name: single UE not up"; return 1; }
  log "START $name ($*) - log FINAL/conf_$name.log"
  ( cd "$K" && exec "$@" ) > "$F/conf_$name.log" 2>&1 & local pid=$!
  while kill -0 $pid 2>/dev/null; do
    if [ "$(left)" -le 0 ]; then log "DEADLINE during $name: stopping cleanly"; pkill -INT -f "udp_loa[d].py send"; sleep 3; kill $pid; break; fi
    local xp; xp=$(pgrep -f "xapp_lit[e].py" | tr '\n' ' ')
    log "  $name: predictor PID(s) [$xp] count=$(echo $xp | wc -w)$( [ "$(echo $xp | wc -w)" -gt 1 ] && echo '  WARNING: more than one predictor')"
    sleep 30
  done
  wait $pid 2>/dev/null; local rc=$?
  [ -d "$K/$produced" ] && mv "$K/$produced" "$K/$final"
  log "END $name rc=$rc -> $final ($(($(grep -c '' "$K/$final/manifest.csv" 2>/dev/null || echo 1) - 1)) runs in manifest)"
  cleanup
}

[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
log "conf_sessions_v2 start; deadline $(date -d @$DEADLINE '+%F %T')"
systemctl stop anacron.timer anacron.service 2>/dev/null; log "anacron timer stopped for this boot (daily jobs started 19:34 before the freeze)"
clock_ok || { log "STOP: VM clock degraded"; exit 2; }
"$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1; cleanup
start_single || { log "single-UE setup failed 3 times - stopping"; exit 1; }
n0=$(grep -a -c "Scheduler cell" /tmp/gnb.log); t0=$(date +%s.%N); sleep 60; n1=$(grep -a -c "Scheduler cell" /tmp/gnb.log)
log "single-UE emulation speed (idle): $(python3 -c "print(f'{0.25*($n1-$n0)/($(date +%s.%N)-$t0):.3f}')")x real time"

# b2: missing pairs of session b, merged into cross_traffic_s3456 (copies; part2 folder kept)
session b2_cross_traffic_s6_missing cross_traffic_s3456_part2 cross_traffic ./run_cross_traffic.sh 24 6 "6" "static16 predictive reactive"
P2=$K/cross_traffic_s3456_part2; S=$K/cross_traffic_s3456
if [ -f "$P2/manifest.csv" ]; then
  n=0; for f in "$P2"/cl_s6_*.csv; do b=$(basename "$f"); [ -e "$S/$b" ] && { log "  merge: $b exists in s3456 - not copied"; continue; }; cp "$f" "$S/"; n=$((n+1)); done
  tail -n +2 "$P2/manifest.csv" >> "$S/manifest.csv"
  for x in xapp_predictions.csv xapp_lite.log gnb_cross_traffic.log; do [ -f "$P2/$x" ] && cp "$P2/$x" "$S/${x%.*}_part2.${x##*.}"; done
  log "  merged part 2 into cross_traffic_s3456: $n run files copied, manifest now $(($(grep -c '' "$S/manifest.csv") - 1)) runs"
fi
session c_cross_traffic_hybrid cross_traffic_hybrid_s12 cross_traffic ./run_cross_traffic.sh 24 6 "1 2" "hybrid"
session d_tcp_context tcp_context_final_tmp tcp_context ./run_tcp_context.sh "1 2" "cubic bbr" 6
[ -d "$K/tcp_context_final_tmp" ] && mv "$K/tcp_context_final_tmp" "$K/tcp_context"

pkill -x gnb; pkill -x srsue; sleep 3; cleanup; log "stack stopped"
log "analysis"
for d in closed_loop_hybrid cross_traffic_s3456 cross_traffic_s3456_part2 cross_traffic_hybrid_s12; do
  [ -d "$K/$d" ] && python3 "$K/closed_loop_analysis.py" "$K/$d" > "$K/$d/closed_loop_analysis_stdout.txt" 2>&1 && log "  closed_loop_analysis: $d ok"
done
python3 "$K/conf_analysis.py" > "$F/conf_analysis.log" 2>&1; log "  conf_analysis rc=$?"
python3 "$K/conf_report.py" > "$F/conf_report.log" 2>&1; log "  conf_report rc=$? -> FINAL/CONF_RESULTS.md"
( cd "$W" && zip -q -r "$F/FINAL_conf.zip" \
    e6_tools_conf/closed_loop_hybrid e6_tools_conf/cross_traffic_s3456 e6_tools_conf/cross_traffic_s3456_part2 \
    e6_tools_conf/cross_traffic_hybrid_s12 e6_tools_conf/tcp_context e6_tools_conf/conf_results \
    e6_tools_conf/udp_load.py e6_tools_conf/run_closed_loop.sh e6_tools_conf/run_cross_traffic.sh e6_tools_conf/run_tcp_context.sh \
    e6_tools_conf/closed_loop_analysis.py e6_tools_conf/conf_analysis.py e6_tools_conf/conf_report.py e6_tools_conf/conf_sessions.sh \
    e6_tools_conf/conf_sessions_v2.sh e6_tools_cap24/cross_traffic_cap24 e6_tools_cap24/closed_loop_pooled_s1234_cap24 \
    FINAL/CONF_RESULTS.md FINAL/CONF_RESULTS_tables.md FINAL/conf_kit_diff.txt FINAL/conf_master.log FINAL/conf_master_v2.log \
    FINAL/conf_a_closed_loop_hybrid.log FINAL/conf_b_cross_traffic_s3456.log FINAL/conf_b2_cross_traffic_s6_missing.log \
    FINAL/conf_c_cross_traffic_hybrid.log FINAL/conf_d_tcp_context.log FINAL/conf_analysis.log 2>/dev/null )
chown -R oran: "$K" "$F"
log "FINAL_conf.zip: $F/FINAL_conf.zip ($(du -h "$F/FINAL_conf.zip" | cut -f1))"
log "conf_sessions_v2 finished (stack stopped)"
