import os, re, time, json, hashlib, select, socket, socketserver, threading, subprocess
import urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("PORT", 10000))
DATA_DIR = "/tmp/cctv_data"
REC_ROOT = "/tmp/CCTV_Recordings"
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(REC_ROOT, exist_ok=True)

CONF_PATH = os.path.join(DATA_DIR, "config.json")
CAMS_PATH = os.path.join(DATA_DIR, "cameras.json")
GO_YAML = os.path.join(DATA_DIR, "go2rtc.yaml")
FRPS_TOML = os.path.join(DATA_DIR, "frps.toml")

DEFAULT_CONF = {
    "cctv_enabled": True,
    "tg_token": "9046910993:AAEwmnDVeYqY3rDEs-OGI5rr414Ee6yq8-o",
    "terabox_cookie": "",
    "segment_seconds": 300,
    "delete_local_after_cloud": True,
}

DEFAULT_CAMS = [
    {"id": "cam_11", "label": "LT 1 • Ruang Sepatu", "sd": "rtsp://127.0.0.1:18559/live"},
    {"id": "cam_12", "label": "LT 1 • Ruang Tamu",   "sd": "rtsp://admin:Ciencien07@127.0.0.1:18512/onvif2"},
    {"id": "cam_13", "label": "LT 1 • Garasi",       "sd": "onvif://admin:Ciencien07@127.0.0.1:18813?subtype=1"},
    {"id": "cam_21", "label": "LT 2 • Balkon",       "sd": "rtsp://127.0.0.1:18556/live"},
    {"id": "cam_22", "label": "LT 2 • Area Masuk",   "sd": "rtsp://127.0.0.1:18557/live"},
    {"id": "cam_23", "label": "LT 2 • Lorong Gudang","sd": "rtsp://admin:Ciencien07@127.0.0.1:18523/onvif2"},
    {"id": "cam_31", "label": "LT 3 • Gudang",       "sd": "rtsp://127.0.0.1:18558/live"},
]

TERABOX_STATUS = {"connected": False, "uploaded_files": 0, "last_error": ""}

def load_conf():
    c = dict(DEFAULT_CONF)
    if os.path.exists(CONF_PATH):
        try: c.update(json.load(open(CONF_PATH)))
        except Exception: pass
    return c

def save_conf(c):
    json.dump(c, open(CONF_PATH, "w"), indent=2)

def load_cams():
    if not os.path.exists(CAMS_PATH):
        save_cams(DEFAULT_CAMS)
    try: return json.load(open(CAMS_PATH))
    except Exception: return list(DEFAULT_CAMS)

def save_cams(cams):
    json.dump(cams, open(CAMS_PATH, "w"), indent=2)
    lines = ['api:', '  listen: ":1984"', '  origin: "*"', '', 'streams:']
    for c in cams:
        lines.append(f"  {c['id']}_sd: {c['sd']}")
    open(GO_YAML, "w").write("\n".join(lines) + "\n")

def port_open(p):
    try:
        s = socket.create_connection(("127.0.0.1", p), timeout=0.6)
        s.close()
        return True
    except Exception:
        return False

def start_engines():
    open(FRPS_TOML, "w").write('bindPort = 7000\ntransport.protocol = "websocket"\nauth.method = "token"\nauth.token = "YocelynCCTV2026"\n')
    if not port_open(7000):
        subprocess.Popen(["/usr/local/bin/frps", "-c", FRPS_TOML], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists(GO_YAML):
        save_cams(load_cams())
    if not port_open(1984):
        subprocess.Popen(["/usr/local/bin/go2rtc", "-c", GO_YAML], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def restart_go2rtc():
    subprocess.run(["pkill", "-9", "-x", "go2rtc"], stderr=subprocess.DEVNULL)
    time.sleep(0.4)
    start_engines()

def _tb_req(url, cookie, data=None, headers=None):
    hdr = {
        "Cookie": f"ndus={cookie}" if "ndus=" not in cookie else cookie,
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.terabox.com/main",
    }
    if headers: hdr.update(headers)
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdr), timeout=30).read().decode("utf-8", errors="ignore")

def upload_to_terabox(local_path, remote_path, cookie):
    if not cookie or not os.path.exists(local_path) or os.path.getsize(local_path) < 4096:
        return False
    size = os.path.getsize(local_path)
    tpl = _tb_req("https://www.terabox.com/api/gettemplatevariable?fields=%5B%22bdstoken%22%5D", cookie)
    m = re.search(r'"bdstoken"\s*:\s*"([^"]+)"', tpl)
    if not m: return False
    bds = m.group(1)
    TERABOX_STATUS["connected"] = True

    block_size = 4 * 1024 * 1024
    md5_list = []
    with open(local_path, "rb") as f:
        while True:
            chunk = f.read(block_size)
            if not chunk: break
            md5_list.append(hashlib.md5(chunk).hexdigest())

    pre = json.loads(_tb_req(f"https://www.terabox.com/api/precreate?bdstoken={bds}", cookie, urllib.parse.urlencode({
        "path": remote_path, "size": str(size), "isdir": "0", "autoinit": "1", "rtype": "3", "block_list": json.dumps(md5_list)
    }).encode()))
    uploadid = pre.get("uploadid", "")
    if not uploadid: return False

    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    with open(local_path, "rb") as f:
        for idx in range(len(md5_list)):
            chunk = f.read(block_size)
            body = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="blob"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + chunk + f'\r\n--{boundary}--\r\n'.encode()
            up_url = f"https://c-jp.terabox.com/rest/2.0/pcs/superfile2?method=upload&app_id=250528&channel=dubox&clienttype=0&web=1&path={urllib.parse.quote(remote_path)}&uploadid={uploadid}&partseq={idx}"
            _tb_req(up_url, cookie, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})

    crt = json.loads(_tb_req(f"https://www.terabox.com/api/create?bdstoken={bds}", cookie, urllib.parse.urlencode({
        "path": remote_path, "size": str(size), "isdir": "0", "rtype": "3", "uploadid": uploadid, "block_list": json.dumps(md5_list)
    }).encode()))
    if crt.get("errno") == 0:
        TERABOX_STATUS["uploaded_files"] += 1
        return True
    return False

def recorder_worker():
    sem = threading.Semaphore(2)
    active = set()
    def _rec(cam_id, idx):
        time.sleep(idx * 3)
        while True:
            cfg = load_conf()
            cams = {c["id"]: c for c in load_cams()}
            if cam_id not in cams:
                active.discard(cam_id); return
            if cfg.get("cctv_enabled", True) and cfg.get("terabox_cookie", "").strip() and port_open(1984):
                with sem:
                    cname = re.sub(r"[^a-zA-Z0-9_-]", "_", cams[cam_id]["label"])
                    ddir = os.path.join(REC_ROOT, time.strftime("%Y-%m-%d"), cname)
                    os.makedirs(ddir, exist_ok=True)
                    ts = time.strftime("%H-%M-%S")
                    tmp_f = os.path.join(ddir, f".{ts}.tmp.mp4")
                    fin_f = os.path.join(ddir, f"{ts}.mp4")
                    seg = int(cfg.get("segment_seconds", 300))
                    subprocess.run(
                        ["ffmpeg", "-y", "-t", str(seg), "-i", f"http://127.0.0.1:1984/api/stream.mp4?src={cam_id}_sd", "-c", "copy", "-movflags", "+faststart", tmp_f],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=seg + 25
                    )
                    if os.path.exists(tmp_f) and os.path.getsize(tmp_f) > 5000:
                        os.replace(tmp_f, fin_f)
                    elif os.path.exists(tmp_f):
                        os.remove(tmp_f)
            time.sleep(5)

    while True:
        for i, c in enumerate(load_cams()):
            if c["id"] not in active:
                active.add(c["id"])
                threading.Thread(target=_rec, args=(c["id"], i), daemon=True).start()
        time.sleep(10)

def terabox_worker():
    while True:
        cfg = load_conf()
        ck = cfg.get("terabox_cookie", "").strip()
        if ck and os.path.exists(REC_ROOT):
            for root, _, files in os.walk(REC_ROOT):
                for fn in sorted(files):
                    if fn.startswith(".") or not fn.endswith(".mp4"): continue
                    lp = os.path.join(root, fn)
                    if time.time() - os.path.getmtime(lp) < 3: continue
                    rp = "/CCTV_Recordings/" + os.path.relpath(lp, REC_ROOT).replace("\\", "/")
                    try:
                        if upload_to_terabox(lp, rp, ck) and cfg.get("delete_local_after_cloud", True):
                            os.remove(lp)
                    except Exception:
                        time.sleep(8)
        time.sleep(5)

def tg_call(tok, method, data=None):
    try:
        raw = urllib.parse.urlencode(data or {}).encode()
        return json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/{method}", data=raw), timeout=25).read().decode())
    except Exception:
        return None

def signal_hp(path):
    try: urllib.request.urlopen(f"http://127.0.0.1:18090{path}", timeout=3).read()
    except Exception: pass

def telegram_worker():
    last_id = 0
    while True:
        cfg = load_conf()
        tok = cfg.get("tg_token", "").strip()
        if not tok: time.sleep(5); continue
        res = tg_call(tok, "getUpdates", {"offset": last_id + 1, "timeout": 20})
        if res and res.get("ok"):
            for u in res.get("result", []):
                last_id = max(last_id, u["update_id"])
                msg = u.get("message", {})
                txt = (msg.get("text") or "").strip().lower()
                cid = str(msg.get("chat", {}).get("id", ""))
                if not cid: continue
                if txt in ("/on", "/nyala", "on"):
                    cfg["cctv_enabled"] = True; save_conf(cfg)
                    signal_hp("/power?enable=1"); start_engines()
                    tg_call(tok, "sendMessage", {"chat_id": cid, "text": "🟢 CCTV NYALA (Cloud + V380 HP aktif)."})
                elif txt in ("/off", "/mati", "off"):
                    cfg["cctv_enabled"] = False; save_conf(cfg)
                    signal_hp("/power?enable=0")
                    subprocess.run(["pkill", "-9", "-x", "ffmpeg"], stderr=subprocess.DEVNULL)
                    tg_call(tok, "sendMessage", {"chat_id": cid, "text": "🔴 CCTV DIMATIKAN. Ketik /on untuk menyalakan lagi."})
                elif txt == "/sync":
                    signal_hp("/sync-time")
                    tg_call(tok, "sendMessage", {"chat_id": cid, "text": "🕒 Sinkronisasi jam WIB dikirim."})
                elif txt in ("/start", "/status"):
                    st = "🟢 NYALA" if cfg.get("cctv_enabled", True) else "🔴 MATI"
                    hp_ok = "Terhubung ✅" if port_open(18090) else "Offline ⚠️"
                    tg_call(tok, "sendMessage", {"chat_id": cid, "text": f"🛡 YocelynHomeCCTV Cloud\n• Status: {st}\n• Bridge HP: {hp_ok}\n• TeraBox Upload: {TERABOX_STATUS['uploaded_files']} file"})
        time.sleep(2)

HTML_PAGE = r'''<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>YocelynHomeCCTV</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
    body { background: #0b0d12; color: #f1f5f9; font-family: -apple-system, sans-serif; padding-bottom: 72px; }
    header { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; background: #121620; border-bottom: 1px solid #1e2536; position: sticky; top: 0; z-index: 50; }
    .brand { font-weight: 700; font-size: 14.5px; display: flex; align-items: center; gap: 7px; }
    .dot-live { width: 9px; height: 9px; border-radius: 50%; background: #22c55e; box-shadow: 0 0 8px #22c55e; }
    .dot-off { background: #ef4444; box-shadow: 0 0 8px #ef4444; }
    .view-pills { display: flex; gap: 6px; }
    .pill { background: #1c2230; color: #cbd5e1; border: 1px solid #2b3448; border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 600; cursor: pointer; }
    .pill.active { background: #2563eb; color: #fff; border-color: #3b82f6; }
    .cam-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 5px; padding: 5px; }
    @media (min-width: 900px) { .cam-grid { grid-template-columns: repeat(4, 1fr); } }
    .cam-grid.single-view { grid-template-columns: 1fr; }
    .cam-card { position: relative; background: #11141c; border: 2px solid #1e2433; border-radius: 9px; overflow: hidden; aspect-ratio: 16 / 9; cursor: pointer; }
    .cam-card.selected { border-color: #3b82f6; }
    .cam-card video { width: 100%; height: 100%; object-fit: cover; background: #000; display: block; }
    .cam-top { position: absolute; top: 0; left: 0; right: 0; padding: 4px 7px; background: linear-gradient(to bottom, rgba(0,0,0,.85), transparent); font-size: 10.5px; font-weight: 600; pointer-events: none; }
    .cam-stat { position: absolute; bottom: 4px; left: 6px; font-size: 9px; color: #4ade80; background: rgba(0,0,0,.68); padding: 1px 5px; border-radius: 4px; pointer-events: none; }
    .cam-osd-time { position: absolute; bottom: 4px; right: 6px; font-family: monospace; font-size: 9.5px; font-weight: 700; color: #f8fafc; background: rgba(0,0,0,.72); padding: 2px 6px; border-radius: 4px; pointer-events: none; }
    #ptzBox { display: none; position: fixed; bottom: 72px; left: 50%; transform: translateX(-50%); background: rgba(18,22,32,.97); border: 1px solid #2e384d; border-radius: 16px; padding: 13px 16px; z-index: 90; width: 270px; }
    .ptz-head { display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; font-weight: 600; margin-bottom: 10px; color: #93c5fd; }
    .ptz-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; justify-items: center; }
    .ptz-btn { width: 64px; height: 46px; border-radius: 12px; border: 1px solid #334155; background: #1e293b; color: #fff; font-size: 18px; font-weight: 700; cursor: pointer; }
    .bottom-bar { position: fixed; bottom: 0; left: 0; right: 0; background: #121620; border-top: 1px solid #1e2536; display: flex; justify-content: center; padding: 8px 14px 12px; z-index: 80; }
    .ptz-main-btn { width: 100%; max-width: 340px; background: #1e293b; border: 1px solid #334155; color: #f8fafc; border-radius: 12px; padding: 11px 16px; font-size: 14px; font-weight: 700; cursor: pointer; }
    .ptz-main-btn.on { background: #2563eb; border-color: #3b82f6; }
    .set-inp { width: 100%; padding: 9px 10px; border-radius: 9px; border: 1px solid #30374a; background: #0e1016; color: #fff; font-size: 12.5px; margin-bottom: 7px; }
    .cam-item-row { display: flex; align-items: center; justify-content: space-between; background: #0e1016; border: 1px solid #262d3d; border-radius: 9px; padding: 7px 10px; margin-bottom: 6px; font-size: 12px; }
    #toast { position: fixed; top: 56px; left: 50%; transform: translateX(-50%); background: rgba(15,23,42,.96); border: 1px solid #334155; color: #fff; padding: 7px 14px; border-radius: 20px; font-size: 12px; z-index: 300; display: none; }
  </style>
</head>
<body>
  <header>
    <div class="brand"><span class="dot-live" id="statusDot"></span> YocelynHomeCCTV</div>
    <div class="view-pills">
      <button class="pill active" id="btnGridView" onclick="setLayout('grid')">All Cam</button>
      <button class="pill" id="btnSingleView" onclick="setLayout('single')">1 View</button>
      <button class="pill" onclick="openSettings()">⚙️</button>
    </div>
  </header>
  <div id="toast"></div>
  <div id="offOverlay" style="display:none;margin:18px 12px;padding:22px;background:#161922;border:1px solid #7f1d1d;border-radius:14px;text-align:center;">
    <div style="font-size:28px;margin-bottom:8px;">🔴</div>
    <div style="font-size:16px;font-weight:700;">CCTV Sedang Dimatikan</div>
    <div style="font-size:13px;color:#94a3b8;margin-top:6px;">Kirim <strong>/on</strong> di Telegram untuk menyalakan kembali.</div>
  </div>
  <main class="cam-grid" id="camGrid"></main>

  <div id="ptzBox">
    <div class="ptz-head"><span id="ptzLabel">PTZ</span><button onclick="togglePtz()" style="background:#334155;border:none;color:#fff;border-radius:6px;padding:4px 9px;">✕</button></div>
    <div class="ptz-grid">
      <button class="ptz-btn" onclick="sendPtz('zoom_in')">+</button>
      <button class="ptz-btn" onclick="sendPtz('up')">▲</button>
      <button class="ptz-btn" onclick="sendPtz('zoom_out')">−</button>
      <button class="ptz-btn" onclick="sendPtz('left')">◀</button>
      <button class="ptz-btn" style="font-size:11px;color:#94a3b8;" onclick="sendPtz('up')">1-STEP</button>
      <button class="ptz-btn" onclick="sendPtz('right')">▶</button>
      <div></div><button class="ptz-btn" onclick="sendPtz('down')">▼</button><div></div>
    </div>
  </div>

  <nav class="bottom-bar"><button class="ptz-main-btn" id="btnPtz" onclick="togglePtz()">🕹 PTZ</button></nav>

  <div id="settingsModal" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:250;align-items:flex-start;justify-content:center;padding:14px;overflow-y:auto;">
    <div style="background:#161922;border:1px solid #2b3142;border-radius:16px;max-width:420px;width:100%;padding:16px;color:#fff;margin:auto;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <strong>⚙️ Pengaturan CCTV & TeraBox</strong>
        <button onclick="document.getElementById('settingsModal').style.display='none'" style="background:#262b38;border:none;color:#fff;border-radius:8px;padding:6px 10px;">✕</button>
      </div>
      <div style="font-size:12px;color:#93c5fd;font-weight:700;margin-bottom:6px;">➕ Tambah CCTV</div>
      <input id="newLabel" class="set-inp" placeholder="Nama Kamera (contoh: LT 1 • Teras)" />
      <input id="newUrl" class="set-inp" placeholder="URL Stream (rtsp://...)" />
      <button onclick="addCam()" style="width:100%;padding:9px;border:none;border-radius:9px;background:#2563eb;color:#fff;font-weight:700;margin-bottom:12px;">+ Tambah Kamera</button>
      <div id="camList" style="max-height:160px;overflow-y:auto;margin-bottom:12px;"></div>
      <div style="font-size:12px;color:#9aa4bf;margin-bottom:6px;">☁️ Cookie TeraBox (<code>ndus</code>):</div>
      <input id="inpNdus" class="set-inp" placeholder="Tempel cookie ndus TeraBox..." />
      <button onclick="saveTb()" style="width:100%;padding:9px;border:none;border-radius:9px;background:#0284c7;color:#fff;font-weight:600;margin-bottom:6px;">Simpan Cookie TeraBox</button>
      <div id="tbTxt" style="font-size:11.5px;color:#38bdf8;margin-bottom:10px;"></div>
      <button onclick="fetch('/api/sync-time');toast('🕒 Sinkronisasi jam dikirim')" style="width:100%;padding:9px;border:none;border-radius:9px;background:#059669;color:#fff;font-weight:600;">🕒 Sinkronkan Jam Semua Kamera</button>
    </div>
  </div>

  <script>
    let CAMS = [], selId = "", layout = "grid", conns = {}, powerOn = true;
    function toast(m){ const t=document.getElementById("toast"); t.textContent=m; t.style.display="block"; clearTimeout(t._t); t._t=setTimeout(()=>t.style.display="none",2200); }
    function wibNow(){ const d=new Date(Date.now()+7*3600000), p=n=>String(n).padStart(2,"0"); return `${p(d.getUTCDate())}/${p(d.getUTCMonth()+1)}/${d.getUTCFullYear()} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`; }
    setInterval(()=>{ const t=wibNow(); document.querySelectorAll(".cam-osd-time").forEach(e=>e.textContent=t); },1000);

    async function init(){
      const r = await fetch("/api/cameras").then(x=>x.json());
      CAMS = r.cameras || [];
      if(!CAMS.find(x=>x.id===selId)) selId = CAMS[0]?.id || "";
      const g = document.getElementById("camGrid"); g.innerHTML = "";
      CAMS.forEach((c,i)=>{
        const d = document.createElement("div");
        d.className = "cam-card" + (c.id===selId?" selected":""); d.id = "card_"+c.id;
        d.onclick = ()=>selectCam(c.id);
        d.innerHTML = `<video id="vid_${c.id}" autoplay playsinline muted></video><div class="cam-top">${c.label}</div><div class="cam-stat" id="st_${c.id}">Menghubungkan...</div><div class="cam-osd-time">${wibNow()}</div>`;
        g.appendChild(d);
        setTimeout(()=>connectMSE(c.id), i*150);
      });
      selectCam(selId);
    }

    function selectCam(id){
      selId = id;
      CAMS.forEach(c=>{
        const el = document.getElementById("card_"+c.id);
        if(!el) return;
        el.classList.toggle("selected", c.id===id);
        el.style.display = (layout==="single" && c.id!==id) ? "none" : "block";
      });
      const o = CAMS.find(x=>x.id===id);
      document.getElementById("ptzLabel").textContent = "PTZ • " + (o?o.label:id);
    }
    function setLayout(m){ layout=m; document.getElementById("camGrid").classList.toggle("single-view",m==="single"); document.getElementById("btnGridView").classList.toggle("active",m==="grid"); document.getElementById("btnSingleView").classList.toggle("active",m==="single"); selectCam(selId); }

    function connectMSE(camId){
      if(!powerOn || !camId) return;
      const v = document.getElementById("vid_"+camId), st = document.getElementById("st_"+camId);
      if(!v) return;
      if(conns[camId]) try{ conns[camId].close(); }catch(e){}
      const proto = location.protocol==="https:"?"wss://":"ws://";
      const ms = new MediaSource(); v.src = URL.createObjectURL(ms);
      ms.addEventListener("sourceopen", ()=>{
        const ws = new WebSocket(`${proto}${location.host}/api/ws?src=${camId}_sd`);
        ws.binaryType = "arraybuffer"; conns[camId] = ws;
        let sb = null, q = [];
        ws.onopen = ()=>ws.send(JSON.stringify({type:"mse", value:"avc1.640029,avc1.42E01E,hvc1.1.6.L93.B0"}));
        ws.onmessage = ev=>{
          if(typeof ev.data==="string"){
            const msg = JSON.parse(ev.data);
            if(msg.type==="mse" && !sb){
              sb = ms.addSourceBuffer(msg.value); sb.mode = "segments";
              sb.addEventListener("updateend", ()=>{
                if(q.length && !sb.updating) sb.appendBuffer(q.shift());
                if(v.buffered.length){ const end=v.buffered.end(v.buffered.length-1); if(end-v.currentTime>0.3) v.currentTime=end-0.04; }
              });
              if(st) st.textContent = "● LIVE";
              v.play().catch(()=>{});
            }
          } else if(sb){
            if(sb.updating || q.length) q.push(ev.data); else try{ sb.appendBuffer(ev.data); }catch(e){}
          }
        };
        ws.onclose = ()=>{ if(powerOn) setTimeout(()=>connectMSE(camId), 2500); };
      });
    }

    function togglePtz(){ const b=document.getElementById("ptzBox"), o=b.style.display==="block"; b.style.display=o?"none":"block"; document.getElementById("btnPtz").classList.toggle("on",!o); }
    let _lock = 0;
    function sendPtz(d){ if(Date.now()<_lock) return; _lock=Date.now()+750; fetch(`/api/ptz?cam=${selId}&dir=${d}`); toast("🕹 PTZ: "+d.toUpperCase()); }

    async function openSettings(){
      document.getElementById("settingsModal").style.display="flex";
      document.getElementById("camList").innerHTML = CAMS.map(c=>`<div class="cam-item-row"><span>${c.label}</span><button onclick="delCam('${c.id}')" style="background:#dc2626;border:none;color:#fff;border-radius:6px;padding:4px 8px;">Hapus</button></div>`).join("");
      const r = await fetch("/api/terabox").then(x=>x.json());
      document.getElementById("tbTxt").textContent = r.has_cookie ? `✅ Cookie aktif • Terupload: ${r.status.uploaded_files} file` : "⚠️ Cookie TeraBox belum diisi";
    }
    async function addCam(){
      const label=document.getElementById("newLabel").value.trim(), sd=document.getElementById("newUrl").value.trim();
      if(!label||!sd) return toast("⚠️ Lengkapi nama & URL");
      await fetch("/api/cameras",{method:"POST",body:JSON.stringify({action:"add",label,sd})});
      init(); openSettings(); toast("✅ Kamera ditambahkan");
    }
    async function delCam(id){ await fetch("/api/cameras",{method:"POST",body:JSON.stringify({action:"delete",id})}); init(); openSettings(); }
    async function saveTb(){ const ck=document.getElementById("inpNdus").value.trim(); await fetch(`/api/terabox?action=save&cookie=${encodeURIComponent(ck)}`); openSettings(); toast("✅ Cookie TeraBox disimpan"); }

    setInterval(async()=>{
      const r = await fetch("/api/power").then(x=>x.json()).catch(()=>null);
      if(r && !!r.enabled !== powerOn){
        powerOn = !!r.enabled;
        document.getElementById("statusDot").classList.toggle("dot-off",!powerOn);
        document.getElementById("offOverlay").style.display=powerOn?"none":"block";
        document.getElementById("camGrid").style.display=powerOn?"grid":"none";
        if(powerOn) init();
      }
    }, 4500);
    init();
  </script>
</body>
</html>'''

class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def send_json(self, obj, code=200):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _ws_tunnel(self, target_port):
        try:
            up = socket.create_connection(("127.0.0.1", target_port), timeout=5)
            lines = [f"GET {self.path} HTTP/1.1"]
            for k, v in self.headers.items():
                lines.append(f"Host: 127.0.0.1:{target_port}" if k.lower() == "host" else f"{k}: {v}")
            up.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", errors="ignore"))
            cs = self.connection
            cs.setblocking(False); up.setblocking(False)
            while True:
                r, _, e = select.select([cs, up], [], [cs, up], 60)
                if e or not r: break
                for s in r:
                    d = s.recv(16384)
                    if not d: up.close(); return
                    (up if s is cs else cs).sendall(d)
        except Exception:
            pass

    def _http_proxy(self, port, method="GET", body=None):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}{self.path}", data=body, method=method)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 502)

    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self._ws_tunnel(7000 if self.path.startswith("/~!frp") else 1984)
            return
        p = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(p.query)
        if p.path == "/api/cameras":
            self.send_json({"ok": True, "cameras": load_cams()})
        elif p.path == "/api/power":
            self.send_json({"ok": True, "enabled": load_conf().get("cctv_enabled", True)})
        elif p.path in ("/api/ptz", "/api/sync-time"):
            self._http_proxy(18090)
        elif p.path == "/api/terabox":
            cfg = load_conf()
            if (qs.get("action") or [""])[0] == "save":
                cfg["terabox_cookie"] = (qs.get("cookie") or [""])[0].strip()
                save_conf(cfg)
            self.send_json({"ok": True, "has_cookie": bool(cfg.get("terabox_cookie")), "status": TERABOX_STATUS})
        elif p.path.startswith("/api/"):
            self._http_proxy(1984)
        else:
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if p.path == "/api/cameras":
            d = json.loads(body.decode() or "{}")
            cams = load_cams()
            if d.get("action") == "add":
                cams.append({"id": f"cam_{int(time.time())%100000}", "label": d["label"], "sd": d["sd"]})
                save_cams(cams); restart_go2rtc()
            elif d.get("action") == "delete":
                cams = [c for c in cams if c["id"] != d.get("id")]
                save_cams(cams); restart_go2rtc()
            self.send_json({"ok": True, "cameras": cams})
        elif p.path.startswith("/api/"):
            self._http_proxy(1984, "POST", body)

if __name__ == "__main__":
    start_engines()
    threading.Thread(target=recorder_worker, daemon=True).start()
    threading.Thread(target=terabox_worker, daemon=True).start()
    threading.Thread(target=telegram_worker, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
