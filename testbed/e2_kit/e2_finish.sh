#!/usr/bin/env bash
# 26 Nov: wait for e2_collect_resume_v2.sh -> mark the 2 runs hit by the controller CSV race invalid (manifest backed up)
# -> re-run exactly those pairs with the fixed controller -> analysis + FINAL_e2.zip (e2_after.sh).
K=/home/oran/Desktop/oran-work/e2_kit; F=/home/oran/Desktop/oran-work/FINAL
log() { echo "[$(date '+%F %T')] $*"; }
log "waiting for e2_collect_resume_v2.sh"
while pgrep -f "e2_collect_resume_v[2].sh" >/dev/null; do sleep 30; done
cp -n "$K/runs/manifest.csv" "$K/runs/manifest.before_race_fix.csv"
python3 - "$K/runs/manifest.csv" <<'PY'
import csv, sys
p = sys.argv[1]; rows = list(csv.DictReader(open(p))); hdr = list(rows[0].keys())
for r in rows:
    if r["run"] in ("e2_s3_hybrid", "e2_s4_reactive") and r["status"] == "ok":
        r["status"] = "invalid_controller_csv_race"
w = csv.DictWriter(open(p, "w", newline=""), fieldnames=hdr); w.writeheader(); w.writerows(rows)
print("marked invalid:", [r["run"] for r in rows if r["status"] == "invalid_controller_csv_race"])
PY
log "re-running the 2 pairs with the fixed controller"
PAIRS="3:hybrid:3 4:reactive:5" "$K/e2_collect_resume_v2.sh" >> "$F/e2_collect_rerun.log" 2>&1
log "re-runs finished: $(grep -E 'done:|SKIP' "$F/e2_collect_rerun.log" | tail -n 2 | tr '\n' ' ')"
exec "$K/e2_after.sh"
