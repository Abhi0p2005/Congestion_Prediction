#!/usr/bin/env bash
# Waits for e2_collect.sh to finish, then: analysis (stack already stopped) -> FINAL/E2_RESULTS.md -> FINAL/FINAL_e2.zip.
#   sudo setsid -f nohup ./e2_after.sh > ../FINAL/e2_after.log 2>&1 < /dev/null
W=/home/oran/Desktop/oran-work; K=$W/e2_kit; F=$W/FINAL
log() { echo "[$(date '+%F %T')] $*"; }
log "waiting for e2_collect.sh"
while pgrep -f "e2_collec[t].sh" >/dev/null; do sleep 30; done
log "collection finished: $(tail -n 1 $F/e2_collect.log)"
pgrep -x gnb >/dev/null && { log "gNB still running - stopping the stack before the analysis"; $W/multi_ue/start_mue.sh stop >/dev/null 2>&1; }
python3 "$K/e2_analysis.py" > "$F/e2_analysis.log" 2>&1; log "e2_analysis rc=$? -> FINAL/E2_RESULTS.md"
( cd "$W" && zip -q -r "$F/FINAL_e2.zip" \
    e2_kit/runs e2_kit/e2_results e2_kit/e2_victim_model e2_kit/udp_load.py e2_kit/udp_load_diff_vs_conf.txt e2_kit/e2_controller.py \
    e2_kit/e2_collect.sh e2_kit/e2_analysis.py e2_kit/e2_after.sh e2_kit/smoke2 \
    e2_multi multi_ue/configs_e2 multi_ue/e7/e2_victim_model.py multi_ue/e7/results_e2model e2_test \
    FINAL/E2_RESULTS.md FINAL/e2_collect.log FINAL/e2_analysis.log FINAL/e2_victim_model.log FINAL/e2_smoke.log FINAL/e2_smoke2.log 2>/dev/null
  cd /home/oran/oran-sc-ric/xApps/python && zip -q "$F/FINAL_e2.zip" e2_actuator.py )
chown -R oran: "$F" "$K"
log "FINAL_e2.zip: $F/FINAL_e2.zip ($(du -h $F/FINAL_e2.zip | cut -f1))"
