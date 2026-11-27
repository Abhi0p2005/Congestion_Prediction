#!/usr/bin/env bash
# Rebuild the single-UE testbed after the VM reboot (it was up for the E6 collections).
# Order matters: core -> netns/bridge -> gNB -> srsUE -> routes.
# Usage:  sudo bash ~/Desktop/oran-work/restart_testbed.sh
# If a healthy gNB + attached UE already exist, nothing is touched.
set -u

GNB=/home/oran/srsRAN_Project/build/apps/gnb/gnb
GNB_CFG=/home/oran/Desktop/oran-work/gnb_single.yaml
UE=/home/oran/srsRAN_4G/build/srsue/src/srsue
UE_CFG=/home/oran/Desktop/oran-work/ue1_direct.conf
LOGD=/tmp/testbed_logs
BR=br-20b87436a741
GNB_CON=$LOGD/gnb_console.log
UE_CON=$LOGD/ue_console.log

die(){ echo "ABORT: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run with: sudo bash $0"
mkdir -p "$LOGD"

healthy(){
  pgrep -x gnb >/dev/null \
    && ss -ltn 2>/dev/null | grep -q ':8001' \
    && pgrep -x srsue >/dev/null \
    && ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q '10\.45\.1\.2' \
    && ping -c2 -W2 10.45.1.2 >/dev/null 2>&1
}

echo "== 0. is the link already up? =="
if healthy; then
  echo "   YES: gNB $(pgrep -x gnb | head -1) + UE $(pgrep -x srsue | head -1) already healthy, nothing restarted"
else
  echo "   no - rebuilding the whole stack"

  echo "== 1. stop leftovers =="
  pkill -9 -x gnb 2>/dev/null || true
  pkill -9 -x srsue 2>/dev/null || true
  pkill -f udp_load.py 2>/dev/null || true
  pkill -f xapp_lite.py 2>/dev/null || true
  sleep 2

  echo "== 2. 5G core (open5gs container) =="
  st=$(docker inspect -f '{{.State.Running}}' open5gs_5gc 2>/dev/null || echo false)
  [ "$st" = "true" ] || docker start open5gs_5gc >/dev/null 2>&1 || die "cannot start open5gs_5gc"
  for _ in $(seq 1 60); do ping -c1 -W1 10.53.1.2 >/dev/null 2>&1 && break; sleep 1; done
  ping -c1 -W1 10.53.1.2 >/dev/null 2>&1 \
    || die "core not reachable at 10.53.1.2: $(docker logs --tail 8 open5gs_5gc 2>&1 | tail -4)"
  echo "   open5gs_5gc up, 10.53.1.2 answers"

  echo "== 3. netns + bridge =="
  ip netns add ue1 2>/dev/null || true
  ip netns exec ue1 ip link set lo up 2>/dev/null || true
  ip link set "$BR" up || die "no bridge $BR"
  ip addr add 10.53.1.1/24 dev "$BR" 2>/dev/null || true
  ip -4 addr show "$BR" | grep -q '10.53.1.1' || die "bridge $BR has no 10.53.1.1"
  echo "   netns ue1 + bridge $BR (10.53.1.1) OK"

  echo "== 4. gNB first =="
  : > /tmp/gnb.log
  : > /tmp/ue1.log 2>/dev/null || true
  setsid nohup stdbuf -oL -eL "$GNB" -c "$GNB_CFG" > "$GNB_CON" 2>&1 < /dev/null &
  sleep 1
  pgrep -x gnb >/dev/null || die "gNB failed to launch: $(tail -8 "$GNB_CON")"
  for _ in $(seq 1 120); do
    ss -ltn 2>/dev/null | grep -q ':8001' && break
    pgrep -x gnb >/dev/null || die "gNB died: $(tail -8 "$GNB_CON")"
    sleep 0.5
  done
  ss -ltn 2>/dev/null | grep -q ':8001' || die "gNB alive but 8001 not listening: $(tail -8 "$GNB_CON")"
  echo "   gNB up (pid $(pgrep -x gnb | head -1)), port 8001 listening"
  sleep 3

  echo "== 5. srsUE second =="
  setsid nohup stdbuf -oL -eL "$UE" "$UE_CFG" > "$UE_CON" 2>&1 < /dev/null &
  sleep 1
  pgrep -x srsue >/dev/null || die "srsUE failed to launch: $(tail -10 "$UE_CON")"
  for _ in $(seq 1 90); do
    ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q '10\.45\.1\.2' && break
    pgrep -x srsue >/dev/null || die "srsUE died: $(tail -12 "$UE_CON")"
    sleep 1
  done
  ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q '10\.45\.1\.2' \
    || die "UE did not attach (no tun_srsue/10.45.1.2): $(tail -15 "$UE_CON")"
  echo "   UE attached (pid $(pgrep -x srsue | head -1)): $(ip netns exec ue1 ip -4 -o addr show tun_srsue | awk '{print $4}')"

  echo "== 6. routes + pings =="
  ip netns exec ue1 ip route add default via 10.45.1.1 dev tun_srsue 2>/dev/null || true
  ip route add 10.45.0.0/16 via 10.53.1.2 2>/dev/null || true
  ping -c3 -W2 10.45.1.2 >/dev/null || die "host -> UE ping FAILED"
  ip netns exec ue1 ping -c3 -W2 10.53.1.1 >/dev/null || die "UE -> host ping FAILED"
  echo "   host->UE OK, UE->host OK"
fi

echo "== 7. metrics must be flowing into /tmp/gnb.log =="
sleep 3
a=$(grep -a -c 'Scheduler UE' /tmp/gnb.log 2>/dev/null || echo 0)
sleep 3
b=$(grep -a -c 'Scheduler UE' /tmp/gnb.log 2>/dev/null || echo 0)
echo "   Scheduler UE lines: $a -> $b (+$((b-a)) in 3 s, want ~12)"
[ $((b-a)) -ge 6 ] || die "gNB metrics are not flowing into /tmp/gnb.log"

echo
echo "TESTBED READY. gNB $(pgrep -x gnb | head -1), srsUE $(pgrep -x srsue | head -1)"
echo "  host -> UE : $(ping -c1 -W2 10.45.1.2 >/dev/null && echo OK || echo FAIL)"
echo "  gNB log    : $(ls -l /tmp/gnb.log | awk '{print $5}') bytes"
