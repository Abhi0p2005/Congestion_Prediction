# Closed-loop experiment: predict -> act

Question: if the live model warns "a stall starts within 1 s" and the sender backs off, do users see fewer stalls
than with no control, with reacting after the stall is visible, or with a simple buffer rule?

Same setup as the E6 collections (single UE, gNB metrics every 250 ms to /tmp/gnb.log). One extra package:
    pip install onnxruntime numpy

Run (about 55 min, nothing else on the VM meanwhile):
    sudo ./run_closed_loop.sh 24 6 "1 2"

What it does
- starts xapp_lite.py (the live predictor = our xApp logic) on /tmp/gnb.log with the 6-KPM stall model
  (testbed_live_stall_kpm). It writes /tmp/congestion_alarm and closed_loop/xapp_predictions.csv (dashboard feed).
- 8 runs of 6 min: controllers none / predictive / reactive / bufrule, 2 traffic seeds, interleaved order.
  Every controller uses the same back-off (halve rate, recover slowly); only WHEN it fires differs.
- at the end it saves the matching part of the gNB log and prints a summary table.

Send back: the whole closed_loop/ folder (zip it). That is all we need.

Quick checks while it runs
- `cat /tmp/congestion_alarm` changes every ~250 ms (first number 0/1 = alarm, second = probability)
- `tail closed_loop/xapp_lite.log` shows "report N: p=..." lines
If the alarm file does not appear within 20 s: the predictor is not seeing the log -> send xapp_lite.log.

## Second run: fixed speed-limit baseline (about 40 min)
Checks that the predictive controller does not win only because it sends less.
    sudo ./run_static_cap.sh 24 6 "14 16 18" "1 2"
Send back: the whole static_cap/ folder (zip it).

## Third run: changing capacity (about 55 min)
A second, uncontrolled stream to the same UE switches on and off, so the capacity left for our stream keeps changing.
    sudo ./run_cross_traffic.sh 24 6 "1 2"
Send back: the whole cross_traffic/ folder (zip it).
