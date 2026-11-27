#!/usr/bin/env bash
# Constant-rate UDP test to all attached UEs at the same time, with CPU sampling and a health summary.
#   sudo ./traffic_test.sh <N_UES> <MBPS_PER_UE> <MINUTES> <label>
# Uses the run folder written by start_mue.sh (/tmp/mue_current_run). Output: <run>/traffic_<label>/
# Rates are WALL-CLOCK Mbps (with SLOW_DOWN=s the gNB reports s x this rate per emulated second).
set -u
N=$1; R=$2; MIN=$3; LABEL=$4
HERE=$(cd "$(dirname "$0")" && pwd)
T=/home/oran/Desktop/oran-work/e6_tools/udp_load.py
RUN=$(cat /tmp/mue_current_run)
OUT=$RUN/traffic_$LABEL; mkdir -p "$OUT"; chown "${SUDO_USER:-root}": "$OUT"
GL0=$(stat -c %s /tmp/gnb.log)                     # gNB log offset at the start of the test
for i in $(seq 1 "$N"); do : > /tmp/ue${i}_console.mark; wc -l < /tmp/ue${i}_console.log > /tmp/ue${i}_console.mark; done

rm -f /tmp/mem_log.stop
STOP_FILE=/tmp/mem_log.stop "$HERE/mem_log.sh" "$OUT/mem.csv" 30 &   # memory every 30 s, whole test
for i in $(seq 1 "$N"); do
  ip netns exec "ue$i" python3 -u $T recv --port $((5200 + i)) --out "$OUT/udp_recv_ue$i.csv" > "$OUT/recv_ue$i.console" 2>&1 &
done
sleep 2
for i in $(seq 1 "$N"); do
  sudo -u "${SUDO_USER:-root}" python3 -u $T send --dst 10.45.1.$((i + 1)) --port $((5200 + i)) --cap "$R" \
    --low 100 100 --high 100 100 --dur 30 30 --minutes "$MIN" --seed "$i" --control none \
    --out "$OUT/udp_send_ue$i.csv" > "$OUT/send_ue$i.console" 2>&1 &
done
# CPU sampling every 5 s while the senders run
( echo "t,gnb_cpu,srsue_cpu_list,broker_cpu,load1"
  while pgrep -f "udp_loa[d].py send" >/dev/null; do
    snap=$(top -b -n1 -d 0.5 -w 200)
    g=$(echo "$snap" | awk '$12=="gnb"{print $9}' | head -1)
    u=$(echo "$snap" | awk '$12=="srsue"{printf "%s ", $9}')
    b=$(echo "$snap" | awk '$12=="python3"{print $9}' | sort -rn | head -1)
    echo "$(date +%T),$g,$u,$b,$(cut -d' ' -f1 /proc/loadavg)"
    sleep 5
  done ) > "$OUT/cpu.csv"
sleep 3
pkill -f "udp_loa[d].py recv"; touch /tmp/mem_log.stop; sleep 1

tail -c +$((GL0 + 1)) /tmp/gnb.log > "$OUT/gnb.log"
for i in $(seq 1 "$N"); do tail -n +$(( $(cat /tmp/ue${i}_console.mark) + 1 )) /tmp/ue${i}_console.log > "$OUT/ue${i}_console.log"; done
{
  echo "test: N=$N rate/UE=$R Mbps wall, $MIN min, $(cat "$RUN"/try*/settings.txt | tail -1)"
  python3 "$HERE/check_attempt.py" "$OUT" "$OUT/gnb.log"
  echo "gNB warnings/errors (by message):"
  grep -a -E "\] \[[WE]\] " "$OUT/gnb.log" | sed -E 's/^[^ ]+ //; s/\[ *[0-9.]+\]//; s/0x[0-9a-f]+/0x?/g; s/[0-9]+(\.[0-9]+)?(ms|usec|us)/N\2/g' | cut -c1-140 | sort | uniq -c | sort -rn | head -12
  echo "UE console events:"; for i in $(seq 1 "$N"); do echo "  UE$i: $(grep -i -E 'release|rlf|radio link|attach|random access|PDU' "$OUT/ue${i}_console.log" | tr '\n' '|' | cut -c1-300)"; done
  echo "CPU (median over samples): gnb $(cut -d, -f2 "$OUT/cpu.csv" | tail -n +2 | sort -n | awk '{a[NR]=$1}END{print a[int((NR+1)/2)]}')%," \
       "broker $(cut -d, -f4 "$OUT/cpu.csv" | tail -n +2 | sort -n | awk '{a[NR]=$1}END{print a[int((NR+1)/2)]}')%," \
       "srsue $(cut -d, -f3 "$OUT/cpu.csv" | tail -n +2 | head -3 | tr '\n' ';'), load1 max $(cut -d, -f5 "$OUT/cpu.csv" | tail -n +2 | sort -n | tail -1), nproc $(nproc)"
  echo "memory (MB): $(python3 "$HERE/mem_summary.py" "$OUT/mem.csv")"
  python3 "$HERE/timescale.py" "$OUT/gnb.log"
  echo "status after test: $("$HERE/start_mue.sh" status)"
} | tee "$OUT/summary.txt"
chown -R "${SUDO_USER:-root}": "$OUT"
