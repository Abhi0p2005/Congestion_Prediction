#!/usr/bin/env bash
# Follow-up (26 Nov 23:55): cross traffic control passed the rule (CIs overlap) but static16 seed 1 did not reproduce
# (old 17.62 % stall, new 0.70 %; seeds 2-3 matched). The headline "predictive vs static16" leans on that seed, so - as the
# safer option - seeds 4-6 {static16, reactive} are ALSO re-run in the new session (cross_traffic_control_ext/), so the whole
# changing-capacity table comes from comparable sessions. Waits for control_sessions.sh to finish (never runs alongside it).
set -u
W=/home/oran/Desktop/oran-work; K=$W/e6_tools_fix; F=$W/FINAL; E=$W/e2_kit
DEADLINE=${DEADLINE:-$(date -d 'tomorrow 07:00' +%s)}
eval "$(sed -n '/^log()/,/^}$/p;/^left()/p' $K/fix_sessions.sh)"
eval "$(awk '/^clock_ok\(\)/,/^}$/' $K/fix_sessions.sh)"; eval "$(awk '/^cleanup\(\)/,/^}$/' $K/fix_sessions.sh)"
eval "$(grep '^single_ok()' $K/fix_sessions.sh)"; eval "$(awk '/^start_single\(\)/,/^}$/' $K/fix_sessions.sh)"
eval "$(awk '/^nan_share\(\)/,/^}$/' $K/fix_sessions.sh)"; eval "$(awk '/^session\(\)/,/^}$/' $K/fix_sessions.sh)"
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
log "cross_ext_after: waiting for control_sessions.sh to finish"
until grep -q "control_sessions finished" "$F/control_master.log"; do
  grep -q "STOP:" "$F/control_master.log" && { log "control chain stopped (clock) - not starting"; exit 2; }; sleep 30; done
pgrep -f "control_session[s].sh" >/dev/null && sleep 20
log "control chain finished; starting cross seeds 4-6 control"
cp -n "$F/FIXREADER_RESULTS.md" "$F/FIXREADER_RESULTS_after_control.md"
session X_cross_control_ext cross_traffic_control_ext cross_traffic ./run_cross_traffic.sh 24 6 "4 5 6" "static16 reactive"
[ -d "$K/cross_traffic_control_ext" ] && python3 "$K/closed_loop_analysis.py" "$K/cross_traffic_control_ext" > "$K/cross_traffic_control_ext/closed_loop_analysis_stdout.txt" 2>&1
pkill -x gnb; pkill -x srsue; "$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1; (cd /home/oran/oran-sc-ric && docker compose stop) >/dev/null 2>&1; cleanup
python3 "$K/control_check.py" cross >> "$F/control_check.log" 2>&1; log "  control check cross (seeds 1-6): rc=$? ($(tail -n 1 "$F/control_check.log"))"
python3 "$K/fix_compare_v2.py" > "$F/fix_compare_v2.log" 2>&1; log "  fix_compare_v2 rc=$? -> FINAL/FIXREADER_RESULTS.md"
chown -R oran: "$K" "$E" "$F"
log "cross_ext_after finished (stack and RIC stopped)"
