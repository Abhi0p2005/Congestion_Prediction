#!/usr/bin/env bash
# Same-session control (26 Nov, friend's request): re-run the NON-predictor controllers in the fixed-reader setup,
# same seeds and protocol, compare with the earlier values (control_check.py; rule: 95 % CIs overlap on the same seeds,
# primary metric and goodput). If a table is not stable, its remaining baseline seeds are re-run too.
#   S  steady   seeds 1-2 (none reactive)          -> closed_loop_control/      ext: seeds 3-4 -> closed_loop_control_ext/
#   X  cross    seeds 1-3 (static16 reactive)      -> cross_traffic_control/    ext: seeds 4-6 -> cross_traffic_control_ext/
#   E  E2       seeds 1-2 (none static reactive)   -> ../e2_kit/runs_control/   ext: seeds 3-5 -> ../e2_kit/runs_control_ext/
#   then fix_compare_v2.py -> FINAL/FIXREADER_RESULTS.md + FINAL_fixreader.zip; stack + RIC stopped
# Reuses the helper functions of fix_sessions.sh (sourced in "library" mode; that script is not running).
set -u
W=/home/oran/Desktop/oran-work; K=$W/e6_tools_fix; F=$W/FINAL; E=$W/e2_kit
DEADLINE=${DEADLINE:-$(date -d 'tomorrow 07:00' +%s)}
eval "$(sed -n '/^log()/,/^}$/p;/^left()/p' $K/fix_sessions.sh)"                    # log, left
eval "$(awk '/^clock_ok\(\)/,/^}$/' $K/fix_sessions.sh)"; eval "$(awk '/^cleanup\(\)/,/^}$/' $K/fix_sessions.sh)"
eval "$(grep '^single_ok()' $K/fix_sessions.sh)"; eval "$(awk '/^start_single\(\)/,/^}$/' $K/fix_sessions.sh)"
eval "$(awk '/^nan_share\(\)/,/^}$/' $K/fix_sessions.sh)"; eval "$(awk '/^session\(\)/,/^}$/' $K/fix_sessions.sh)"
for fn in log left clock_ok cleanup single_ok start_single session; do declare -F $fn >/dev/null || { echo "missing $fn"; exit 1; }; done
check() { python3 "$K/control_check.py" "$1" >> "$F/control_check.log" 2>&1; local rc=$?; log "  control check $1: rc=$rc ($(tail -n 1 "$F/control_check.log"))"; return $rc; }
e2_phase() {   # e2_phase <out> <name> <pairs>
  local O=$1 name=$2 pairs=$3
  if [ ! -e "$O/manifest.csv" ]; then mkdir -p "$O"; chown oran: "$O"
    echo "run,seed,controller,status,t_start_unix,t_end_unix,gnb_pid,restarts_before,cap_pct,hold_reports,model,threshold,order_pos" > "$O/manifest.csv"; fi
  [ "$(left)" -lt 3000 ] && { log "SKIP $name: not enough time"; return 1; }
  clock_ok || { log "STOP: VM clock degraded before $name"; exit 2; }
  pkill -x gnb; pkill -x srsue; sleep 3; cleanup
  log "START $name [$pairs] - log FINAL/ctl_$name.log"
  OUT=$O PAIRS="$pairs" DEADLINE=$DEADLINE "$E/e2_collect_resume_v2.sh" > "$F/ctl_$name.log" 2>&1
  log "END $name: $(tail -n 1 "$F/ctl_$name.log")"
}

[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
: > "$F/control_check.log"
log "control_sessions start; deadline $(date -d @$DEADLINE '+%F %T')"
systemctl stop anacron.timer anacron.service 2>/dev/null
clock_ok || { log "STOP: VM clock degraded"; exit 2; }
cleanup; start_single || log "single-UE setup failed"

# ---- steady
session S_steady_control closed_loop_control closed_loop ./run_closed_loop.sh 24 6 "1 2" "none reactive"
check steady; [ $? -eq 1 ] && session S_steady_control_ext closed_loop_control_ext closed_loop ./run_closed_loop.sh 24 6 "3 4" "none reactive"
# ---- cross traffic
session X_cross_control cross_traffic_control cross_traffic ./run_cross_traffic.sh 24 6 "1 2 3" "static16 reactive"
check cross; [ $? -eq 1 ] && session X_cross_control_ext cross_traffic_control_ext cross_traffic ./run_cross_traffic.sh 24 6 "4 5 6" "static16 reactive"
for d in closed_loop_control closed_loop_control_ext cross_traffic_control cross_traffic_control_ext; do
  [ -d "$K/$d" ] && python3 "$K/closed_loop_analysis.py" "$K/$d" > "$K/$d/closed_loop_analysis_stdout.txt" 2>&1; done
# ---- E2 (same order positions as the original Latin square)
e2_phase "$E/runs_control" E_e2_control "1:none:1 1:static:2 1:reactive:3 2:static:1 2:reactive:2 2:none:3"
check e2; if [ $? -eq 1 ]; then
  e2_phase "$E/runs_control_ext" E_e2_control_ext "3:reactive:1 3:none:2 3:static:3 4:none:1 4:static:2 4:reactive:3 5:none:1 5:static:2 5:reactive:3"
  check e2; fi

# ---- analysis, package; everything stopped
pkill -x gnb; pkill -x srsue; "$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1; (cd /home/oran/oran-sc-ric && docker compose stop) >/dev/null 2>&1; cleanup
log "analysis (stack stopped)"
python3 "$K/fix_compare_v2.py" > "$F/fix_compare_v2.log" 2>&1; log "  fix_compare_v2 rc=$? -> FINAL/FIXREADER_RESULTS.md"
chown -R oran: "$K" "$E" "$F"
log "control_sessions finished (stack and RIC stopped)"
