#!/usr/bin/env bash
# Live demo of the congestion predictor.  One command:
#   sudo ./demo.sh single     single UE (real time) + xapp_lite.py (6-KPM stall model) + closed-loop sender whose controller
#                             is switched LIVE (none / predictive) from the dashboard button
#   sudo ./demo.sh multi      3 UEs (slow-down x3) + xapp_lite_multi.py (one window per UE, E7 model 6 KPMs + DL buffer)
#                             + victim/aggressor traffic
#   sudo ./demo.sh stop       stop traffic, predictor, dashboard and the RAN stack
#   ./demo.sh status
# Dashboard: http://localhost:8080   (Python standard library only)
# Writes ONLY to demo/live/ (an old live/ is renamed live_<time>/, never deleted) and /tmp/demo_control, /tmp/congestion_alarm*.
# It never touches collected experiment data.
set -u
D=$(cd "$(dirname "$0")" && pwd); W=$(cd "$D/.." && pwd); L=$D/live
KIT=$W/e6_tools                              # original kit (udp_load.py, xapp_lite.py, testbed_live_stall_kpm)
MUE=$W/multi_ue; U=${SUDO_USER:-oran}
CAP_SINGLE=${CAP_SINGLE:-24}; CAP_MULTI=${CAP_MULTI:-9.33}; SD_MULTI=${SD_MULTI:-3}
log() { echo "[demo $(date +%T)] $*"; }

stop_all() {
  [ -f "$L/pids" ] && while read -r p; do kill "$p" 2>/dev/null; done < "$L/pids"
  pkill -f "demo_sende[r].py"; pkill -f "udp_loa[d].py"; pkill -f "xapp_lit[e]"; pkill -f "demo/dashboar[d].py"
  "$MUE/start_mue.sh" stop >/dev/null 2>&1          # stops gNB / srsUE / broker (also the single-UE stack)
  pkill -x gnb 2>/dev/null; pkill -x srsue 2>/dev/null
  log "stopped (stack down, dashboard down)"
}
fresh_live() {
  [ -d "$L" ] && mv "$L" "$D/live_$(date +%Y%m%d_%H%M%S)"
  mkdir -p "$L"; chown "$U": "$L"; : > "$L/pids"
}
bg() {  # bg <logname> <cmd...>   start detached, remember the pid
  setsid "$@" > "$L/$1.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
}
dashboard() {
  setsid sudo -u "$U" python3 "$D/dashboard.py" --live "$L" > "$L/dashboard.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  for _ in $(seq 1 20); do curl -s -o /dev/null localhost:8080/api/state && break; sleep 0.5; done
  log "dashboard: http://localhost:8080"
}

case "${1:-}" in
single)
  [ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
  stop_all; fresh_live; echo single > "$L/mode"; echo 1 > "$L/sd"; rm -f /tmp/demo_control /tmp/demo_control.tmp; echo none > /tmp/demo_control; chmod 666 /tmp/demo_control; chown "$U": /tmp/demo_control
  log "starting the single-UE testbed (core -> gNB -> UE), ~1 min"
  ok=0; for k in 1 2 3; do bash "$W/restart_testbed.sh" > "$L/testbed_start.log" 2>&1 && ip netns exec ue1 ip -4 addr show tun_srsue | grep -q 10.45.1.2 && { ok=1; break; }; pkill -9 -x gnb; pkill -9 -x srsue; sleep 5; done
  [ $ok = 1 ] || { log "single-UE stack did not come up - see $L/testbed_start.log"; exit 1; }
  echo "UE1" > "$L/role_ue1"
  setsid ip netns exec ue1 python3 -u "$KIT/udp_load.py" recv --port 5201 --out "$L/recv_ue1.csv" > "$L/recv.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  (cd "$KIT" && setsid python3 -u xapp_lite.py --gnb-log /tmp/gnb.log --pkg testbed_live_stall_kpm --alarm-file /tmp/congestion_alarm \
      --out "$L/preds.csv" > "$L/xapp.log" 2>&1 < /dev/null & echo $! >> "$L/pids")
  sleep 2
  setsid sudo -u "$U" python3 -u "$D/demo_sender.py" --dst 10.45.1.2 --port 5201 --cap "$CAP_SINGLE" --minutes 60 --seed 1 \
      --out "$L/send_ue1.csv" --recv-csv "$L/recv_ue1.csv" > "$L/sender.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  dashboard
  log "running. Switch the controller with the dashboard buttons (or: echo predictive > /tmp/demo_control). Stop: sudo $0 stop" ;;
multi)
  [ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
  stop_all; fresh_live; echo multi > "$L/mode"; echo "$SD_MULTI" > "$L/sd"; echo none > /tmp/demo_control
  log "starting the 3-UE testbed (core -> gNB -> 3 UEs -> broker, slow-down x$SD_MULTI), ~1-2 min"
  SLOW_DOWN=$SD_MULTI "$MUE/start_mue.sh" 3 > "$L/testbed_start.log" 2>&1 || { log "3-UE stack did not come up - see $L/testbed_start.log"; exit 1; }
  VMB=$(python3 -c "print(round($CAP_MULTI*0.80, 3))")
  echo "victim (steady $VMB Mbit/s = 80 % of the cell)" > "$L/role_ue1"
  echo "aggressor (bursts 10-30 % / 80-200 %)" > "$L/role_ue2"; echo "aggressor (bursts 10-30 % / 80-200 %)" > "$L/role_ue3"
  for i in 1 2 3; do
    setsid ip netns exec ue$i python3 -u "$KIT/udp_load.py" recv --port $((5200 + i)) --out "$L/recv_ue$i.csv" > "$L/recv$i.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  done
  PKG=$MUE/e7/e7_live_starvation_buf                       # E7 model: 6 KPMs + gNB DL buffer (trained on multi-UE data)
  [ -f "$PKG/model.onnx" ] || { PKG=$KIT/testbed_live_stall_kpm; log "WARNING: e7_live_starvation_buf missing - using the single-UE stall model"; }
  echo "$(basename "$PKG")" > "$L/model"
  (cd "$MUE/e7" && setsid python3 -u xapp_lite_multi.py --gnb-log /tmp/gnb.log --pkg "$PKG" \
      --alarm-file /tmp/congestion_alarm_multi.json --out "$L/preds.csv" > "$L/xapp.log" 2>&1 < /dev/null & echo $! >> "$L/pids")
  sleep 2
  setsid sudo -u "$U" python3 -u "$KIT/udp_load.py" send --dst 10.45.1.2 --port 5201 --cap "$VMB" --low 100 100 --high 100 100 \
      --minutes 60 --seed 1 --out "$L/send_ue1.csv" > "$L/send1.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  for i in 2 3; do
    setsid sudo -u "$U" python3 -u "$KIT/udp_load.py" send --dst 10.45.1.$((i + 1)) --port $((5200 + i)) --cap "$CAP_MULTI" \
        --low 10 30 --high 80 200 --minutes 60 --seed $((10 + i)) --out "$L/send_ue$i.csv" > "$L/send$i.log" 2>&1 < /dev/null & echo $! >> "$L/pids"
  done
  dashboard
  log "running (monitoring only: the predictor warns per UE, no controller acts). Stop: sudo $0 stop" ;;
stop)
  [ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
  stop_all ;;
status)
  echo "mode: $(cat "$L/mode" 2>/dev/null || echo -)  controller: $(cat /tmp/demo_control 2>/dev/null || echo -)"
  echo "gNB: $(pgrep -x gnb >/dev/null && echo up || echo down)  srsUE: $(pgrep -x srsue | wc -l)  dashboard: $(curl -s -o /dev/null -w '%{http_code}' localhost:8080/api/state 2>/dev/null)"
  for f in "$L"/preds.csv "$L"/send_ue*.csv; do [ -f "$f" ] && echo "  $(basename "$f"): $(wc -l < "$f") lines"; done ;;
*) sed -n 2,11p "$0" ;;
esac
