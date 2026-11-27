#!/usr/bin/env bash
# Multi-UE srsRAN testbed (gNB + N srsUEs over a ZMQ broker), reboot-safe, non-interactive.
#
#   sudo ./start_mue.sh 2                 # bring up core + gNB + 2 UEs + broker, retry attach if needed
#   sudo SLOW_DOWN=2 ./start_mue.sh 2     # broker throttle (emulated time runs SLOW_DOWN x slower)
#   sudo GNB_CONF=configs/gnb_2ue_debug.yaml ./start_mue.sh 2
#   sudo ./start_mue.sh stop              # stop gNB/UEs/broker (core is left running)
#   sudo ./start_mue.sh status            # one-line health check
#
# Order (official srsRAN multi-UE tutorial): Open5GS -> gNB -> ALL UEs -> broker LAST.
# Every try saves its evidence in attempts/<timestamp>_<N>ue_sd<SLOW_DOWN>/try<k>/ and appends one line
# to attempts/attach_log.csv. If not all UEs get an IP within ATTACH_T seconds the whole RAN side
# (gNB, UEs, broker) is restarted, up to MAX_TRIES times. The core is not restarted between tries.
# Single-UE files in ~/Desktop/oran-work are NOT used or modified.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
UHOME=$(getent passwd "${SUDO_USER:-$USER}" | cut -d: -f6)
GNB_BIN=$UHOME/srsRAN_Project/build/apps/gnb/gnb
UE_BIN=$UHOME/srsRAN_4G/build/srsue/src/srsue
CORE_DIR=$UHOME/srsRAN_Project/docker
CONF_DIR=${CONF_DIR:-$HERE/configs}; case "$CONF_DIR" in /*) ;; *) CONF_DIR=$HERE/$CONF_DIR ;; esac
GNB_CONF=${GNB_CONF:-$CONF_DIR/gnb_multi_ue.yaml}
case "$GNB_CONF" in /*) ;; *) GNB_CONF=$HERE/$GNB_CONF ;; esac
BROKER=$UHOME/Desktop/oran-work/multi_ue_broker.py
SLOW_DOWN=${SLOW_DOWN:-4}
MAX_TRIES=${MAX_TRIES:-3}
ATTACH_T=${ATTACH_T:-90}
BR=br-20b87436a741
EV_ROOT=$HERE/attempts
PORTS_RE=':(2000|2001|2100|2101|2200|2201|2300|2301) '

die(){ echo "ABORT: $*" >&2; exit 1; }
wait_for() {   # wait_for <description> <seconds> <command...>
  local what=$1 t=$2; shift 2
  for _ in $(seq 1 "$t"); do "$@" >/dev/null 2>&1 && { echo "  ok: $what"; return 0; }; sleep 1; done
  echo "  FAILED: $what (after ${t}s)"; return 1
}

stop_ran() {
  tmux kill-session -t ran 2>/dev/null
  pkill -f multi_ue_broker.py 2>/dev/null; pkill -x srsue 2>/dev/null; pkill -x gnb 2>/dev/null
  for _ in $(seq 1 20); do ss -ltn | grep -qE "$PORTS_RE" || pgrep -x gnb >/dev/null || pgrep -x srsue >/dev/null || break; sleep 1; done
  pgrep -x gnb >/dev/null && { echo "  gNB still running, forcing"; pkill -9 -x gnb; }
  pgrep -x srsue >/dev/null && { echo "  srsue still running, forcing"; pkill -9 -x srsue; }
  pkill -9 -f multi_ue_broker.py 2>/dev/null
  for _ in $(seq 1 10); do ss -ltn | grep -qE "$PORTS_RE" || break; sleep 1; done
  return 0
}

ue_ip() { echo "10.45.1.$(( $1 + 1 ))"; }

status() {
  local n=0 ok=0
  for i in 1 2 3; do
    ip netns list | grep -qw "ue$i" || continue
    ip netns exec "ue$i" ip -4 addr show tun_srsue 2>/dev/null | grep -q "$(ue_ip "$i")" || continue
    n=$((n + 1)); ping -c2 -W3 "$(ue_ip "$i")" >/dev/null 2>&1 && ok=$((ok + 1))
  done
  echo "core=$(docker inspect -f '{{.State.Health.Status}}' open5gs_5gc 2>/dev/null) gnb=$(pgrep -x gnb >/dev/null && echo up || echo down)" \
       "srsue=$(pgrep -x srsue | wc -l) broker=$(pgrep -f multi_ue_broker.py >/dev/null && echo up || echo down)" \
       "UEs_with_IP=$n pingable=$ok"
}

[ "$(id -u)" -eq 0 ] || die "run with sudo"
N=${1:-2}
case "$N" in
  stop) stop_ran; echo "stopped"; exit 0 ;;
  status) status; exit 0 ;;
  1|2|3) ;;
  *) die "usage: sudo $0 1|2|3|stop|status" ;;
esac
for f in "$GNB_BIN" "$UE_BIN" "$GNB_CONF" "$BROKER"; do [ -e "$f" ] || die "missing: $f"; done
for i in $(seq 1 "$N"); do [ -e "$CONF_DIR/ue${i}_zmq.conf" ] || die "missing $CONF_DIR/ue${i}_zmq.conf"; done

RUN=$EV_ROOT/$(date +%Y%m%d_%H%M%S)_${N}ue_sd${SLOW_DOWN}
mkdir -p "$RUN"
[ -e "$EV_ROOT/attach_log.csv" ] || echo "wall_time,run,try,n_ues,slow_down,gnb_conf,result,seconds_to_attach,c_rntis,preambles,failure_note" > "$EV_ROOT/attach_log.csv"

echo "== 0. stop leftovers (RAN side only)"
pkill -f "udp_load.py" 2>/dev/null
stop_ran

echo "== 1. Open5GS core"
if [ "$(docker inspect -f '{{.State.Running}}' open5gs_5gc 2>/dev/null)" != "true" ]; then
  if docker inspect open5gs_5gc >/dev/null 2>&1; then docker start open5gs_5gc >/dev/null || die "docker start open5gs_5gc failed"
  else (cd "$CORE_DIR" && docker compose up -d 5gc) || die "docker compose up 5gc failed"; fi
fi
wait_for "open5gs_5gc healthy" 120 bash -c '[ "$(docker inspect -f "{{.State.Health.Status}}" open5gs_5gc)" = healthy ]' || die "core not healthy"
# NetworkManager can strip the docker bridge after a VM suspend/resume (see /etc/NetworkManager/conf.d/99-unmanaged-docker.conf)
ip link set "$BR" up 2>/dev/null
ip -4 addr show "$BR" | grep -q 10.53.1.1 || { echo "  bridge $BR had no 10.53.1.1 - re-adding"; ip addr add 10.53.1.1/24 dev "$BR"; }
ip link show master "$BR" | grep -q veth || { echo "  core veth not on $BR - restarting the core container"; docker restart open5gs_5gc >/dev/null; sleep 10; ip link set "$BR" up; ip -4 addr show "$BR" | grep -q 10.53.1.1 || ip addr add 10.53.1.1/24 dev "$BR"; }
wait_for "core answers at 10.53.1.2" 60 ping -c1 -W1 10.53.1.2 || die "core unreachable"
ip -4 addr show "$BR" | grep -q 10.53.1.1 || die "bridge $BR has no 10.53.1.1"
sleep 5   # let the NFs (SMF<->UPF PFCP) settle after a fresh start

echo "== 2. namespaces + host route"
for i in $(seq 1 "$N"); do
  ip netns list | grep -qw "ue$i" || ip netns add "ue$i"
  ip netns exec "ue$i" ip link set lo up
done
ip route replace 10.45.0.0/16 via 10.53.1.2
echo "  ok: netns $(ip netns list | awk '{print $1}' | tr '\n' ' '); host route 10.45.0.0/16 via 10.53.1.2"

try_once() {   # $1 = try number; returns 0 if all UEs attached
  local k=$1 T=$RUN/try$1 t0 secs res note rntis pre
  mkdir -p "$T"
  rm -f /tmp/gnb_console.log /tmp/ue?_console.log /tmp/broker_console.log /tmp/gnb.log /tmp/ue?.log
  tmux new-session -d -s ran -n gnb
  echo "-- try $k: gNB"
  tmux send-keys -t ran:gnb "stdbuf -oL -eL $GNB_BIN -c $GNB_CONF 2>&1 | tee /tmp/gnb_console.log" C-m
  wait_for "gNB bound TX port 2000" 30 bash -c "ss -ltn | grep -q ':2000 '" &&
  wait_for "gNB N2 (SCTP) up to AMF" 30 bash -c "ss -A sctp -an | grep -q 10.53.1.2:38412"
  echo "-- try $k: $N UEs"
  for i in $(seq 1 "$N"); do
    tmux new-window -t ran -n "ue$i"
    # distinct preambles (srsue reads UE_PREAMBLE_INDEX, proc_ra_nr.cc:179): UE1=8 UE2=24 UE3=40
    tmux send-keys -t "ran:ue$i" "UE_PREAMBLE_INDEX=$((16 * i - 8)) stdbuf -oL -eL $UE_BIN $CONF_DIR/ue${i}_zmq.conf 2>&1 | tee /tmp/ue${i}_console.log" C-m
    wait_for "UE$i bound TX port $((2001 + 100 * i))" 30 bash -c "ss -ltn | grep -q ':$((2001 + 100 * i)) '"
  done
  echo "-- try $k: broker (last), slow-down x$SLOW_DOWN"
  tmux new-window -t ran -n broker
  tmux send-keys -t ran:broker "python3 -u $BROKER --ues $N --slow-down $SLOW_DOWN 2>&1 | tee /tmp/broker_console.log" C-m
  t0=$(date +%s)
  res=ok; note=""
  for i in $(seq 1 "$N"); do
    local left=$(( ATTACH_T - ($(date +%s) - t0) )); [ $left -lt 1 ] && left=1
    wait_for "UE$i PDU session" "$left" grep -q "PDU Session Establishment successful" /tmp/ue${i}_console.log || res=fail
  done
  secs=$(( $(date +%s) - t0 ))
  if [ $res = fail ]; then
    for i in $(seq 1 "$N"); do
      local c; c=$(grep -c "Contention Resolution Timer expired" /tmp/ue${i}.log 2>/dev/null)
      note="$note UE$i:$(grep -h -o -E 'PDU Session Establishment Reject[^.]*|RRC Release|Random Access Complete' /tmp/ue${i}_console.log | tail -1 | tr ',' ';')/CRtimeouts=$c"
    done
  fi
  rntis=$(for i in $(seq 1 "$N"); do grep -o -m1 -E 'c-rnti=0x[0-9a-f]+' /tmp/ue${i}_console.log | cut -d= -f2; done | tr '\n' ' ')
  pre=$(for i in $(seq 1 "$N"); do grep -o -m1 -E 'preamble_index=[0-9]+' /tmp/ue${i}_console.log | cut -d= -f2; done | tr '\n' ' ')
  echo "$(date +%F_%T),$(basename "$RUN"),$k,$N,$SLOW_DOWN,$(basename "$GNB_CONF"),$res,$secs,$rntis,$pre,$note" >> "$EV_ROOT/attach_log.csv"
  # evidence for this try
  cp /tmp/gnb_console.log /tmp/ue?_console.log /tmp/broker_console.log "$T"/ 2>/dev/null
  cp /tmp/gnb.log "$T/gnb.log" 2>/dev/null; for i in $(seq 1 "$N"); do cp /tmp/ue$i.log "$T/" 2>/dev/null; done
  cp "$GNB_CONF" "$T"/; for i in $(seq 1 "$N"); do cp "$CONF_DIR/ue${i}_zmq.conf" "$T"/; done
  docker logs --tail 300 open5gs_5gc > "$T/open5gs.log" 2>&1
  top -b -n1 | head -20 > "$T/top.txt"
  echo "SLOW_DOWN=$SLOW_DOWN N=$N try=$k result=$res seconds=$secs rntis=$rntis preambles=$pre note=$note" > "$T/settings.txt"
  echo "-- try $k: $res after ${secs}s  C-RNTIs: $rntis $note"
  [ $res = ok ]
}

ok=0
for k in $(seq 1 "$MAX_TRIES"); do
  if try_once "$k"; then ok=1; break; fi
  echo "-- try $k failed: restarting gNB/UEs/broker"
  stop_ran
done
chown -R "${SUDO_USER:-root}": "$EV_ROOT" 2>/dev/null
[ $ok = 1 ] || die "UEs did not attach in $MAX_TRIES tries - evidence in $RUN (see attempts/attach_log.csv)"

echo "== 4. UE routes + checks"
for i in $(seq 1 "$N"); do ip netns exec "ue$i" ip route replace default via 10.45.1.1 dev tun_srsue; done
fail=0
for i in $(seq 1 "$N"); do
  ping -c3 -W3 "$(ue_ip "$i")" >/dev/null && echo "  ok: host -> UE$i ($(ue_ip "$i"))" || { echo "  FAILED: host -> UE$i"; fail=1; }
  ip netns exec "ue$i" ping -c3 -W3 10.53.1.1 >/dev/null && echo "  ok: UE$i -> host" || { echo "  FAILED: UE$i -> host"; fail=1; }
done
sleep 4
nr=$(grep -a 'Scheduler UE' /tmp/gnb.log | tail -n $((N * 3)) | grep -o -E 'rnti=0x[0-9a-f]+' | sort -u | wc -l)
echo "  gNB metrics: $nr distinct RNTIs in the last reports (want $N)"
chown -R "${SUDO_USER:-root}": "$EV_ROOT" 2>/dev/null
echo "READY: $N UEs, SLOW_DOWN=$SLOW_DOWN, evidence $RUN"
echo "$RUN" > /tmp/mue_current_run
[ $fail = 0 ] && [ "$nr" -ge "$N" ]
