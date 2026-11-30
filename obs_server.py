import sys
import os
import socket
import base64
import datetime
import ipaddress
import io
import json
import webbrowser
import threading
import time
import logging
from flask import Flask, Response, jsonify, request
from flask_sock import Sock

from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

# --- SEGNO + DETECCIÓN DE BACKEND PNG ---
try:
    import segno
    SEGNO_OK = True
except ImportError:
    SEGNO_OK = False

SEGNO_PNG_OK = False
if SEGNO_OK:
    try:
        import PIL  # noqa: F401
        SEGNO_PNG_OK = True
    except ImportError:
        try:
            import png  # noqa: F401
            SEGNO_PNG_OK = True
        except ImportError:
            SEGNO_PNG_OK = False

if getattr(sys, 'frozen', False):
    os.chdir(os.path.dirname(sys.executable))

# ─── CONFIGURACIÓN ─────────────────────────────────────────────────
PORT_HTTPS = 5000
PORT_OBS   = 5001
CAMS_FILE  = "cameras.json"
# ───────────────────────────────────────────────────────────────────

app = Flask(__name__)
sock = Sock(app)
obs_app = Flask(__name__)

# Estado dinámico: arranca VACÍO, se puebla con /api/add_camera
cameras = {}
next_cam_num = 1


# ─── PERSISTENCIA EN JSON (runtime, se borra al iniciar) ───────────

def guardar_cameras_json():
    """Guarda el estado actual de las cámaras en cameras.json."""
    data = {
        "saved_at": datetime.datetime.now().isoformat(timespec='seconds'),
        "next_id": next_cam_num,
        "cameras": []
    }
    for cid, cam in cameras.items():
        data["cameras"].append({
            "id": cid,
            "created_at": datetime.datetime.fromtimestamp(cam["created_at"]).isoformat(timespec='seconds') if cam.get("created_at") else None,
            "last_frame_ts": cam["last_frame_ts"],
            "jpeg_size": len(cam["jpeg"]) if cam["jpeg"] else 0,
        })
    try:
        with open(CAMS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[JSON] Error guardando {CAMS_FILE}: {e}")


def borrar_json_inicial():
    """Borra cameras.json al arrancar el servicio (estado limpio)."""
    if os.path.exists(CAMS_FILE):
        try:
            os.remove(CAMS_FILE)
            print(f"[JSON] {CAMS_FILE} borrado al iniciar (estado limpio).")
        except Exception as e:
            print(f"[JSON] No se pudo borrar {CAMS_FILE}: {e}")


# ─── CREACIÓN / BORRADO DE CÁMARAS ─────────────────────────────────

def crear_camara():
    global next_cam_num
    cid = f"cam{next_cam_num:02d}"
    next_cam_num += 1
    cameras[cid] = {
        "jpeg": None,
        "counter": 0,
        "last_frame_ts": 0,
        "created_at": time.time(),
        "lock": threading.Lock(),
    }
    guardar_cameras_json()
    return cid


def eliminar_camara(cam_id):
    if cam_id in cameras:
        del cameras[cam_id]
        guardar_cameras_json()
        return True
    return False


# =====================================================================
# HTML GRID (PC) — dinámico, arranca vacío
# =====================================================================
HTML_INDEX = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CAM - Panel Multi-Cámara</title>
    <style>
        * { box-sizing: border-box; }
        body { margin: 0; background: #0d0d0d; font-family: sans-serif; color: white; min-height: 100vh; }
        header { padding: 16px 24px; background: #141414; border-bottom: 1px solid #222; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
        header h1 { margin: 0; font-size: 18px; color: #4CAF50; }
        header .header-right { display: flex; align-items: center; gap: 12px; }
        header .counter { font-size: 12px; color: #888; }
        .btn-add { padding: 8px 16px; background: #4CAF50; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 600; }
        .btn-add:hover { background: #45a049; }
        .btn-add:disabled { opacity: 0.6; cursor: wait; }
        .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; padding: 20px; max-width: 1600px; margin: 0 auto; }
        .cam-card { background: #1a1a1a; border-radius: 10px; overflow: hidden; cursor: pointer; border: 2px solid #2a2a2a; transition: border-color 0.2s, transform 0.15s; position: relative; }
        .cam-card:hover { border-color: #4CAF50; transform: translateY(-2px); }
        .cam-card.connected { border-color: #4CAF50; }
        .cam-card.connected .cam-status { color: #4CAF50; }
        .card-del { position: absolute; top: 8px; right: 8px; width: 28px; height: 28px; border-radius: 50%; background: rgba(0,0,0,0.7); border: 1px solid #444; color: #ddd; font-size: 18px; line-height: 1; cursor: pointer; display: flex; align-items: center; justify-content: center; z-index: 10; padding: 0; }
        .card-del:hover { background: #dc3545; border-color: #dc3545; color: white; }
        .cam-video-wrap { aspect-ratio: 16/9; background: #000; display: flex; align-items: center; justify-content: center; overflow: hidden; }
        .cam-img { width: 100%; height: 100%; object-fit: contain; display: block; }
        .cam-bar { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; background: #222; font-size: 14px; }
        .cam-name { font-weight: 600; color: #eee; }
        .cam-status { font-size: 12px; color: #666; font-weight: 700; letter-spacing: 0.5px; }
        .empty { grid-column: 1 / -1; padding: 80px 20px; text-align: center; color: #555; font-size: 15px; }

        .modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.85); display: none; align-items: center; justify-content: center; z-index: 1000; padding: 20px; }
        .modal-overlay.active { display: flex; }
        .modal-content { background: #1e1e1e; border-radius: 12px; max-width: 500px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 24px; border: 1px solid #333; position: relative; }
        .modal-content h2 { margin: 0 0 4px 0; color: #4CAF50; font-size: 20px; }
        .modal-content .sub { color: #888; font-size: 13px; margin: 0 0 4px 0; }
        .modal-close { position: absolute; top: 10px; right: 10px; background: none; border: none; color: #999; font-size: 26px; cursor: pointer; padding: 4px 12px; line-height: 1; }
        .modal-close:hover { color: #fff; }
        .modal-section { margin-top: 18px; padding: 16px; background: #252525; border-radius: 8px; }
        .modal-section h3 { margin: 0 0 6px 0; color: #4CAF50; font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px; }
        .modal-section p { font-size: 13px; color: #aaa; margin: 4px 0 8px; }
        .modal-section input { width: 100%; padding: 10px; background: #111; border: 1px solid #333; border-radius: 5px; color: #4CAF50; font-family: monospace; font-size: 12px; margin-bottom: 8px; }
        .modal-section button { padding: 10px 20px; background: #4CAF50; color: white; border: none; border-radius: 5px; cursor: pointer; font-size: 14px; font-weight: 600; width: 100%; transition: background 0.2s; }
        .modal-section button:hover { background: #45a049; }
        .qr-wrap { background: white; padding: 12px; border-radius: 8px; margin: 8px auto; width: fit-content; }
        .qr-wrap img, .qr-wrap svg { display: block; width: 220px; height: 220px; }
    </style>
</head>
<body>
    <header>
        <h1>🎥 Panel Multi-Cámara</h1>
        <div class="header-right">
            <span class="counter" id="counter">0 cámaras</span>
            <button class="btn-add" id="addBtn" onclick="agregarCamara()">+ Añadir Cámara</button>
        </div>
    </header>

    <div class="grid" id="grid">
        <div class="empty">Cargando...</div>
    </div>

    <div class="modal-overlay" id="modal" onclick="cerrarModal(event)">
        <div class="modal-content">
            <button class="modal-close" onclick="cerrarModal()">×</button>
            <h2 id="modalTitle">CAM 01</h2>
            <p class="sub">Opciones de conexión para esta cámara</p>

            <div class="modal-section">
                <h3>📺 Para OBS (o VLC)</h3>
                <p>Copia esta URL en una fuente <b>Media Source</b> / <b>Media Input</b> con formato <b>mjpeg</b>. Funciona en esta PC o en cualquier otra de la red local.</p>
                <input id="obsUrl" readonly value="">
                <button onclick="copiarObs(this)">📋 Copiar URL para OBS</button>
            </div>

            <div class="modal-section">
                <h3>📱 Para el celular</h3>
                <p>Escanea este QR con la cámara del celular para abrir el transmisor. Acepta el aviso de certificado (autofirmado).</p>
                <div class="qr-wrap" id="qrContainer" style="min-width:244px; min-height:244px; display:flex; align-items:center; justify-content:center;">
                    <span style="color:#666; font-size:12px;">Generando QR...</span>
                </div>
                <p id="qrUrlText" style="font-family:monospace; font-size:11px; color:#4CAF50; word-break:break-all; margin:8px 0 0 0; text-align:center;"></p>
                <button onclick="abrirTransmisor()" style="margin-top:10px;">🔗 Abrir en nueva pestaña</button>
            </div>
        </div>
    </div>

    <script>
        const IP_LOCAL = "__IP__";
        let camActual = null;

        // ─── RENDER DEL GRID ─────────────────────────────────────
        async function renderCamaras() {
            try {
                const r = await fetch('/api/cameras');
                const data = await r.json();
                const grid = document.getElementById('grid');
                grid.innerHTML = '';
                document.getElementById('counter').textContent = data.cameras.length + ' cámara' + (data.cameras.length === 1 ? '' : 's');
                if (data.cameras.length === 0) {
                    grid.innerHTML = '<div class="empty">No hay cámaras.<br><br>Pulsa <b>+ Añadir Cámara</b> para empezar.</div>';
                    return;
                }
                for (const cam of data.cameras) {
                    const num = cam.id.replace('cam', '');
                    const card = document.createElement('div');
                    card.className = 'cam-card';
                    card.dataset.cam = cam.id;
                    card.innerHTML = `
                        <button class="card-del" title="Eliminar cámara"
                                onclick="event.stopPropagation(); eliminarCamara('${cam.id}')">×</button>
                        <div class="cam-video-wrap">
                            <img class="cam-img" src="/video_feed/${cam.id}" alt="CAM ${num}">
                        </div>
                        <div class="cam-bar">
                            <span class="cam-name">CAM ${num}</span>
                            <span class="cam-status" id="status-${cam.id}">OFFLINE</span>
                        </div>
                    `;
                    card.onclick = () => abrirModal(cam.id);
                    grid.appendChild(card);
                }
            } catch (e) {
                console.error('Error renderizando cámaras', e);
            }
        }

        async function agregarCamara() {
            const btn = document.getElementById('addBtn');
            btn.disabled = true;
            try {
                const r = await fetch('/api/add_camera', { method: 'POST' });
                if (!r.ok) throw new Error('HTTP ' + r.status);
                await renderCamaras();
            } catch (e) {
                alert('No se pudo añadir la cámara: ' + e.message);
            } finally {
                btn.disabled = false;
            }
        }

        async function eliminarCamara(camId) {
            if (!confirm('¿Eliminar ' + camId + '? Se desconectará el celular asignado.')) return;
            try {
                const r = await fetch('/api/delete_camera/' + camId, { method: 'POST' });
                if (!r.ok) throw new Error('HTTP ' + r.status);
                await renderCamaras();
            } catch (e) {
                alert('No se pudo eliminar: ' + e.message);
            }
        }

        // ─── MODAL ────────────────────────────────────────────────
        function abrirModal(camId) {
            camActual = camId;
            const num = camId.replace('cam', '');
            document.getElementById('modalTitle').textContent = 'CAM ' + num;
            document.getElementById('obsUrl').value = `http://${IP_LOCAL}:5001/video_feed/${camId}`;
            document.getElementById('qrUrlText').textContent =
                `https://${IP_LOCAL}:5000/${camId}/transmitir`;
            cargarQR(camId);
            document.getElementById('modal').classList.add('active');
        }

        async function cargarQR(camId) {
            const cont = document.getElementById('qrContainer');
            cont.innerHTML = '<span style="color:#666; font-size:12px;">Generando QR...</span>';
            try {
                const r = await fetch(`/qr/${camId}?t=${Date.now()}`, { cache: 'no-store' });
                if (!r.ok) {
                    const txt = await r.text();
                    throw new Error(txt || `HTTP ${r.status}`);
                }
                const ct = (r.headers.get('content-type') || '').toLowerCase();
                if (ct.includes('image/png')) {
                    const blob = await r.blob();
                    const url = URL.createObjectURL(blob);
                    const img = document.createElement('img');
                    img.onload = () => URL.revokeObjectURL(url);
                    img.src = url;
                    img.style.cssText = 'width:220px;height:220px;display:block;';
                    img.alt = 'QR ' + camId;
                    cont.innerHTML = '';
                    cont.appendChild(img);
                } else if (ct.includes('svg')) {
                    const svg = await r.text();
                    cont.innerHTML = `<div style="width:220px;height:220px;line-height:0;">${svg}</div>`;
                    const svgEl = cont.querySelector('svg');
                    if (svgEl) {
                        svgEl.setAttribute('width', '220');
                        svgEl.setAttribute('height', '220');
                        svgEl.style.display = 'block';
                    }
                } else {
                    const txt = await r.text();
                    throw new Error('Formato no soportado (' + ct + '): ' + txt.slice(0, 200));
                }
            } catch (e) {
                cont.innerHTML = `<div style="color:#c62828; padding:10px; font-size:12px; text-align:center; max-width:220px; word-break:break-word;">
                    <b>No se pudo generar el QR</b><br><br>
                    ${e.message.replace(/</g,'&lt;')}<br><br>
                    <span style="color:#888;">Comprueba la consola del servidor y que segno esté instalado en la PC.</span>
                </div>`;
            }
        }

        function cerrarModal(event) {
            if (event && event.target !== document.getElementById('modal')) return;
            document.getElementById('modal').classList.remove('active');
            camActual = null;
        }

        function copiarObs(btn) {
            const input = document.getElementById('obsUrl');
            navigator.clipboard.writeText(input.value).then(() => {
                const orig = btn.textContent;
                btn.textContent = '✓ Copiado al portapapeles';
                btn.style.background = '#2e7d32';
                setTimeout(() => { btn.textContent = orig; btn.style.background = ''; }, 1500);
            }).catch(() => {
                input.select();
                document.execCommand('copy');
            });
        }

        function abrirTransmisor() {
            if (!camActual) return;
            window.open(`https://${IP_LOCAL}:5000/${camActual}/transmitir`, '_blank');
        }

        document.addEventListener('keydown', e => {
            if (e.key === 'Escape') cerrarModal({ target: document.getElementById('modal') });
        });

        // ─── POLLING DE ESTADO ───────────────────────────────────
        async function actualizarEstado() {
            try {
                const r = await fetch('/api/status');
                const data = await r.json();
                for (const cid in data) {
                    const card = document.querySelector(`[data-cam="${cid}"]`);
                    const status = document.getElementById('status-' + cid);
                    if (!card || !status) continue;
                    if (data[cid].connected) {
                        card.classList.add('connected');
                        status.textContent = '● LIVE';
                    } else {
                        card.classList.remove('connected');
                        status.textContent = 'OFFLINE';
                    }
                }
            } catch (e) {}
        }

        // Re-render cuando se detecte un cambio en el número de cámaras
        let lastCount = -1;
        async function refrescarSiCambio() {
            try {
                const r = await fetch('/api/cameras');
                const data = await r.json();
                if (data.cameras.length !== lastCount) {
                    lastCount = data.cameras.length;
                    await renderCamaras();
                }
            } catch (e) {}
        }

        renderCamaras().then(() => {
            actualizarEstado();
            setInterval(actualizarEstado, 2000);
            setInterval(refrescarSiCambio, 3000);
        });
    </script>
</body>
</html>
"""

# =====================================================================
# HTML TRANSMISOR (CELULAR) — orientación + rotación + preview espejo
# =====================================================================
HTML_CAMERA = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Transmisor CAM</title>
    <style>
        body { font-family: sans-serif; text-align: center; background: #222; color: white; margin: 0; padding: 20px; }
        video { display: none; }
        #preview { width: 100%; max-width: 400px; border-radius: 10px; border: 2px solid #555; background: #000; display: block; margin: 0 auto; }
        button { margin-top: 12px; padding: 12px 24px; font-size: 16px; background: #28a745; color: white; border: none; border-radius: 5px; cursor: pointer; width: 100%; max-width: 400px; }
        button.stop { background: #dc3545; }
        button:disabled { opacity: 0.6; cursor: wait; }
        .controls { max-width: 400px; margin: 12px auto 0; display: flex; flex-direction: column; gap: 10px; }
        .row { display: flex; gap: 10px; }
        .row > div { flex: 1; text-align: left; }
        label { display: block; font-size: 13px; color: #ccc; margin-bottom: 4px; }
        select { width: 100%; padding: 8px; font-size: 14px; border-radius: 5px; border: none; background: #333; color: white; }
        select:disabled { opacity: 0.5; }
        .info { margin-top: 10px; font-size: 12px; color: #9c9; white-space: pre-line; max-width: 400px; margin-left: auto; margin-right: auto; min-height: 44px; }
    </style>
</head>
<body>
    <h2>Transmisor</h2>
    <video id="video" autoplay playsinline muted></video>
    <canvas id="preview"></canvas>

    <div class="controls">
        <div class="row">
            <div>
                <label for="resSelect">Resolución</label>
                <select id="resSelect">
                    <option value="max">Máxima detectada</option>
                    <option value="1080">1080p</option>
                    <option value="720" selected>720p (rec.)</option>
                    <option value="540">540p</option>
                    <option value="480">480p</option>
                    <option value="360">360p</option>
                </select>
            </div>
            <div>
                <label for="fpsSelect">FPS</label>
                <select id="fpsSelect">
                    <option value="20">20</option>
                    <option value="24">24</option>
                    <option value="25" selected>25</option>
                    <option value="30">30</option>
                </select>
            </div>
        </div>
        <div class="row">
            <div>
                <label for="orientSelect">Formato</label>
                <select id="orientSelect">
                    <option value="auto" selected>Auto</option>
                    <option value="landscape">Vertical (9:16)</option>
                    <option value="portrait">Horizontal (16:9)</option>
                </select>
            </div>
            <div>
                <label for="rotateSelect">Rotar imagen</label>
                <select id="rotateSelect">
                    <option value="0" selected>0°</option>
                    <option value="90">90°</option>
                    <option value="180">180°</option>
                    <option value="270">270°</option>
                </select>
            </div>
        </div>
    </div>

    <button id="startBtn">Iniciar Transmisión</button>
    <div class="info" id="info"></div>

    <script>
        const MAX_BUFFERED = 256 * 1024;
        const JPEG_QUALITY = 0.65;
        const CAM_ID = "__CAM_ID__";

        const video = document.getElementById('video');
        const preview = document.getElementById('preview');
        const startBtn = document.getElementById('startBtn');
        const resSelect = document.getElementById('resSelect');
        const fpsSelect = document.getElementById('fpsSelect');
        const orientSelect = document.getElementById('orientSelect');
        const rotateSelect = document.getElementById('rotateSelect');
        const info = document.getElementById('info');

        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        let tmpCanvas = null;

        let stream = null;
        let ws = null;
        let running = false;
        let maxRes = null;
        let targetFps = 25;
        let selectedShort = 720;

        let fpsCount = 0, bytesSent = 0, lastStatTime = 0, statsInterval = null;

        function isPortrait() { return window.innerHeight > window.innerWidth; }

        function computeTargetSize() {
            let short;
            if (selectedShort == null) {
                if (!maxRes) return { width: 0, height: 0 };
                short = Math.min(maxRes.width, maxRes.height);
            } else {
                short = selectedShort;
            }
            const long = Math.round(short * 16 / 9);
            let portrait;
            if (orientSelect.value === 'portrait') portrait = true;
            else if (orientSelect.value === 'landscape') portrait = false;
            else portrait = isPortrait();

            return portrait
                ? { width: long, height: short }
                : { width: short, height: long };
        }

        function drawWithAspect(ctx, video, w, h, rotationDeg) {
            const vw = video.videoWidth, vh = video.videoHeight;
            if (vw === 0 || vh === 0 || w === 0 || h === 0) return;

            const rot = ((rotationDeg || 0) % 360 + 360) % 360;
            const targetAspect = w / h;

            if (rot === 0) {
                const videoAspect = vw / vh;
                let sx, sy, sw, sh;
                if (videoAspect > targetAspect) {
                    sh = vh; sw = vh * targetAspect; sx = (vw - sw) / 2; sy = 0;
                } else {
                    sw = vw; sh = vw / targetAspect; sx = 0; sy = (vh - sh) / 2;
                }
                ctx.drawImage(video, sx, sy, sw, sh, 0, 0, w, h);
                return;
            }

            const effW = (rot === 90 || rot === 270) ? vh : vw;
            const effH = (rot === 90 || rot === 270) ? vw : vh;
            const videoAspect = effW / effH;

            let effCropW, effCropH;
            if (videoAspect > targetAspect) {
                effCropH = effH; effCropW = effH * targetAspect;
            } else {
                effCropW = effW; effCropH = effW / targetAspect;
            }

            if (!tmpCanvas) tmpCanvas = document.createElement('canvas');
            if (tmpCanvas.width !== effW || tmpCanvas.height !== effH) {
                tmpCanvas.width = effW;
                tmpCanvas.height = effH;
            }
            const tmpCtx = tmpCanvas.getContext('2d');
            tmpCtx.save();
            tmpCtx.clearRect(0, 0, effW, effH);
            tmpCtx.translate(effW / 2, effH / 2);
            tmpCtx.rotate(rot * Math.PI / 180);
            tmpCtx.drawImage(video, -vw / 2, -vh / 2);
            tmpCtx.restore();

            const cx = (effW - effCropW) / 2;
            const cy = (effH - effCropH) / 2;
            ctx.drawImage(tmpCanvas, cx, cy, effCropW, effCropH, 0, 0, w, h);
        }

        function describeDims(d) { return d ? (d.width + '×' + d.height) : 'n/d'; }

        async function detectMaxResolution() {
            try {
                const probe = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
                const track = probe.getVideoTracks()[0];
                if (track.getCapabilities) {
                    const caps = track.getCapabilities();
                    if (caps.width && caps.width.max && caps.height && caps.height.max) {
                        const r = { width: caps.width.max, height: caps.height.max };
                        probe.getTracks().forEach(t => t.stop());
                        return r;
                    }
                }
                probe.getTracks().forEach(t => t.stop());
            } catch (e) {}
            try {
                const test = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: 'environment', width: { ideal: 4096 }, height: { ideal: 4096 } }
                });
                const s = test.getVideoTracks()[0].getSettings();
                test.getTracks().forEach(t => t.stop());
                return { width: s.width, height: s.height };
            } catch (e) { return null; }
        }

        function applyMaxToSelect() {
            if (!maxRes) return;
            const maxShort = Math.min(maxRes.width, maxRes.height);
            for (let i = 0; i < resSelect.options.length; i++) {
                const opt = resSelect.options[i];
                if (opt.value === 'max') continue;
                opt.disabled = (parseInt(opt.value, 10) > maxShort);
            }
            const cur = resSelect.value;
            if (cur !== 'max' && parseInt(cur, 10) > maxShort) {
                resSelect.value = maxShort >= 720 ? '720' : 'max';
            }
        }

        function startStats() {
            fpsCount = 0; bytesSent = 0; lastStatTime = performance.now();
            statsInterval = setInterval(() => {
                if (!running) return;
                const now = performance.now();
                const el = (now - lastStatTime) / 1000;
                if (el <= 0) return;
                const fps = fpsCount / el;
                const kbps = (bytesSent * 8) / 1000 / el;
                const buf = (ws ? ws.bufferedAmount : 0) / 1024;
                info.textContent =
                    'Envío: ' + canvas.width + '×' + canvas.height + ' @ ' +
                    fps.toFixed(1) + ' fps · ' + kbps.toFixed(0) + ' kbps · buf ' +
                    buf.toFixed(0) + ' KB\\n' +
                    'Cámara real: ' + video.videoWidth + '×' + video.videoHeight +
                    ' · Máx: ' + describeDims(maxRes) +
                    ' · Orient: ' + orientSelect.value + ' · Rot: ' + rotateSelect.value + '°';
                fpsCount = 0; bytesSent = 0; lastStatTime = now;
            }, 1000);
        }

        function stopStats() {
            if (statsInterval) clearInterval(statsInterval);
            statsInterval = null;
        }

        async function loop() {
            if (!running) return;
            const t0 = performance.now();
            try {
                if (ws && ws.readyState === WebSocket.OPEN && video.videoWidth > 0) {
                    if (ws.bufferedAmount < MAX_BUFFERED) {
                        const target = computeTargetSize();
                        if (canvas.width !== target.width || canvas.height !== target.height) {
                            canvas.width = target.width;
                            canvas.height = target.height;
                        }
                        const rotDeg = parseInt(rotateSelect.value, 10);
                        drawWithAspect(ctx, video, canvas.width, canvas.height, rotDeg);

                        if (preview.width !== canvas.width || preview.height !== canvas.height) {
                            preview.width = canvas.width;
                            preview.height = canvas.height;
                        }
                        preview.getContext('2d').drawImage(canvas, 0, 0);

                        const blob = await new Promise(resolve =>
                            canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY)
                        );
                        if (blob && running && ws && ws.readyState === WebSocket.OPEN) {
                            ws.send(blob);
                            bytesSent += blob.size;
                            fpsCount++;
                        }
                    }
                }
            } catch (e) { console.error('loop error:', e); }
            if (!running) return;
            const elapsed = performance.now() - t0;
            const wait = Math.max(0, (1000 / targetFps) - elapsed);
            setTimeout(loop, wait);
        }

        async function stopStream() {
            running = false;
            stopStats();
            if (ws) { try { ws.close(); } catch(e){} ws = null; }
            if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
            video.srcObject = null;
            startBtn.textContent = 'Iniciar Transmisión';
            startBtn.classList.remove('stop');
            startBtn.disabled = false;
            resSelect.disabled = false;
            fpsSelect.disabled = false;
            orientSelect.disabled = false;
            rotateSelect.disabled = false;
            info.textContent = '';
        }

        startBtn.addEventListener('click', async () => {
            if (running || stream) { await stopStream(); return; }
            startBtn.disabled = true;
            resSelect.disabled = true;
            fpsSelect.disabled = true;
            orientSelect.disabled = true;
            rotateSelect.disabled = true;
            try {
                const resVal = resSelect.value;
                selectedShort = (resVal === 'max') ? null : parseInt(resVal, 10);
                targetFps = parseInt(fpsSelect.value, 10);

                if (!maxRes) {
                    info.textContent = 'Detectando resolución máxima...';
                    maxRes = await detectMaxResolution();
                    applyMaxToSelect();
                    if (maxRes) {
                        const rv = resSelect.value;
                        selectedShort = (rv === 'max') ? null : parseInt(rv, 10);
                    }
                }

                const target = computeTargetSize();
                const constraints = { video: { facingMode: 'environment' } };
                if (target.width > 0) {
                    constraints.video.width = { ideal: target.width };
                    constraints.video.height = { ideal: target.height };
                }

                stream = await navigator.mediaDevices.getUserMedia(constraints);
                video.srcObject = stream;
                if (video.videoWidth === 0) {
                    await new Promise(r => { video.onloadedmetadata = r; });
                }

                const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
                ws = new WebSocket(`${protocol}//${window.location.host}/ws/${CAM_ID}`);
                ws.binaryType = 'arraybuffer';
                ws.onopen = () => {
                    running = true;
                    startBtn.textContent = 'Detener';
                    startBtn.classList.add('stop');
                    startBtn.disabled = false;
                    startStats();
                    loop();
                };
                ws.onerror = (e) => { console.error('WS error', e); info.textContent = 'Error de WebSocket'; };
                ws.onclose = () => { if (running) stopStream(); };
            } catch (err) {
                alert('No se pudo acceder a la cámara: ' + err.message);
                await stopStream();
            }
        });

        orientSelect.addEventListener('change', () => {
            if (running) {
                const t = computeTargetSize();
                canvas.width = t.width;
                canvas.height = t.height;
            }
        });
    </script>
</body>
</html>
"""

# --- SOPORTE ---

def obtener_ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip

def generar_certificado():
    cert_path, key_path = "cert.pem", "key.pem"
    if os.path.exists(cert_path) and os.path.exists(key_path):
        return
    print("Generando certificado SSL...")
    ip_local = obtener_ip_local()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()
        ))
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"CamMulti")])
    san_list = [
        x509.DNSName(u"localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.IPAddress(ipaddress.ip_address(ip_local))
    ]
    cert = x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(
        key.public_key()
    ).serial_number(x509.random_serial_number()).not_valid_before(
        datetime.datetime.utcnow()
    ).not_valid_after(
        datetime.datetime.utcnow() + datetime.timedelta(days=365)
    ).add_extension(
        x509.SubjectAlternativeName(san_list), critical=False,
    ).sign(key, hashes.SHA256())
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))

# --- RUTAS HTTPS (principal) ---

@app.route('/')
def index():
    ip_local = obtener_ip_local()
    html = HTML_INDEX.replace('__IP__', ip_local)
    return Response(html, mimetype='text/html')

@app.route('/<cam_id>/transmitir')
def camera_page(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    html = HTML_CAMERA.replace('__CAM_ID__', cam_id)
    return Response(html, mimetype='text/html')

@app.route('/<cam_id>')
def camera_fullscreen(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    return index()

def _generar_mjpeg(cam_id):
    cam_ref = cameras.get(cam_id)
    if not cam_ref:
        return
    last_counter = -1
    while True:
        # Si la cámara fue eliminada, terminar el stream
        if cameras.get(cam_id) is not cam_ref:
            return
        with cam_ref["lock"]:
            jpeg = cam_ref["jpeg"]
            counter = cam_ref["counter"]
        if jpeg is not None and counter != last_counter:
            last_counter = counter
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + jpeg + b'\r\n')
        else:
            time.sleep(0.005)

@app.route('/video_feed/<cam_id>')
def video_feed(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    return Response(_generar_mjpeg(cam_id),
                    mimetype='multipart/x-mixed-replace; boundary=frame',
                    headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})

@sock.route('/ws/<cam_id>')
def receive_video(ws, cam_id):
    cam_ref = cameras.get(cam_id)
    if not cam_ref:
        return
    print(f"[{cam_id}] Celular conectado.")
    frames = 0
    last_log = time.time()
    try:
        while True:
            # Si la cámara fue eliminada mientras transmitía, cerrar el WS
            if cameras.get(cam_id) is not cam_ref:
                print(f"[{cam_id}] Cámara eliminada, cerrando WS.")
                break
            data = ws.receive()
            if data is None:
                break
            if isinstance(data, str):
                if ',' in data:
                    data = data.split(',')[1]
                data = base64.b64decode(data)
            if isinstance(data, bytes) and len(data) > 2 and data[0] == 0xFF and data[1] == 0xD8:
                with cam_ref["lock"]:
                    cam_ref["jpeg"] = data
                    cam_ref["counter"] += 1
                    cam_ref["last_frame_ts"] = time.time()
                frames += 1
                now = time.time()
                if now - last_log >= 5:
                    print(f"[{cam_id}] {frames/(now-last_log):.1f} fps · {len(data)/1024:.1f} KB/frame")
                    frames = 0
                    last_log = now
    except Exception as e:
        print(f"[{cam_id}] WS error: {e}")
    finally:
        print(f"[{cam_id}] Celular desconectado.")

# --- API DE CÁMARAS ---

@app.route('/api/cameras')
def api_cameras():
    return jsonify({
        "next_id": next_cam_num,
        "cameras": [{"id": cid} for cid in cameras.keys()]
    })

@app.route('/api/add_camera', methods=['POST'])
def api_add_camera():
    cid = crear_camara()
    print(f"[CAMS] Cámara creada: {cid} (total: {len(cameras)})")
    return jsonify({"ok": True, "id": cid, "total": len(cameras)})

@app.route('/api/delete_camera/<cam_id>', methods=['POST'])
def api_delete_camera(cam_id):
    ok = eliminar_camara(cam_id)
    if ok:
        print(f"[CAMS] Cámara eliminada: {cam_id} (total: {len(cameras)})")
    return jsonify({"ok": ok, "id": cam_id, "total": len(cameras)})

@app.route('/api/status')
def api_status():
    now = time.time()
    result = {}
    for cid, cam in cameras.items():
        with cam["lock"]:
            last_ts = cam["last_frame_ts"]
            connected = last_ts > 0 and (now - last_ts) < 3
            size = len(cam["jpeg"]) if cam["jpeg"] else 0
        result[cid] = {"connected": connected, "jpeg_size": size}
    return jsonify(result)

# --- QR ---

@app.route('/qr/<cam_id>')
def qr_image(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    if not SEGNO_OK:
        return Response("Falta dependencia en la PC: pip install segno",
                        status=500, mimetype='text/plain')
    ip_local = obtener_ip_local()
    url = f"https://{ip_local}:{PORT_HTTPS}/{cam_id}/transmitir"
    try:
        qr = segno.make(url, error='m')
        if SEGNO_PNG_OK:
            buf = io.BytesIO()
            qr.save(buf, kind='png', scale=8, border=4, dark='black', light='white')
            return Response(buf.getvalue(), mimetype='image/png',
                            headers={'Cache-Control': 'no-store'})
        else:
            svg = qr.svg_inline(scale=8, border=4, dark='#000', light='#fff')
            return Response(svg, mimetype='image/svg+xml; charset=utf-8',
                            headers={'Cache-Control': 'no-store'})
    except Exception as e:
        return Response(f"Error generando QR: {type(e).__name__}: {e}",
                        status=500, mimetype='text/plain')

@app.route('/qr/<cam_id>/url')
def qr_url_text(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    ip_local = obtener_ip_local()
    return Response(f"https://{ip_local}:{PORT_HTTPS}/{cam_id}/transmitir",
                    mimetype='text/plain')

@app.route('/qr/<cam_id>/status')
def qr_status(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    ip_local = obtener_ip_local()
    lines = [
        f"segno instalado: {SEGNO_OK}",
        f"png disponible:  {SEGNO_PNG_OK}",
        f"ip local:        {ip_local}",
        f"url del QR:      https://{ip_local}:{PORT_HTTPS}/{cam_id}/transmitir",
    ]
    return Response("\n".join(lines), mimetype='text/plain')

# --- RUTAS HTTP (para OBS) ---

@obs_app.route('/video_feed/<cam_id>')
def video_feed_obs(cam_id):
    if cam_id not in cameras:
        return Response("Cámara no existe", status=404, mimetype='text/plain')
    return Response(_generar_mjpeg(cam_id),
                    mimetype='multipart/x-mixed-replace; boundary=frame',
                    headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})

# --- ARRANQUE ---

def iniciar_servidor_obs():
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    obs_app.run(host='0.0.0.0', port=PORT_OBS, threaded=True)

if __name__ == '__main__':
    borrar_json_inicial()          # Empieza con 0 cámaras
    generar_certificado()
    ip_local = obtener_ip_local()

    def abrir_navegador():
        time.sleep(1.5)
        webbrowser.open(f"https://localhost:{PORT_HTTPS}/")

    threading.Thread(target=abrir_navegador, daemon=True).start()
    threading.Thread(target=iniciar_servidor_obs, daemon=True).start()

    print("\n" + "="*60)
    print("SERVIDOR MULTI-CÁMARA (dinámico)")
    print("="*60)
    print(f"Panel PC:         https://localhost:{PORT_HTTPS}/")
    print(f"OBS (sin SSL):    http://{ip_local}:{PORT_OBS}/video_feed/<cam_id>")
    print(f"JSON de estado:   {os.path.abspath(CAMS_FILE)}")
    print("="*60)
    print(f"segno instalado: {SEGNO_OK} · PNG disponible: {SEGNO_PNG_OK}")
    if not SEGNO_OK:
        print("  ⚠  Instala: pip install segno")
    elif not SEGNO_PNG_OK:
        print("  ℹ  Para PNG (más compatible): pip install pillow")
    print("="*60)
    print("Arrancando con 0 cámaras. Usa '+ Añadir Cámara' en el panel.")
    print("="*60 + "\n")

    logging.getLogger('werkzeug').setLevel(logging.ERROR)

    app.run(host='0.0.0.0', port=PORT_HTTPS, threaded=True,
            ssl_context=('cert.pem', 'key.pem'))