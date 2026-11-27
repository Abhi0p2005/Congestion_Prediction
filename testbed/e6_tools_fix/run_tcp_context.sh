#!/usr/bin/env bash
# TCP context (25 Nov): what a standard congestion control achieves on the SAME changing-capacity cell.
# For each seed and congestion control: the same uncontrolled cross-traffic bursts as run_cross_traffic.sh (udp_load.py
# cross --seed s, 6-10 Mbps ON/OFF, port 5202), plus ONE greedy TCP flow host -> UE (iperf3 client on the host sends,
# server in netns ue1) for 6 min, while the host pings the UE at 4 Hz.
# Before each run: 30 s of idle pings (base RTT).
# Usage: sudo ./run_tcp_context.sh [seeds="1 2"] [ccs="cubic bbr"] [minutes=6]   -> tcp_context/
set -u
SEEDS=${1:-"1 2"}; CCS=${2:-"cubic bbr"}; MIN=${3:-6}
UE_NS=ue1; UE_IP=10.45.1.2; XPORT=5202; TPORT=5301
DIR=$(cd "$(dirname "$0")" && pwd); TOOL="python3 $DIR/udp_load.py"; OUT=$DIR/tcp_context
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
[ -e "$OUT/manifest.csv" ] && { echo "$OUT/manifest.csv exists - refusing to overwrite"; exit 1; }
mkdir -p "$OUT"
modprobe tcp_bbr 2>/dev/null
AV=$(sysctl -n net.ipv4.tcp_available_congestion_control)
echo "available congestion controls: $AV" | tee "$OUT/cc_available.txt"
RUN_CCS=""; for c in $CCS; do echo " $AV " | grep -q " $c " && RUN_CCS="$RUN_CCS $c" || echo "NOTE: $c not available - skipped" | tee -a "$OUT/cc_available.txt"; done
ip netns exec $UE_NS ip addr | grep -q "$UE_IP" || { echo "UE not attached"; exit 1; }
echo "run,seed,cc,t_start_unix,t_end_unix,iperf_json,ping_txt,base_ping_txt,cross_csv,cross_recv_csv" > "$OUT/manifest.csv"
for s in $SEEDS; do for cc in $RUN_CCS; do
  run="tcp_s${s}_${cc}"; echo "=== $run ($MIN min, cross traffic on)"
  ping -D -i 0.25 -c 120 -W 2 $UE_IP > "$OUT/${run}_base_ping.txt" 2>&1
  ip netns exec $UE_NS iperf3 -s -p $TPORT -1 > "$OUT/${run}_iperf_server.txt" 2>&1 & SPID=$!
  ip netns exec $UE_NS $TOOL recv --port $XPORT --out "$OUT/${run}_crossrecv.csv" > /dev/null 2>&1 & XRPID=$!
  sleep 2
  t0=$(date +%s.%N)
  $TOOL cross --dst $UE_IP --port $XPORT --minutes "$MIN" --seed $s --out "$OUT/${run}_cross.csv" > /dev/null 2>&1 & CPID=$!
  ping -D -i 0.25 -W 2 -w $(( MIN * 60 + 5 )) $UE_IP > "$OUT/${run}_ping.txt" 2>&1 & PPID_=$!
  iperf3 -c $UE_IP -p $TPORT -t $(( MIN * 60 )) -C $cc -J > "$OUT/${run}_iperf.json" 2> "$OUT/${run}_iperf.err"
  t1=$(date +%s.%N)
  kill $CPID $PPID_ 2>/dev/null; sleep 1; kill $XRPID $SPID 2>/dev/null
  echo "$run,$s,$cc,$t0,$t1,${run}_iperf.json,${run}_ping.txt,${run}_base_ping.txt,${run}_cross.csv,${run}_crossrecv.csv" >> "$OUT/manifest.csv"
  python3 -c "import json;j=json.load(open('$OUT/${run}_iperf.json'));print('   goodput', round(j['end']['sum_received']['bits_per_second']/1e6,2),'Mbit/s')" 2>/dev/null
  sleep 20
done; done
echo "done: $OUT"
