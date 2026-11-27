#!/usr/bin/env bash
# RESUME v2 (26 Nov 12:00): + RIC started in dependency order (dbaas/redis first) + real E2 health (all RIC containers up,
#   e2mgr running, the actuator must get acks for its init commands, otherwise stack restart; failed runs not kept as ok).
# RESUME of e2_collect.sh (26 Nov): runs only the pairs listed in PAIRS (seed:controller:pos), appends to the existing manifest.
# Multi-UE E2 experiment collection (25-26 Nov 2026): 3 UEs (SD3) + near-RT RIC + E2SM-RC PRB caps on the aggressors.
#   sudo setsid -f nohup ./e2_collect.sh > ../FINAL/e2_collect.log 2>&1 < /dev/null
# Victim UE1 (F1AP 0, RNTI 0x4601): intermittent (udp_load onoff: ON 20-40 s at 60-90 % of capacity, OFF 10-30 s at 5 %).
# Aggressors UE2/UE3 (F1AP 1/2): E7 ramped schedule (LOW 10-30 % / HIGH 80-200 % of capacity). Same schedules per seed.
# Controllers (e2_controller.py, one predictor): none | static | reactive | predictive | hybrid; action: aggressors max 20 % PRBs,
# release after 12 reports (3 s radio) without a trigger. Order per seed: Latin square (controller list rotated by seed index).
set -u
W=/home/oran/Desktop/oran-work; K=$W/e2_kit; M=$W/multi_ue; RIC=/home/oran/oran-sc-ric; X=$RIC/xApps/python; F=$W/FINAL
SEEDS=${SEEDS:-"1 2 3 4 5"}; CTLS=${CTLS:-"none static reactive predictive hybrid"}; MIN=${MIN:-10}; CAP=9.33; SD=3
PCAP=20; HOLD=12; PKG=$K/e2_victim_model; OUT=${OUT:-$K/runs}
DEADLINE=${DEADLINE:-$(date -d 'tomorrow 04:30' +%s)}
log() { echo "[$(date '+%F %T')] $*"; }
left() { echo $(( DEADLINE - $(date +%s) )); }
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
[ -e "$OUT/manifest.csv" ] || { log "resume: $OUT/manifest.csv missing"; exit 1; }
PAIRS=${PAIRS:-"4:none:3 4:static:4 4:reactive:5 5:hybrid:1 5:none:2 5:static:3 5:reactive:4 5:predictive:5"}

clock_ok() { local us; us=$(python3 -c "import time;n=200000;t=time.perf_counter();[time.time() for _ in range(n)];print(f'{(time.perf_counter()-t)/n*1e6:.3f}')"); log "clock $us us"; python3 -c "import sys; sys.exit(0 if $us < 0.3 else 1)"; }
actuator_kill() { docker exec python_xapp_runner python3 -c "import os,signal
for p in os.listdir('/proc'):
    if p.isdigit():
        try:
            if b'e2_actuator' in open(f'/proc/{p}/cmdline','rb').read(): os.kill(int(p), signal.SIGTERM)
        except Exception: pass" 2>/dev/null; sleep 1; }
set_caps() { local tmp=$X/e2ctl/desired.json.tmp; echo "{\"seq\": $1, \"caps\": {\"1\": $2, \"2\": $2}}" > "$tmp"; mv "$tmp" "$X/e2ctl/desired.json"; }
cleanup() { pkill -f "e2_controlle[r].py"; pkill -f "xapp_lit[e]"; pkill -f "udp_loa[d].py"; pkill -x iperf3; sleep 1; rm -f /tmp/congestion_alarm*
  pgrep -x firefox >/dev/null && { log "closing Firefox"; pkill -TERM -x firefox; sleep 3; }; }
e2_ok() { grep -a -q "Connection to Near-RT-RIC.*completed" /tmp/gnb_console.log 2>/dev/null && [ "$(docker inspect -f '{{.State.Running}}' ric_e2mgr 2>/dev/null)" = true ]; }
rntis_ok() { [ "$(grep -a 'Scheduler UE' /tmp/gnb.log | tail -n 9 | grep -o -E 'rnti=0x460[123]' | sort -u | wc -l)" -eq 3 ]; }
healthy() { "$M/start_mue.sh" status | grep -q "UEs_with_IP=3 pingable=3" && pgrep -x gnb >/dev/null && e2_ok && rntis_ok; }
RESTARTS=0
ensure_stack() {
  for _ in $(seq 1 12); do healthy && return 0; sleep 10; done
  for k in 1 2 3; do
    log "  stack not healthy ($("$M/start_mue.sh" status); e2 $(e2_ok && echo ok || echo NO); rntis $(rntis_ok && echo ok || echo NO)) -> restart $k (RIC stays up)"
    CONF_DIR=$M/configs_e2 SLOW_DOWN=$SD "$M/start_mue.sh" 3 2>&1 | grep -E "try .*: (ok|fail)|READY|ABORT" | sed 's/^/    /'
    RESTARTS=$((RESTARTS + 1)); sleep 5; healthy && return 0
  done; return 1
}
dead_up() {   # dead user plane: any UE with offered > 0 but nothing received for >= 40 consecutive wall bins (10 s)
  python3 - "$1" "$2" <<'EOF'
import csv, sys
d = sys.argv[1]; tend = float(sys.argv[2]); bad = []
for i in (1, 2, 3):
    try:
        s = {int(r["bin_abs"]): int(r["tx_bytes"]) for r in csv.DictReader(open(f"{d}/send_ue{i}.csv"))}
        r_ = {int(r["bin_abs"]): int(r["rx_bytes"]) for r in csv.DictReader(open(f"{d}/recv_ue{i}.csv"))}
    except Exception as e:
        bad.append(f"UE{i}:missing"); continue
    run = best = 0
    for b in [b for b in sorted(s)[20:] if (b + 1) * 0.25 <= tend - 1]:      # only inside the run window
        run = run + 1 if (s[b] > 0 and r_.get(b, 0) == 0) else 0; best = max(best, run)
    if best >= 40: bad.append(f"UE{i}:{best}bins")
print(";".join(bad))
EOF
}
one_run() {   # one_run <seed> <controller> <order_pos> [suffix]
  local s=$1 c=$2 pos=$3 sfx=${4:-}
  [ "$(left)" -lt 900 ] && { log "SKIP s$s $c: < 15 min to deadline"; return 1; }
  clock_ok || { log "STOP: VM clock degraded"; exit 2; }
  cleanup; RESTARTS=0
  ensure_stack || { log "SKIP s$s $c: stack could not be brought up"; return 1; }
  local run="e2_s${s}_${c}${sfx}"; local RD=$OUT/$run; mkdir -p "$RD"; chown oran: "$RD"
  log "=== $run (pos $pos, restarts before $RESTARTS)"
  actuator_kill; set_caps 0 100
  docker exec -d python_xapp_runner sh -c "cd /opt/xApps && exec python3 -u e2_actuator.py --init_ues 0,1,2 > /opt/xApps/e2ctl/actuator_$run.log 2>&1"
  sleep 4
  local na; na=$(grep -c "RIC_CONTROL_ACK" "$X/e2ctl/actuator_$run.log" 2>/dev/null)
  if [ "${na:-0}" -lt 3 ]; then
    log "  E2 control NOT acknowledged ($na/3 init acks) -> restarting the stack (RIC kept) and retrying once"
    actuator_kill; mv "$X/e2ctl/actuator_$run.log" "$X/e2ctl/actuator_${run}_noack.log" 2>/dev/null
    "$M/start_mue.sh" stop >/dev/null 2>&1; CONF_DIR=$M/configs_e2 SLOW_DOWN=$SD "$M/start_mue.sh" 3 2>&1 | grep -E "try .*: (ok|fail)|READY|ABORT" | sed 's/^/    /'
    sleep 5; docker exec -d python_xapp_runner sh -c "cd /opt/xApps && exec python3 -u e2_actuator.py --init_ues 0,1,2 > /opt/xApps/e2ctl/actuator_$run.log 2>&1"; sleep 5
    na=$(grep -c "RIC_CONTROL_ACK" "$X/e2ctl/actuator_$run.log" 2>/dev/null)
    [ "${na:-0}" -lt 3 ] && { log "SKIP $run: E2 control still not acknowledged"; actuator_kill; rmdir "$RD" 2>/dev/null; return 1; }
    log "  E2 control acknowledged after restart ($na/3)"
  else log "  E2 control acknowledged ($na/3 init acks)"; fi
  rm -f /tmp/mem_log.stop; STOP_FILE=/tmp/mem_log.stop "$M/mem_log.sh" "$RD/mem.csv" 30 & local MP=$!
  local GPID; GPID=$(pgrep -x gnb | head -1); local GOFF; GOFF=$(stat -c %s /tmp/gnb.log)
  for i in 1 2 3; do ip netns exec "ue$i" python3 -u "$K/udp_load.py" recv --port $((5200 + i)) --out "$RD/recv_ue$i.csv" > /dev/null 2>&1 & done
  sleep 1
  python3 -u "$K/e2_controller.py" --mode "$c" --pkg "$PKG" --threshold 5pct --aggr 1,2 --cap $PCAP --hold-reports $HOLD --sd $SD \
      --ctl "$X/e2ctl/desired.json" --send-csv "$RD/send_ue1.csv" --recv-csv "$RD/recv_ue1.csv" --out "$RD/controller.csv" > "$RD/controller.log" 2>&1 &
  local CP=$!; sleep 2
  local t0; t0=$(date +%s.%N)
  sudo -u oran python3 -u "$K/udp_load.py" onoff --dst 10.45.1.2 --port 5201 --cap $CAP --minutes "$MIN" --seed "$s" --out "$RD/send_ue1.csv" > "$RD/send1.log" 2>&1 &
  for i in 2 3; do
    sudo -u oran python3 -u "$K/udp_load.py" send --dst 10.45.1.$((i + 1)) --port $((5200 + i)) --cap $CAP --low 10 30 --high 80 200 \
        --minutes "$MIN" --seed $((10 * s + i)) --out "$RD/send_ue$i.csv" > "$RD/send$i.log" 2>&1 &
  done
  sleep 5
  local ns=3; while [ "$ns" -ge 3 ]; do sleep 2; ns=$(pgrep -f "^python3 -u $K/udp_loa[d].py (onoff|send)" | wc -l)
    [ "$(left)" -le 0 ] && { log "DEADLINE during $run"; break; }
    [ "$(pgrep -fc 'e2_controlle[r].py')" -gt 1 ] && log "  WARNING: more than one controller/predictor"; done
  pkill -TERM -f "^python3 -u $K/udp_loa[d].py (onoff|send)"; sleep 2   # TERM: bash starts background jobs with SIGINT ignored
  local t1; t1=$(date +%s.%N)
  kill $CP 2>/dev/null; set_caps 999 100; sleep 2           # release the caps BEFORE stopping the actuator
  actuator_kill; cp "$X/e2ctl/actuator_$run.log" "$RD/actuator.log" 2>/dev/null
  pkill -f "udp_loa[d].py recv"; touch /tmp/mem_log.stop; wait $MP 2>/dev/null
  tail -c +$((GOFF + 1)) /tmp/gnb.log > "$RD/gnb.log"
  local status=ok; [ "$(pgrep -x gnb | head -1)" = "$GPID" ] || status=gnb_restarted_during_run
  local dead; dead=$(dead_up "$RD" "$t1"); [ -n "$dead" ] && status="invalid_dead_user_plane_$dead"
  echo "$run,$s,$c,$status,$t0,$t1,$GPID,$RESTARTS,$PCAP,$HOLD,$(basename $PKG),5pct,$pos" >> "$OUT/manifest.csv"
  chown -R oran: "$RD" "$OUT/manifest.csv"
  log "    done: $status, $(python3 -c "print(f'{($t1-$t0)/60:.1f}')") min, E2 cmds $(grep -c ' CMD ' "$RD/actuator.log" 2>/dev/null), acks $(grep -c 'RIC_CONTROL_ACK' "$RD/actuator.log" 2>/dev/null), capped $(python3 -c "import csv;r=list(csv.DictReader(open('$RD/controller.csv')));print(f'{100*sum(int(x[\"capped\"]) for x in r)/max(len(r),1):.0f}% of {len(r)} reports')" 2>/dev/null)"
  sleep 20
}

log "e2_collect RESUME v2 start; pairs [$PAIRS]; seeds [$SEEDS], controllers [$CTLS], $MIN min, cap $PCAP %, hold $HOLD reports, deadline $(date -d @$DEADLINE '+%F %T')"
clock_ok || { log "STOP: VM clock degraded"; exit 2; }
systemctl stop anacron.timer anacron.service 2>/dev/null
cleanup; "$M/start_mue.sh" stop > /dev/null 2>&1
ric_up() {   # dbaas (redis) first, wait for 6379, then the rest; all 7 containers must be Up
  (cd "$RIC" && docker compose up -d dbaas) >> "$OUT/ric_up.log" 2>&1
  for _ in $(seq 1 30); do (echo > /dev/tcp/10.0.2.12/6379) 2>/dev/null && break; sleep 1; done
  (cd "$RIC" && docker compose up -d) >> "$OUT/ric_up.log" 2>&1; sleep 25
  local up; up=$(docker ps --format '{{.Names}}' | grep -c -E "^(ric_|python_xapp_runner)")
  log "  RIC containers up: $up/7"; [ "$up" -eq 7 ]
}
log "RIC up (before the gNB, dependency order)"; ric_up || { log "  retry RIC start"; (cd "$RIC" && docker compose stop) >/dev/null 2>&1; ric_up || { log "STOP: RIC not fully up"; exit 4; }; }
docker ps --format '{{.Names}} {{.Status}}' | grep -E "ric_|python_xapp" | sed 's/^/  /'
for p in $PAIRS; do
  s=${p%%:*}; rest=${p#*:}; c=${rest%%:*}; pos=${rest#*:}
  if tail -n +2 "$OUT/manifest.csv" | awk -F, -v s="$s" -v c="$c" '$2==s && $3==c && $4=="ok"' | grep -q .; then log "resume: s$s $c already ok - skipped"; continue; fi
  [ -e "$OUT/e2_s${s}_${c}" ] && { log "resume: folder e2_s${s}_${c} exists without ok manifest row - using suffix _resume"; one_run "$s" "$c" "$pos" "_resume" < /dev/null; continue; }
  one_run "$s" "$c" "$pos" < /dev/null
done
log "re-run (once) of invalid runs"
while read -r s c; do
  [ -n "$s" ] && { log "  re-run seed $s $c"; one_run "$s" "$c" "retry" "_retry" < /dev/null; }
done < <(tail -n +2 "$OUT/manifest.csv" | awk -F, '$4!="ok"{print $2" "$3}')
cleanup; actuator_kill; set_caps 1000 100
"$M/start_mue.sh" stop > /dev/null 2>&1; (cd "$RIC" && docker compose stop) > /dev/null 2>&1
chown -R oran: "$OUT" "$X/e2ctl"
log "e2_collect finished: $(($(grep -c '' "$OUT/manifest.csv") - 1)) runs ($(tail -n +2 "$OUT/manifest.csv" | awk -F, '$4=="ok"' | wc -l) ok); stack and RIC stopped"
