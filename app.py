import asyncio
import json
import time
from typing import Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="Digital Inclinometer V3")

browser_clients: Set[WebSocket] = set()
esp32_client = None
latest = {
    "type": "status",
    "connected": False,
    "pitch": 0.0,
    "roll": 0.0,
    "move": False,
    "stationary": False,
    "vib": False,
    "accel_rms": 0.0,
    "received_at": 0.0,
}
data_lock = asyncio.Lock()


@app.get("/")
async def index():
    return HTMLResponse(HTML)


@app.get("/api/status")
async def status():
    age = time.time() - latest["received_at"] if latest["received_at"] else None
    return JSONResponse({
        "esp32_connected": esp32_client is not None,
        "data_age_seconds": age,
        "latest": latest,
    })


@app.websocket("/ws/esp32")
async def esp32_socket(ws: WebSocket):
    global esp32_client
    await ws.accept()
    esp32_client = ws
    latest["connected"] = True
    await broadcast({"type": "connection", "connected": True})
    try:
        while True:
            raw = await ws.receive_text()
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if payload.get("type") != "data":
                continue

            clean = {
                "type": "data",
                "t": payload.get("t", 0),
                "pitch": float(payload.get("pitch", 0.0)),
                "roll": float(payload.get("roll", 0.0)),
                "gyro": float(payload.get("gyro", 0.0)),
                "move": bool(payload.get("move", False)),
                "stationary": bool(payload.get("stationary", False)),
                "vib": bool(payload.get("vib", False)),
                "accel_rms": float(payload.get("accel_rms", 0.0)),
                "received_at": time.time(),
            }
            latest.update(clean)
            latest["connected"] = True
            latest["received_at"] = time.time()
            await broadcast(clean)
    except WebSocketDisconnect:
        pass
    finally:
        if esp32_client is ws:
            esp32_client = None
            latest["connected"] = False
            await broadcast({"type": "connection", "connected": False})


@app.websocket("/ws/browser")
async def browser_socket(ws: WebSocket):
    await ws.accept()
    browser_clients.add(ws)
    await ws.send_json({"type": "snapshot", **latest})
    try:
        while True:
            command = await ws.receive_text()
            if command in ("ZERO", "CALIBRATE") and esp32_client is not None:
                await esp32_client.send_text(command)
    except WebSocketDisconnect:
        pass
    finally:
        browser_clients.discard(ws)


async def broadcast(message):
    dead = []
    for client in list(browser_clients):
        try:
            await client.send_json(message)
        except Exception:
            dead.append(client)
    for client in dead:
        browser_clients.discard(client)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Digital Inclinometer V3</title>
<style>
:root{color-scheme:dark;--bg:#080d16;--panel:#111a28;--panel2:#0d1521;--line:#243449;--muted:#8da2ba;--text:#e8f0fa;--cyan:#43c8ee;--green:#47d7a0;--amber:#ffbd59;--red:#ff6b75}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 20% -10%,#18314b 0,transparent 42%),var(--bg);color:var(--text);font:14px/1.45 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.wrap{max-width:1400px;margin:auto;padding:24px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;margin-bottom:20px}.brand{display:flex;align-items:center;gap:12px}.mark{width:42px;height:42px;border:1px solid #2e6884;border-radius:12px;display:grid;place-items:center;color:var(--cyan);font-size:22px;background:#102638}.eyebrow{color:var(--cyan);font-size:10px;letter-spacing:2px;font-weight:700}.title{font-size:22px;font-weight:750;letter-spacing:.3px}.sub{color:var(--muted);font-size:12px}.status{display:flex;align-items:center;gap:8px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:#0d1724;color:var(--muted)}.dot{width:8px;height:8px;border-radius:50%;background:var(--amber);box-shadow:0 0 10px currentColor}.dot.on{background:var(--green)}.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:14px}.card{background:linear-gradient(145deg,rgba(19,30,46,.97),rgba(12,20,32,.97));border:1px solid var(--line);border-radius:16px;padding:18px;min-width:0;box-shadow:0 10px 30px #0002}.metric{grid-column:span 3}.wide{grid-column:span 8}.side{grid-column:span 4}.half{grid-column:span 6}.full{grid-column:span 12}.label{color:var(--muted);font-size:11px;letter-spacing:1.4px;font-weight:700}.value{font-size:clamp(30px,4vw,46px);font-weight:750;letter-spacing:-1.5px;margin:7px 0 0;font-variant-numeric:tabular-nums}.unit{font-size:16px;color:var(--muted);letter-spacing:0}.hint{font-size:11px;color:var(--muted);margin-top:3px}.good{color:var(--green)}.cyan{color:var(--cyan)}.amber{color:var(--amber)}.cardhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}.cardtitle{font-size:13px;font-weight:700}.pill{border:1px solid var(--line);border-radius:999px;padding:5px 9px;font-size:10px;color:var(--muted)}.stage{height:270px;display:grid;place-items:center;perspective:700px;overflow:hidden;background:radial-gradient(ellipse,#14283a 0,transparent 68%);border-radius:12px}.cube{width:155px;height:105px;position:relative;transform-style:preserve-3d;transition:transform .08s linear}.face{position:absolute;width:155px;height:105px;border:2px solid var(--cyan);background:linear-gradient(135deg,#1b82aa66,#0a233b99);box-shadow:inset 0 0 25px #34c8ee22}.front{transform:translateZ(35px)}.back{transform:rotateY(180deg) translateZ(35px)}.right{width:70px;transform:rotateY(90deg) translateZ(120px)}.left{width:70px;transform:rotateY(-90deg) translateZ(35px)}.topface{height:70px;transform:rotateX(90deg) translateZ(35px)}.bottom{height:70px;transform:rotateX(-90deg) translateZ(70px)}.axis{position:absolute;width:2px;height:190px;background:#43c8ee55}.chart{width:100%;height:190px;display:block}.legend{display:flex;gap:16px;color:var(--muted);font-size:11px}.key{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;background:var(--cyan)}.key.orange{background:var(--amber)}.states{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.state{background:var(--panel2);border:1px solid var(--line);padding:13px;border-radius:12px}.stateval{font-weight:700;margin-top:5px}.controls{display:flex;flex-wrap:wrap;gap:9px}.btn{border:1px solid #2c5269;background:#10283a;color:#dff7ff;padding:10px 15px;border-radius:10px;font-weight:700;cursor:pointer}.btn:hover{background:#173b52}.btn.primary{background:#087da7;border-color:#159bc7}.btn:disabled{opacity:.4;cursor:not-allowed}.record{background:#301b22;border-color:#70404b}.record.active{background:#67242f;border-color:var(--red)}.foot{display:flex;justify-content:space-between;gap:10px;color:var(--muted);font-size:11px;margin-top:18px}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.bar{height:7px;background:#253449;border-radius:10px;overflow:hidden;margin-top:8px}.bar>i{display:block;height:100%;width:0;background:var(--cyan);border-radius:10px}.small{font-size:12px;color:var(--muted)}@media(max-width:850px){.metric{grid-column:span 6}.wide,.side,.half{grid-column:span 12}.wrap{padding:14px}.title{font-size:18px}.stage{height:220px}}@media(max-width:430px){.metric{grid-column:span 6}.states{grid-template-columns:1fr}.top{align-items:flex-start}.status{font-size:11px}}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="brand"><div class="mark">⌁</div><div><div class="eyebrow">INSTRUMENTATION / IMU-01</div><div class="title">DIGITAL INCLINOMETER <span class="cyan">V3</span></div><div class="sub">Six-axis motion measurement console</div></div></div>
    <div class="status"><span id="dot" class="dot"></span><span id="connection">WAITING FOR ESP32</span></div>
  </header>

  <section class="grid">
    <div class="card metric"><div class="label">PITCH</div><div class="value cyan" id="pitch">--.--<span class="unit">°</span></div><div class="hint">Relative angle · longitudinal</div></div>
    <div class="card metric"><div class="label">ROLL</div><div class="value good" id="roll">--.--<span class="unit">°</span></div><div class="hint">Relative angle · transverse</div></div>
    <div class="card metric"><div class="label">VIBRATION RMS</div><div class="value" id="vibration">--<span class="unit"> g</span></div><div class="hint">Acceleration variation</div></div>
    <div class="card metric"><div class="label">ANGULAR BIAS</div><div class="value" id="gyro">--<span class="unit"> °/s</span></div><div class="hint">Startup gyro offset magnitude</div></div>

    <div class="card wide">
      <div class="cardhead"><div class="cardtitle">3D ORIENTATION</div><span class="pill" id="orientation">WAITING FOR DATA</span></div>
      <div class="stage"><div class="cube" id="cube"><div class="face front"></div><div class="face back"></div><div class="face right"></div><div class="face left"></div><div class="face topface"></div><div class="face bottom"></div></div></div>
      <div class="small">Virtual plane rotates from measured pitch and roll. Yaw is not measured by this sensor.</div>
    </div>

    <div class="card side">
      <div class="cardhead"><div class="cardtitle">LIVE STATE</div><span class="pill" id="age">NO DATA</span></div>
      <div class="states">
        <div class="state"><div class="label">MOTION</div><div class="stateval" id="motion">--</div></div>
        <div class="state"><div class="label">STABILITY</div><div class="stateval" id="stable">--</div></div>
        <div class="state"><div class="label">VIBRATION</div><div class="stateval" id="vibstate">--</div></div>
      </div>
      <div style="margin-top:20px"><div class="cardhead"><span class="small">Vibration intensity</span><span class="mono small" id="vibnum">0.0000 g</span></div><div class="bar"><i id="vibbar"></i></div></div>
      <div style="margin-top:22px"><div class="label">INSTRUMENT CONTROLS</div><div class="controls" style="margin-top:10px"><button class="btn primary" id="zero">ZERO ANGLES</button><button class="btn" id="calibrate">CALIBRATE GYRO</button></div><div class="small" style="margin-top:9px">Keep the sensor still during gyro calibration.</div></div>
    </div>

    <div class="card half">
      <div class="cardhead"><div class="cardtitle">ANGLE HISTORY</div><span class="pill">LAST 60 SECONDS</span></div>
      <canvas class="chart" id="angleChart"></canvas><div class="legend"><span><i class="key"></i>Pitch</span><span><i class="key orange"></i>Roll</span></div>
    </div>
    <div class="card half">
      <div class="cardhead"><div class="cardtitle">VIBRATION HISTORY</div><span class="pill">ACCELERATION RMS</span></div>
      <canvas class="chart" id="vibChart"></canvas><div class="legend"><span><i class="key"></i>RMS deviation (g)</span></div>
    </div>

    <div class="card full">
      <div class="cardhead"><div class="cardtitle">MEASUREMENT SESSION</div><span class="pill" id="recordState">NOT RECORDING</span></div>
      <div class="controls"><button class="btn record" id="record">START RECORDING</button><button class="btn" id="export">EXPORT CSV</button><button class="btn" id="clear">CLEAR HISTORY</button></div>
      <div class="foot"><span>Browser-local recording · CSV export</span><span class="mono" id="sampleCount">0 samples</span></div>
    </div>
  </section>
  <footer class="foot"><span>DIGITAL INCLINOMETER V3 · LOCAL NETWORK</span><span class="mono">ESP32 → WebSocket → Mac host</span></footer>
</div>
<script>
const $ = id => document.getElementById(id);
let socket=null, connected=false, recording=false, rows=[];
const historyData=[];
const MAX_POINTS=600;
function setConnection(on){connected=on;$('dot').classList.toggle('on',on);$('connection').textContent=on?'ESP32 CONNECTED':'WAITING FOR ESP32';$('zero').disabled=!on;$('calibrate').disabled=!on;}
function connect(){
  const proto=location.protocol==='https:'?'wss':'ws';
  socket=new WebSocket(`${proto}://${location.host}/ws/browser`);
  socket.onopen=()=>{};
  socket.onclose=()=>{setConnection(false);setTimeout(connect,1500);};
  socket.onerror=()=>socket.close();
  socket.onmessage=e=>{let d;try{d=JSON.parse(e.data)}catch{return}
    if(d.type==='connection'){setConnection(!!d.connected);return}
    if(d.type==='snapshot'){if(d.received_at){update(d)}setConnection(!!d.connected);return}
    if(d.type==='data')update(d);
  };
}
function update(d){
  setConnection(true);
  const p=Number(d.pitch)||0, r=Number(d.roll)||0, v=Number(d.accel_rms)||0;
  $('pitch').innerHTML=`${p>=0?'+':''}${p.toFixed(2)}<span class="unit">°</span>`;
  $('roll').innerHTML=`${r>=0?'+':''}${r.toFixed(2)}<span class="unit">°</span>`;
  $('vibration').innerHTML=`${v.toFixed(4)}<span class="unit"> g</span>`;
  $('gyro').innerHTML=`${(Number(d.gyro)||0).toFixed(2)}<span class="unit"> °/s</span>`;
  $('motion').textContent=d.move?'MOVING':'LOW';
  $('motion').className='stateval '+(d.move?'amber':'good');
  $('stable').textContent=d.stationary?'STABLE':'ACTIVE';
  $('stable').className='stateval '+(d.stationary?'good':'amber');
  $('vibstate').textContent=d.vib?'ELEVATED':'LOW';
  $('vibstate').className='stateval '+(d.vib?'amber':'good');
  $('vibnum').textContent=v.toFixed(4)+' g';
  $('vibbar').style.width=Math.min(100,v*1000)+'%';
  $('vibbar').style.background=d.vib?'var(--amber)':'var(--cyan)';
  $('cube').style.transform=`rotateX(${-p}deg) rotateY(${r}deg)`;
  $('orientation').textContent=`P ${p.toFixed(1)}° / R ${r.toFixed(1)}°`;
  $('age').textContent='LIVE';
  const point={time:Date.now(),pitch:p,roll:r,vib:v};
  historyData.push(point);if(historyData.length>MAX_POINTS)historyData.shift();
  if(recording)rows.push({...point,moving:!!d.move,stationary:!!d.stationary,vibration:!!d.vib});
  $('sampleCount').textContent=rows.length+' samples';
  drawCharts();
}
function drawLine(canvas, series, colors, minOverride=null, maxOverride=null){
  const ctx=canvas.getContext('2d'), w=canvas.clientWidth, h=canvas.clientHeight, dpr=window.devicePixelRatio||1;
  canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);
  const pad={l:38,r:8,t:10,b:22}, pw=w-pad.l-pad.r, ph=h-pad.t-pad.b;
  ctx.strokeStyle='#26374b';ctx.lineWidth=1;ctx.fillStyle='#8da2ba';ctx.font='10px sans-serif';
  for(let i=0;i<=4;i++){let y=pad.t+ph*i/4;ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();}
  let vals=series.flatMap(s=>s.values).filter(Number.isFinite);
  let min=minOverride??(vals.length?Math.min(...vals): -1), max=maxOverride??(vals.length?Math.max(...vals):1);
  if(max-min<0.2){let mid=(max+min)/2;min=mid-.1;max=mid+.1;}
  if(minOverride===null){let extra=(max-min)*.15;min-=extra;max+=extra;}
  ctx.fillText(max.toFixed(2),2,pad.t+5);ctx.fillText(min.toFixed(2),2,h-pad.b);
  series.forEach((s,i)=>{ctx.strokeStyle=colors[i];ctx.lineWidth=1.8;ctx.beginPath();s.values.forEach((v,j)=>{let x=pad.l+(s.values.length<=1?0:j/(s.values.length-1))*pw;let y=pad.t+(max-v)/(max-min)*ph;if(j===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});ctx.stroke();});
}
function drawCharts(){
  const pts=historyData;
  drawLine($('angleChart'),[{values:pts.map(x=>x.pitch)},{values:pts.map(x=>x.roll)}],['#43c8ee','#ffbd59']);
  drawLine($('vibChart'),[{values:pts.map(x=>x.vib)}],['#43c8ee'],0,Math.max(.05,...pts.map(x=>x.vib))*1.15);
}
$('zero').onclick=()=>socket?.readyState===1&&socket.send('ZERO');
$('calibrate').onclick=()=>{if(socket?.readyState===1&&confirm('Keep the sensor completely still. Start gyro calibration?'))socket.send('CALIBRATE');};
$('record').onclick=()=>{recording=!recording;$('record').textContent=recording?'STOP RECORDING':'START RECORDING';$('record').classList.toggle('active',recording);$('recordState').textContent=recording?'RECORDING':'NOT RECORDING';};
$('export').onclick=()=>{if(!rows.length){alert('No recorded samples yet. Start recording first.');return;}const cols=['time','pitch','roll','vib','moving','stationary','vibration'];const csv=[cols.join(','),...rows.map(r=>cols.map(c=>r[c]).join(','))].join('\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.download='inclinometer_measurements.csv';a.click();URL.revokeObjectURL(a.href);};
$('clear').onclick=()=>{historyData.length=0;rows=[];$('sampleCount').textContent='0 samples';drawCharts();};
window.addEventListener('resize',drawCharts);
setConnection(false);connect();drawCharts();
</script>
</body>
</html>"""
