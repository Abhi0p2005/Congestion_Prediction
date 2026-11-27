#!/usr/bin/env bash
# v3: retries with UL_MBPS=0 (srsUE UL RLC AM retx crash). v2: also runs seeds missing from the manifest; launch with setsid -f (parent = init).
# Runs the WHOLE remaining pipeline unattended (24-25 Nov). Start detached as root:
#   sudo setsid -f nohup /home/oran/Desktop/oran-work/multi_ue/run_overnight.sh > /home/oran/Desktop/oran-work/FINAL/overnight.log 2>&1 < /dev/null &
# Dry run (prints every command, executes nothing heavy, no waiting):  sudo DRY=1 ./run_overnight.sh
# Steps: A wait for E7 -> B validate + retry failed seeds (max 2 per seed) -> C convert + check all -> D single-UE setup
#        + capacity -> E cross traffic + closed loop seeds 3 4 -> F analyses (stack stopped) -> G package FINAL/.
# Every step logs "STEP <name> START/END rc=..". A failing step is logged and the chain continues. Nothing is deleted.
set -u
DRY=${DRY:-0}
W=/home/oran/Desktop/oran-work; M=$W/multi_ue; E=$M/e7; F=$W/FINAL; P3=$W/e6_tools_p3; U=oran
PYA="env PYTHONPATH=$M/.pylib_ana OMP_NUM_THREADS=8 python3 -W ignore"
CAP_E7=9.33; SEEDS_E7="1 2 3 4 5 6 7 8 9 10"
mkdir -p "$F"
ts() { date '+%F %T'; }
log() { echo "[$(ts)] $*"; }
run() {   # run <cmd...>   (DRY: only print)
  log "  \$ $*"
  [ "$DRY" = 1 ] && return 0
  "$@"
}
step() {  # step <name> <function>
  local name=$1; shift
  log "STEP $name START"
  local t0=$(date +%s); "$@"; local rc=$?
  log "STEP $name END rc=$rc ($(( $(date +%s) - t0 )) s)"
  return 0
}
note() {  # append a decision row to RESULTS_SUMMARY.md (before the trial section)
  [ "$DRY" = 1 ] && { log "  NOTE: $*"; return 0; }
  python3 - "$F/RESULTS_SUMMARY.md" "$(date '+%d %b %H:%M')" "$1" "$2" <<'EOF'
import sys
p, when, dec, why = sys.argv[1:5]
s = open(p).read(); row = f"| {when} | {dec} | {why} |\n"
m = "\n## Trial results (Phase 1)\n"
s = s.replace(m, "\n" + row.rstrip("\n") + m, 1) if m in s else s + row
s = s.replace("|\n\n| " + when, "|\n| " + when)
open(p, "w").write(s)
EOF
}

# ---------------------------------------------------------------- A: wait for the running E7 collection
A_wait() {
  [ "$DRY" = 1 ] && { log "  (dry) would wait while run_e7.sh runs: $(pgrep -f '[r]un_e7.sh' | wc -l) process(es) now"; return 0; }
  while pgrep -f "[r]un_e7.sh" >/dev/null; do sleep 30; done
  log "  E7 collection finished: $(grep -c '' $E/runs/manifest.csv) manifest lines"
}

# ---------------------------------------------------------------- B/C: convert, validate, retry
convert_all() { run python3 "$E/e7_to_canonical.py" --runs-dir "$E/runs" --out "$E/canonical"; }
B_retry() {
  local round
  for round in 1 2 3; do
    [ "$DRY" = 1 ] && { log "  (dry) round $round: convert + validate"; }
    convert_all > "$F/e7_conversion_round$round.log" 2>&1
    local mk="--mark"; [ "$DRY" = 1 ] && mk=""
    local out; out=$(cd "$E" && python3 e7_validate.py --runs-dir runs --canon canonical $mk --expect-seeds "$SEEDS_E7" --n-ues 3 2>&1); echo "$out" | sed 's/^/  /'
    local todo; todo=$(echo "$out" | grep '^RETRY' || true)
    [ -z "$todo" ] && { log "  all seeds have a valid run"; return 0; }
    [ $round -eq 3 ] && { log "  seeds still without a valid run after 2 retries: $(echo "$todo" | awk '{print $2}' | tr '\n' ' ')";
      note "Seeds without a valid E7 run after 2 retries: $(echo "$todo" | awk '{print $2}' | tr '\n' ' ')" "Outage / dead user plane persisted; reported, not used"; return 1; }
    while read -r _ seed victim nfail; do
      [ -z "$seed" ] && continue
      if [ "$nfail" -gt 2 ]; then log "  seed $seed: already $nfail attempts - no more retries"; continue; fi
      log "  RETRY seed $seed (victim UE$victim, attempt $((nfail + 1)))"
      note "Re-ran E7 seed $seed (same protocol, victim UE$victim), attempt $((nfail + 1)); failed attempt marked invalid in manifest" "Failed validation (outage / dead user plane / status)"
      [ "$DRY" = 1 ] || (cd "$E" && OUT="$E/runs" SLOW_DOWN=3 UL_MBPS=0 VICTIM=$victim ./run_e7_v2.sh 3 "$seed" 10 $CAP_E7 >> "$E/runs/session.log" 2>&1 < /dev/null)
    done <<< "$todo"
  done
}
C_convert_check() {
  run convert_all > "$F/e7_conversion_final.log" 2>&1; local rc=$?
  [ "$DRY" = 1 ] || cp "$E/canonical/conversion_report.txt" "$F/e7_conversion_report.txt" 2>/dev/null
  mkdir -p "$E/results"
  run python3 "$E/e7_check.py" --runs-dir "$E/runs" --canon "$E/canonical" --md "$F/e7_check.md" --labels-csv "$E/results/labels_per_run.csv" > /dev/null
  [ "$DRY" = 1 ] || grep -E "ALL_OK|^## " "$F/e7_check.md" | paste - - | sed 's/^/  /'
  return $rc
}

# ---------------------------------------------------------------- D: single-UE setup + capacity
single_ok() { ip netns exec ue1 ip -4 addr show tun_srsue 2>/dev/null | grep -q 10.45.1.2 && ping -c 3 -W 3 10.45.1.2 >/dev/null 2>&1; }
start_single() {
  local k
  for k in 1 2 3; do
    log "  single-UE start, attempt $k"
    run bash "$W/restart_testbed.sh" 2>&1 | tail -n 4 | sed 's/^/    /'
    [ "$DRY" = 1 ] && return 0
    single_ok && { log "  single UE attached"; return 0; }
    pkill -9 -x gnb; pkill -9 -x srsue; sleep 5
  done
  return 1
}
D_single() {
  run "$M/start_mue.sh" stop
  [ "$DRY" = 1 ] || { pkill -f "iperf3 -s -p 530" ; sleep 3; }
  start_single || { log "  single-UE setup FAILED 3 times"; note "Phase 3 single-UE setup failed 3 times; Phase 3 skipped" "see overnight.log"; return 1; }
  if [ "$DRY" != 1 ]; then
    local n0 t0; n0=$(grep -a -c "Scheduler cell" /tmp/gnb.log); t0=$(date +%s.%N)
    sleep 60; local n1; n1=$(grep -a -c "Scheduler cell" /tmp/gnb.log)
    SPEED=$(python3 -c "print(f'{0.25*($n1-$n0)/($(date +%s.%N)-$t0):.3f}')")
    log "  single-UE emulation speed (idle): ${SPEED}x real time (earlier healthy ~0.87x)"
  fi
  local out; out=$(cd "$P3" && run ./run_e6.sh capacity 2>&1); echo "$out" | tail -n 3 | sed 's/^/    /'
  local probe; probe=$(echo "$out" | grep -o -E "CAPACITY: median [0-9.]+" | awk '{print $3}')
  [ "$DRY" = 1 ] && probe=37.4
  if [ -z "$probe" ]; then CAP=24; DEC="probe failed -> cap 24 (default)"
  else CAP=$(python3 -c "p=$probe; print(24 if abs(p/37.4-1)<=0.10 else round(24*p/37.4,1))")
       DEC="burst probe $probe Mbps vs earlier 37.4 -> $( [ "$CAP" = 24 ] && echo 'within 10 %, cap 24' || echo "changed, cap 24 x $probe/37.4 = $CAP")"
  fi
  log "  capacity decision: $DEC"
  [ "$DRY" = 1 ] || printf "single-UE speed: %sx real time\n%s\n" "${SPEED:-?}" "$DEC" > "$F/phase3_capacity.txt"
  note "Phase 3 single-UE capacity: $DEC (speed ${SPEED:-?}x)" "Rule: probe within 37.4 +-10 % -> 24, else scale 24 by the ratio"
}

# ---------------------------------------------------------------- E: cross traffic + closed loop seeds 3 4
ensure_single() { single_ok && return 0; log "  UE not reachable -> restarting single-UE setup"; start_single; }
E_cross() {
  [ -e "$P3/cross_traffic/manifest.csv" ] && { log "  $P3/cross_traffic exists already - moving it aside (not deleting)"; [ "$DRY" = 1 ] || mv "$P3/cross_traffic" "$P3/cross_traffic_prev_$(date +%H%M%S)"; }
  ensure_single || return 1
  (cd "$P3" && run ./run_cross_traffic.sh "${CAP:-24}" 6 "1 2")
}
E_closed() {
  [ -e "$P3/closed_loop/manifest.csv" ] && { log "  $P3/closed_loop exists already - moving it aside (not deleting)"; [ "$DRY" = 1 ] || mv "$P3/closed_loop" "$P3/closed_loop_prev_$(date +%H%M%S)"; }
  ensure_single || return 1
  (cd "$P3" && run ./run_closed_loop.sh "${CAP:-24}" 6 "3 4")
}

# ---------------------------------------------------------------- F: analyses with the stack stopped
F_analysis() {
  run "$M/start_mue.sh" stop
  [ "$DRY" = 1 ] || { pkill -x gnb; pkill -x srsue; sleep 5; }
  (cd "$E" && run $PYA e7_analysis.py --canon canonical --out results) > "$F/e7_analysis.log" 2>&1; local rc=$?
  [ "$DRY" = 1 ] || tail -n 30 "$F/e7_analysis.log" | sed 's/^/  /'
  (cd "$E" && run python3 e7_report.py --results results --labels results/labels_per_run.csv --manifest runs/manifest.csv --md "$F/E7_RESULTS.md") > "$F/e7_report.log" 2>&1
  local g; g=$(ls -d "$E"/runs/e7_*/ 2>/dev/null | head -1)
  (cd "$E" && run python3 xapp_lite_multi.py --replay "${g}gnb.log" --pkg "$W/e6_tools/testbed_live_stall_kpm" --out results/xapp_multi_replay.csv \
       --alarm-file /tmp/xm_replay.json) > "$F/xapp_lite_multi_latency.txt" 2>&1
  [ "$DRY" = 1 ] || tail -n 1 "$F/xapp_lite_multi_latency.txt" | sed 's/^/  /'
  for d in cross_traffic closed_loop; do [ -d "$P3/$d" ] && run python3 "$P3/closed_loop_analysis.py" "$P3/$d" | sed 's/^/  /'; done
  return $rc
}

# ---------------------------------------------------------------- G: package
G_package() {
  [ "$DRY" = 1 ] && { log "  (dry) would zip e7, cross_traffic, closed_loop_s34, multi_ue_setup into $F"; return 0; }
  (cd "$M" && zip -q -r "$F/e7.zip" e7/runs e7/canonical e7/results e7/trial2 e7/trial3 e7/trial4 e7/trial5 e7/*.py e7/*.sh -x '*.pyc')
  [ -d "$P3/cross_traffic" ] && (cd "$P3" && zip -q -r "$F/cross_traffic.zip" cross_traffic run_cross_traffic.sh udp_load.py)
  [ -d "$P3/closed_loop" ] && (cd "$P3" && zip -q -r "$F/closed_loop_s34.zip" closed_loop run_closed_loop.sh udp_load.py)
  (cd "$W" && zip -q -r "$F/multi_ue_setup.zip" multi_ue/start_mue.sh multi_ue/configs multi_ue/configs_baseline multi_ue_broker.py \
      multi_ue/attempts/attach_log.csv multi_ue/README_MULTI_UE.md multi_ue/traffic_test.sh multi_ue/mem_log.sh multi_ue/mem_summary.py \
      multi_ue/timescale.py multi_ue/check_attempt.py multi_ue/run_overnight.sh multi_ue/finalize_summary.py)
  python3 "$M/finalize_summary.py"
  chown -R $U: "$F" "$E" "$P3" "$M/attempts" 2>/dev/null
  ls -la "$F" | sed 's/^/  /'
}

H_done() {
  [ "$DRY" = 1 ] && { log "  (dry) would write $F/DONE.txt"; return 0; }
  {
    echo "Overnight pipeline finished: $(ts)"
    echo "1. E7 attempts: $(($(grep -c '' $E/runs/manifest.csv) - 1)), valid seeds: $(awk -F, 'NR>1 && $3=="ok"{print $2}' $E/runs/manifest.csv | sort -u | wc -l)/10"
    echo "2. E7 check (FINAL/e7_check.md): $(grep -c 'ALL_OK\*\*: PASS' $F/e7_check.md 2>/dev/null) runs ALL_OK PASS of $(grep -c 'ALL_OK' $F/e7_check.md 2>/dev/null)"
    echo "3. E7 analysis: $(grep -m1 'windows' $F/e7_analysis.log 2>/dev/null | cut -c1-150)"
    echo "4. E7 results table: FINAL/E7_RESULTS.md ($( [ -s $F/E7_RESULTS.md ] && echo written || echo MISSING))"
    echo "5. Phase 3 capacity: $(tail -n 1 $F/phase3_capacity.txt 2>/dev/null)"
    echo "6. Cross traffic runs: $(($(grep -c '' $P3/cross_traffic/manifest.csv 2>/dev/null || echo 1) - 1)) (FINAL/cross_traffic.zip)"
    echo "7. Closed loop seeds 3 4 runs: $(($(grep -c '' $P3/closed_loop/manifest.csv 2>/dev/null || echo 1) - 1)) (FINAL/closed_loop_s34.zip)"
    echo "8. Live per-UE predictor: $(tail -n 1 $F/xapp_lite_multi_latency.txt 2>/dev/null | cut -c1-160)"
    echo "9. Failed steps: $(grep -c 'END rc=[1-9]' $F/overnight.log 2>/dev/null) (see FINAL/overnight.log)"
    echo "10. Details and decisions: FINAL/RESULTS_SUMMARY.md"
  } > "$F/DONE.txt"
  chown $U: "$F/DONE.txt"; cat "$F/DONE.txt"
}

[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)"; exit 1; }
log "run_overnight_v3.sh start (DRY=$DRY), pid $$"
step A_wait_e7 A_wait
step B_validate_retry B_retry
step C_convert_check C_convert_check
step D_single_ue_setup D_single
step E1_cross_traffic E_cross
step E2_closed_loop_s34 E_closed
step F_analysis F_analysis
step G_package G_package
step H_done H_done
log "run_overnight.sh finished"
