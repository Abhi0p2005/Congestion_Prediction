#!/usr/bin/env bash
# Cap-24 re-runs (25 Nov), ORIGINAL kit scripts in a fresh copy e6_tools_cap24/ (nothing overwritten):
#   single-UE setup (restart_testbed.sh, 3 tries) -> run_cross_traffic.sh 24 6 "1 2" -> cross_traffic_cap24/
#   -> run_closed_loop.sh 24 6 "3 4" -> closed_loop_cap24/ -> closed_loop_analysis.py on both
#   -> pooled seeds 1-4 (1-2 copied from e6_tools/closed_loop/) -> closed_loop_pooled_s1234_cap24/ -> FINAL/FINAL_cap24.zip
# TIME BOX: DEADLINE (default 17:00 today). A watchdog stops the running session cleanly at the deadline; only runs listed in
# a manifest are complete. Start detached:  sudo setsid -f nohup ./run_cap24.sh > ../FINAL/cap24.log 2>&1 < /dev/null
set -u
W=/home/oran/Desktop/oran-work; K=$W/e6_tools_cap24; F=$W/FINAL
DEADLINE=${DEADLINE:-$(date -d 'today 17:00' +%s)}
log() { echo "[$(date '+%F %T')] $*"; }
left() { echo $(( DEADLINE - $(date +%s) )); }
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
log "run_cap24 start; deadline $(date -d @$DEADLINE '+%F %T')"
[ -e "$K" ] && { log "$K exists - refusing to reuse it (never overwrite)"; exit 1; }
mkdir -p "$K"; rsync -a --exclude 'closed_loop*' --exclude 'cross_traffic*' --exclude 'e6_runs*' --exclude static_cap --exclude __pycache__ \
  --exclude '*_reconstructed' "$W/e6_tools_p3/" "$K/"
md5sum "$K/run_cross_traffic.sh" "$K/udp_load.py" "$K/run_closed_loop.sh" "$W/e6_tools_orig/e6_tools/run_cross_traffic.sh" \
  "$W/e6_tools_orig/e6_tools/udp_load.py" "$W/e6_tools_orig/e6_tools/run_closed_loop.sh" | sed 's/^/  /'

single_ok() { ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q 10.45.1.2 && ping -c 3 -W 3 10.45.1.2 >/dev/null 2>&1; }
start_single() {
  for k in 1 2 3; do
    log "single-UE start, attempt $k"; bash "$W/restart_testbed.sh" 2>&1 | tail -n 3 | sed 's/^/    /'
    single_ok && { log "single UE attached"; return 0; }
    pkill -9 -x gnb; pkill -9 -x srsue; sleep 5
  done; return 1
}
session() {   # session <name> <script> <args...>   run with a watchdog at the deadline
  local name=$1; shift
  [ "$(left)" -lt 900 ] && { log "SKIP $name: less than 15 min to the deadline"; return 1; }
  single_ok || start_single || { log "SKIP $name: single UE not up"; return 1; }
  log "START $name ($*), $(( $(left) / 60 )) min to deadline"
  ( cd "$K" && exec "$@" ) & local pid=$!
  while kill -0 $pid 2>/dev/null; do
    if [ "$(left)" -le 0 ]; then
      log "DEADLINE reached during $name: stopping it cleanly (completed runs stay in its manifest)"
      pkill -INT -f "udp_loa[d].py send"; sleep 3; kill $pid 2>/dev/null; pkill -f "udp_loa[d].py"; pkill -f "xapp_lit[e].py"; break
    fi
    sleep 10
  done
  wait $pid 2>/dev/null; log "END $name rc=$?"
}

"$W/multi_ue/start_mue.sh" stop >/dev/null 2>&1
start_single || { log "single-UE setup failed 3 times - stopping"; exit 1; }
n0=$(grep -a -c "Scheduler cell" /tmp/gnb.log); t0=$(date +%s.%N); sleep 60; n1=$(grep -a -c "Scheduler cell" /tmp/gnb.log)
log "single-UE emulation speed (idle): $(python3 -c "print(f'{0.25*($n1-$n0)/($(date +%s.%N)-$t0):.3f}')")x real time"

session cross_traffic ./run_cross_traffic.sh 24 6 "1 2"
[ -d "$K/cross_traffic" ] && mv "$K/cross_traffic" "$K/cross_traffic_cap24"
session closed_loop ./run_closed_loop.sh 24 6 "3 4"
[ -d "$K/closed_loop" ] && mv "$K/closed_loop" "$K/closed_loop_cap24"

log "analyses"
for d in cross_traffic_cap24 closed_loop_cap24; do
  [ -d "$K/$d" ] && python3 "$K/closed_loop_analysis.py" "$K/$d" 2>&1 | sed 's/^/  /'
done
P=$K/closed_loop_pooled_s1234_cap24; mkdir -p "$P"
cp "$W"/e6_tools/closed_loop/cl_s[12]_*_send.csv "$W"/e6_tools/closed_loop/cl_s[12]_*_recv.csv "$P"/ 2>/dev/null
[ -d "$K/closed_loop_cap24" ] && cp "$K"/closed_loop_cap24/cl_s[34]_*_send.csv "$K"/closed_loop_cap24/cl_s[34]_*_recv.csv "$P"/ 2>/dev/null
log "pooled folder: $(ls "$P" | grep -c _send.csv) runs"
python3 "$K/closed_loop_analysis.py" "$P" 2>&1 | sed 's/^/  /'
pkill -x gnb; pkill -x srsue; sleep 3
(cd "$K" && zip -q -r "$F/FINAL_cap24.zip" cross_traffic_cap24 closed_loop_cap24 closed_loop_pooled_s1234_cap24 run_cross_traffic.sh run_closed_loop.sh udp_load.py closed_loop_analysis.py xapp_lite.py 2>/dev/null)
chown -R oran: "$K" "$F"
log "run_cap24 finished; FINAL_cap24.zip $(du -h "$F/FINAL_cap24.zip" 2>/dev/null | cut -f1)"
