#!/usr/bin/env python3
"""Live demo dashboard (Python standard library only). http://localhost:8080

Reads demo/live/ (written by demo.sh): mode (single|multi), sd, preds.csv (xapp_lite / xapp_lite_multi predictions),
send_ue<i>.csv / recv_ue<i>.csv (udp_load logs). Serves:
  /              the page (inline SVG charts, polls /api/state every 250 ms)
  /api/state     JSON: per UE live KPMs, p, threshold, alarm, sent/received rate, delay, controller, status line
  /api/control?mode=none|predictive   writes /tmp/demo_control (single mode: the sender switches live)
  /snapshot.html the page with the current state embedded (for headless screenshots)
Usage: python3 dashboard.py [--live DIR] [--port 8080]
"""
import argparse
import csv
import io
import json
import math
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ap = argparse.ArgumentParser()
ap.add_argument("--live", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "live"))
ap.add_argument("--port", type=int, default=8080)
ap.add_argument("--control-file", default="/tmp/demo_control")
A = ap.parse_args()
KPMS = ["cell_util", "dl_cqi", "ul_sinr", "dl_mbps", "ul_mbps", "ul_error_pct", "dl_buffer_bytes"]
NPTS = 120          # predictions shown per UE
NBIN = 240          # traffic bins shown (250 ms wall each = 60 s)


def tail_rows(path, max_bytes=400_000):
    """Last rows of a growing CSV (header from the first line)."""
    try:
        with open(path, "rb") as f:
            header = f.readline().decode(errors="replace").strip().split(",")
            f.seek(0, os.SEEK_END); size = f.tell()
            f.seek(max(len(",".join(header)) + 1, size - max_bytes))
            data = f.read().decode(errors="replace")
    except OSError:
        return []
    lines = data.split("\n")[1:] if size > max_bytes else data.split("\n")
    rows = []
    for r in csv.reader(io.StringIO("\n".join(l for l in lines if l.strip()))):
        if len(r) == len(header) and r[0] != header[0]:
            rows.append(dict(zip(header, r)))
    return rows


def fnum(x):
    try:
        v = float(x)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def corr(a, b):
    n = min(len(a), len(b))
    if n < 8:
        return -1
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a); vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return -1
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def read_text(p, default=""):
    try:
        return open(p).read().strip()
    except OSError:
        return default


def state():
    L = A.live
    mode = read_text(os.path.join(L, "mode"), "single")
    sd = fnum(read_text(os.path.join(L, "sd"), "1")) or 1.0
    control = read_text(A.control_file, "none") if mode == "single" else "none (multi-UE demo: monitoring only)"
    preds = tail_rows(os.path.join(L, "preds.csv"))
    nue = 1 if mode == "single" else 3
    traffic = {}
    for i in range(1, nue + 1):
        s = tail_rows(os.path.join(L, f"send_ue{i}.csv"), 120_000)[-NBIN:]
        r = tail_rows(os.path.join(L, f"recv_ue{i}.csv"), 60_000)[-NBIN - 4:-1]
        rb = {x["bin_abs"]: x for x in r}
        tt = []
        for x in s:
            y = rb.get(x["bin_abs"])
            tt.append(dict(t=fnum(x["t_unix"]), sent=(fnum(x["tx_bytes"]) or 0) * 8 / 0.25 / 1e6,
                           demand=fnum(x["rate_mbps"]), recv=(fnum(y["rx_bytes"]) or 0) * 8 / 0.25 / 1e6 if y else None,
                           delay=fnum(y["mean_delay_ms"]) if y else None, ctl=x.get("control"), m=fnum(x.get("m")),
                           phase=x.get("phase_kind")))
        traffic[i] = tt
    by = {}
    for x in preds:
        key = x.get("rnti", "UE1")
        by.setdefault(key, []).append(x)
    # map RNTI -> UE: srsUE i uses RACH preamble 16i-8, so the gNB hands out C-RNTI 0x4600+i in that order.
    # Verified in all 10 E7 runs and every 3-UE start (whole-run correlation mapping in e7_to_canonical.py).
    # A live correlation is useless here: at saturation all UEs get the same fair share.
    mapping = {}
    for k in by:
        try:
            i = int(k, 16) - 0x4600
        except ValueError:
            i = 1
        mapping[k] = i if 1 <= i <= nue else None
    ues = []
    for k, rows in sorted(by.items()):
        rows = rows[-NPTS:]
        last = rows[-1]
        i = mapping.get(k)
        tt = traffic.get(i, []) if i else []
        recent = [x for x in tt[-8:] if x["recv"] is not None]
        sent = sum(x["sent"] for x in recent) / len(recent) if recent else None
        recv = sum(x["recv"] for x in recent) / len(recent) if recent else None
        delay = next((x["delay"] for x in reversed(tt) if x["delay"] is not None), None)
        p, thr, alarm = fnum(last["p"]), fnum(last["threshold"]), int(float(last["alarm"]))
        ctl_now = tt[-1]["ctl"] if tt else None
        mfac = tt[-1]["m"] if tt else None
        if delay is not None and delay > 200:
            status = f"STALL: packets are waiting {delay:.0f} ms (> 200 ms) - the user would notice."
        elif alarm:
            status = (f"ALARM: the model expects a stall within ~1 s (p = {p:.3f} >= {thr:.4f}). "
                      + (f"The sender backs off (rate factor {mfac:.2f})." if mode == "single" and ctl_now == "predictive"
                         else "No controller acts on it (monitoring only)." ))
        else:
            status = f"OK: no stall expected (p = {p:.4f} < {thr:.4f})" + (f", delay {delay:.0f} ms." if delay is not None else ".")
        ues.append(dict(key=k, ue=f"UE{i}" if i else "UE?", role=read_text(os.path.join(L, f"role_ue{i}"), "") if i else "",
                        p=[fnum(x["p"]) for x in rows], thr=thr, alarm=alarm, alarms=[int(float(x["alarm"])) for x in rows],
                        kpm={c: [fnum(x[c]) for x in rows] for c in KPMS}, last={c: fnum(last[c]) for c in KPMS},
                        sent=sent, recv=recv, delay=delay,
                        tr_sent=[x["sent"] for x in tt], tr_recv=[x["recv"] for x in tt], tr_delay=[x["delay"] for x in tt],
                        tr_demand=[x["demand"] for x in tt], controller=ctl_now, rate_factor=mfac, status=status,
                        age_s=round(time.time() - (fnum(last["wall_unix"]) or 0), 1)))
    return dict(mode=mode, sd=sd, control=control, now=time.time(), ues=ues,
                note=(("dl/ul_mbps are per radio second (emulation x%g slower than real time); RNTI 0x4601/2/3 = UE1/2/3 (attach order)" % sd) if sd != 1 else ""))


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>O-RAN congestion predictor - live</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#0f1419;--panel:#182029;--ink:#e6edf3;--muted:#8b98a5;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--acc:#58a6ff;--acc2:#bc8cff;--grid:#2d3843}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.4 system-ui,sans-serif}
header{padding:12px 16px;display:flex;gap:16px;align-items:center;flex-wrap:wrap;border-bottom:1px solid var(--grid)}
h1{font-size:18px;margin:0}.muted{color:var(--muted)}button{background:var(--panel);color:var(--ink);border:1px solid var(--grid);padding:8px 14px;border-radius:6px;cursor:pointer;font-size:14px}
button.on{border-color:var(--acc);background:#1f3a5a}main{padding:12px 16px;display:grid;gap:12px}
.ue{background:var(--panel);border-radius:10px;padding:12px;border:1px solid var(--grid)}
.status{font-size:16px;font-weight:600;padding:8px 10px;border-radius:6px;margin:6px 0 10px}
.s-ok{background:#12301c;color:var(--ok)}.s-alarm{background:#3a2c0b;color:var(--warn)}.s-stall{background:#3d1416;color:var(--bad)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}
.card{background:#121a22;border-radius:8px;padding:8px}.card h3{margin:0 0 4px;font-size:13px;color:var(--muted);font-weight:500}
.kpms{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}.kpm{background:#121a22;border-radius:6px;padding:6px}
.kpm b{display:block;font-size:18px}.kpm span{color:var(--muted);font-size:12px}svg{width:100%;height:120px;display:block}
.leg{font-size:12px;color:var(--muted)}.leg i{display:inline-block;width:10px;height:3px;margin:0 4px 3px 8px;vertical-align:middle}
</style></head><body>
<header><h1>Congestion predictor - live</h1><span id="mode" class="muted"></span>
<span id="ctlbox"><span class="muted">Controller:</span> <button id="b-none" onclick="setc('none')">none</button> <button id="b-pred" onclick="setc('predictive')">predictive</button></span>
<span id="note" class="muted"></span></header><main id="main"></main>
<script>
const KP=[["cell_util","cell utilisation",2],["dl_cqi","DL CQI",0],["ul_sinr","UL SINR (dB)",1],["dl_mbps","DL rate (Mbit/s)",1],["ul_mbps","UL rate (Mbit/s)",2],["ul_error_pct","UL errors (%)",0],["dl_buffer_bytes","gNB DL buffer (bytes; not a 3GPP KPM)",0]];
function fmt(v,d){return v==null?"-":Number(v).toFixed(d)}
function line(vals,max,col,h,dash){if(!vals.length)return"";const n=vals.length;let p="";vals.forEach((v,i)=>{if(v==null)return;const x=i/(Math.max(n-1,1))*300,y=h-Math.min(v,max)/max*h;p+=(p?"L":"M")+x.toFixed(1)+","+y.toFixed(1)});return `<path d="${p}" fill="none" stroke="${col}" stroke-width="1.8" ${dash?'stroke-dasharray="4 3"':''}/>`}
function hline(v,max,col,h,label){const y=h-Math.min(v,max)/max*h;return `<line x1="0" x2="300" y1="${y}" y2="${y}" stroke="${col}" stroke-dasharray="5 4"/><text x="296" y="${y-3}" fill="${col}" font-size="10" text-anchor="end">${label}</text>`}
function svg(inner,h){return `<svg viewBox="0 0 300 ${h}" preserveAspectRatio="none">${inner}</svg>`}
function mx(arrs,floor){let m=floor;arrs.forEach(a=>a.forEach(v=>{if(v!=null&&v>m)m=v}));return m*1.1}
function draw(s){
 document.getElementById("mode").textContent=(s.mode=="single"?"single UE, real time":"3 UEs (1 victim + 2 aggressors), slow-down x"+s.sd);
 document.getElementById("note").textContent=s.note||"";
 document.getElementById("ctlbox").style.display=s.mode=="single"?"":"none";
 document.getElementById("b-none").className=s.control=="none"?"on":"";document.getElementById("b-pred").className=s.control=="predictive"?"on":"";
 let html="";
 if(!s.ues.length) html='<div class="ue">Waiting for the first predictions (the model needs 10 gNB reports)...</div>';
 s.ues.forEach(u=>{
  const cls=u.status.startsWith("STALL")?"s-stall":u.status.startsWith("ALARM")?"s-alarm":"s-ok";
  const pm=Math.max(u.thr*3,mx([u.p],0.001));
  const rm=mx([u.tr_sent,u.tr_recv,u.tr_demand],1), dm=Math.max(400,mx([u.tr_delay],1));
  html+=`<div class="ue"><b>${u.ue}</b> <span class="muted">${u.role?u.role+" - ":""}${u.key.startsWith("0x")?"RNTI "+u.key+" - ":""}controller in use: ${u.controller||"-"}${u.rate_factor!=null?" (rate factor "+fmt(u.rate_factor,2)+")":""} - data ${u.age_s}s old</span>
  <div class="status ${cls}">${u.status}</div><div class="grid">
  <div class="card"><h3>Model probability p (last ${u.p.length} reports) vs alarm threshold</h3>${svg(line(u.p,pm,"var(--acc2)",120)+hline(u.thr,pm,"var(--warn)",120,"threshold "+fmt(u.thr,4)),120)}
   <div class="leg">p now <b>${fmt(u.p[u.p.length-1],4)}</b> - alarm <b style="color:${u.alarm?'var(--warn)':'var(--ok)'}">${u.alarm?"ON":"off"}</b></div></div>
  <div class="card"><h3>Sent vs received (Mbit/s, last 60 s wall clock)</h3>${svg(line(u.tr_demand,rm,"var(--muted)",120,1)+line(u.tr_sent,rm,"var(--acc)",120)+line(u.tr_recv,rm,"var(--ok)",120),120)}
   <div class="leg"><i style="background:var(--muted)"></i>demand<i style="background:var(--acc)"></i>sent ${fmt(u.sent,1)}<i style="background:var(--ok)"></i>received ${fmt(u.recv,1)}</div></div>
  <div class="card"><h3>Packet delay (ms) - stall above 200 ms</h3>${svg(line(u.tr_delay,dm,"var(--bad)",120)+hline(200,dm,"var(--bad)",120,"200 ms stall"),120)}
   <div class="leg">delay now <b>${fmt(u.delay,0)} ms</b></div></div>
  <div class="card"><h3>Latest report: 6 standard KPMs (+ gNB DL buffer, an input only of the multi-UE model)</h3><div class="kpms">${KP.map(k=>`<div class="kpm"><b>${fmt(u.last[k[0]],k[2])}</b><span>${k[1]}</span></div>`).join("")}</div></div>
  </div></div>`});
 document.getElementById("main").innerHTML=html}
async function poll(){try{const r=await fetch("/api/state");draw(await r.json())}catch(e){}setTimeout(poll,250)}
async function setc(m){await fetch("/api/control?mode="+m);}
if(window.__INIT__){draw(window.__INIT__)}else{poll()}
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            self.send(200, PAGE, "text/html; charset=utf-8")
        elif u.path == "/api/state":
            self.send(200, json.dumps(state()), "application/json")
        elif u.path == "/snapshot.html":
            self.send(200, PAGE.replace("<script>\n", "<script>\nwindow.__INIT__=" + json.dumps(state()) + ";\n", 1), "text/html; charset=utf-8")
        elif u.path == "/api/control":
            m = parse_qs(u.query).get("mode", [""])[0]
            if m in ("none", "predictive"):
                try:                                                  # atomic replace if we own the file
                    tmp = A.control_file + ".tmp"
                    open(tmp, "w").write(m + "\n"); os.replace(tmp, A.control_file)
                except OSError:                                       # sticky /tmp, file owned by root: write in place
                    open(A.control_file, "w").write(m + "\n")
                self.send(200, json.dumps({"control": m}), "application/json")
            else:
                self.send(400, json.dumps({"error": "mode must be none or predictive"}), "application/json")
        else:
            self.send(404, "not found", "text/plain")


if __name__ == "__main__":
    print(f"dashboard: http://localhost:{A.port}  (live dir {A.live})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", A.port), H).serve_forever()
