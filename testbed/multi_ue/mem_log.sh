#!/usr/bin/env bash
# Memory sampler: every INTERVAL s, system free/used/swap + RES and swap (VmSwap) per process of interest.
#   sudo ./mem_log.sh <out.csv> [interval_s=30]      (runs until killed, or until STOP_FILE exists)
# Columns are MB. srsue columns are per UE in PID order (= start order = UE1, UE2, UE3).
OUT=$1; IV=${2:-30}
kb2mb(){ awk '{printf "%d", $1/1024}'; }
proc_mem(){  # $1 = pid -> "res_mb,swap_mb"
  local s=/proc/$1/status
  [ -r "$s" ] || { echo ","; return; }
  echo "$(awk '/^VmRSS/{print $2}' "$s" | kb2mb),$(awk '/^VmSwap/{print $2}' "$s" | kb2mb)"
}
echo "time,mem_used,mem_free,mem_avail,buff_cache,swap_used,gnb_res,gnb_swap,ue1_res,ue1_swap,ue2_res,ue2_swap,ue3_res,ue3_swap,broker_res,broker_swap,docker_ctr_mem,dockerd_res,mongod_res,gnome_shell_res,firefox_res_total,tracker_res_total" > "$OUT"
while true; do
  read -r _ tot used free shared bc avail < <(free -m | awk '/^Mem:/')
  sw=$(free -m | awk '/^Swap:/{print $3}')
  g=$(pgrep -x gnb | head -1); gm=$( [ -n "$g" ] && proc_mem "$g" || echo ",")
  ues=""; n=0
  for p in $(pgrep -x srsue | sort -n); do ues="$ues$(proc_mem "$p"),"; n=$((n+1)); done
  while [ $n -lt 3 ]; do ues="$ues,,"; n=$((n+1)); done
  b=$(pgrep -f "multi_ue_broke[r].py" | head -1); bm=$( [ -n "$b" ] && proc_mem "$b" || echo ",")
  dc=$(docker stats --no-stream --format '{{.MemUsage}}' open5gs_5gc 2>/dev/null | awk '{v=$1; if (v ~ /GiB/) {sub("GiB","",v); v*=1024} else {sub("MiB","",v)}; printf "%d", v}')
  dd=$(pgrep -x dockerd | head -1); ddm=$( [ -n "$dd" ] && proc_mem "$dd" | cut -d, -f1)
  mg=$(pgrep -x mongod | head -1); mgm=$( [ -n "$mg" ] && proc_mem "$mg" | cut -d, -f1)
  gs=$(pgrep -x gnome-shell | head -1); gsm=$( [ -n "$gs" ] && proc_mem "$gs" | cut -d, -f1)
  ff=$(ps -eo rss=,comm= | awk '$2 ~ /^(firefox|Isolated|Web|Privileged|WebExtensions|RDD|Socket|Utility|forkserver)/{s+=$1}END{printf "%d", s/1024}')
  tr=$(ps -eo rss,comm | awk '$2 ~ /^tracker/{s+=$1}END{printf "%d", s/1024}')
  echo "$(date +%T),$used,$free,$avail,$bc,$sw,$gm,$ues$bm,$dc,$ddm,$mgm,$gsm,$ff,$tr" >> "$OUT"
  [ -n "${STOP_FILE:-}" ] && [ -e "$STOP_FILE" ] && break
  sleep "$IV"
done
