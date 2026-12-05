"""Headless Linux display & audio-sync bridge (Xvfb + Matchbox + x11vnc + noVNC) for preview.

When AddrianPod runs on Windows or any desktop OS with an active display,
this module is unused and the native Tkinter window opens directly.
When launched on headless Linux without $DISPLAY (such as the cloud preview
sandbox), it starts an isolated Xvfb display and streams both the live Tkinter
window over noVNC and synchronized Python audio playback over port 3000.
"""

from __future__ import annotations

import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Any, Optional


NOVNC_DIR = Path("/usr/share/novnc")

NOVNC_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>addrianpod — Desktop Preview</title>
  <style>
    html, body {
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      background: #1B1320;
      overflow: hidden;
      font-family: system-ui, -apple-system, sans-serif;
    }
    #screen {
      width: 100%;
      height: 100%;
      display: flex;
      align-items: center;
      justify-content: center;
      background: #1B1320;
    }
    #status {
      position: fixed;
      top: 12px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(255, 255, 255, 0.94);
      color: #831843;
      padding: 6px 14px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      z-index: 20;
      border: 1px solid #FBCFE8;
      cursor: pointer;
    }
    #status.hidden { display: none; }
  </style>
</head>
<body>
  <div id="status">Connecting to addrianpod...</div>
  <div id="screen"></div>
  <audio id="preview-audio" preload="auto"></audio>
  <script type="module">
    import RFB from './core/rfb.js';

    const statusEl = document.getElementById('status');
    const screenEl = document.getElementById('screen');
    const audioEl = document.getElementById('preview-audio');

    let rfb = null;
    let reconnectTimer = null;
    let audioCtx = null;
    let clickBuffer = null;
    let audioUnlocked = false;
    let autoplayBlocked = false;

    let lastTrackId = null;
    let lastSeekSeq = -1;
    let lastClickSeq = -1;

    function buildWsUrl() {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${proto}//${window.location.host}/websockify`;
    }

    async function ensureAudioUnlocked() {
      if (!audioCtx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (Ctx) {
          audioCtx = new Ctx();
        }
      }
      if (audioCtx && audioCtx.state === 'suspended') {
        try { await audioCtx.resume(); } catch (_) {}
      }
      if (audioCtx && !clickBuffer) {
        try {
          const resp = await fetch('/__audio/click');
          if (resp.ok) {
            const arr = await resp.arrayBuffer();
            clickBuffer = await audioCtx.decodeAudioData(arr);
          }
        } catch (_) {}
      }
      audioUnlocked = true;
      if (autoplayBlocked) {
        autoplayBlocked = false;
        statusEl.classList.add('hidden');
        try {
          if (!audioEl.paused || lastTrackId) {
            await audioEl.play();
          }
        } catch (_) {}
      }
    }

    function playClickSound() {
      if (!audioCtx || !clickBuffer || audioCtx.state !== 'running') return;
      try {
        const src = audioCtx.createBufferSource();
        src.buffer = clickBuffer;
        src.connect(audioCtx.destination);
        src.start();
      } catch (_) {}
    }

    ['pointerdown', 'keydown', 'touchstart'].forEach((evt) => {
      window.addEventListener(evt, ensureAudioUnlocked, { passive: true, capture: true });
    });
    statusEl.addEventListener('click', ensureAudioUnlocked);

    async function pollAudioState() {
      try {
        const resp = await fetch('/__audio/state', { cache: 'no-store' });
        if (!resp.ok) return;
        const st = await resp.json();

        if (lastClickSeq === -1) {
          lastClickSeq = st.clickSeq || 0;
        } else if ((st.clickSeq || 0) > lastClickSeq) {
          lastClickSeq = st.clickSeq || 0;
          playClickSound();
        }

        const vol = Math.max(0, Math.min(1, Number(st.volume ?? 0.78)));
        audioEl.volume = vol;

        const tid = st.trackId || null;
        if (!tid) {
          if (!audioEl.paused) audioEl.pause();
          lastTrackId = null;
          return;
        }

        const trackChanged = tid !== lastTrackId;
        const seekChanged = (st.seekSeq || 0) !== lastSeekSeq;
        lastTrackId = tid;
        lastSeekSeq = st.seekSeq || 0;

        if (trackChanged) {
          audioEl.src = `/__audio/track/${encodeURIComponent(tid)}?v=${lastSeekSeq}`;
          const targetT = Number(st.currentTime || 0);
          audioEl.addEventListener(
            'loadedmetadata',
            () => {
              if (targetT > 0.2 && Number.isFinite(audioEl.duration)) {
                audioEl.currentTime = Math.min(audioEl.duration, targetT);
              }
            },
            { once: true }
          );
        } else if (seekChanged) {
          const targetT = Number(st.currentTime || 0);
          if (audioEl.readyState >= 1) {
            audioEl.currentTime = targetT;
          }
        } else if (
          st.isPlaying &&
          audioEl.readyState >= 2 &&
          Math.abs((audioEl.currentTime || 0) - Number(st.currentTime || 0)) > 1.25
        ) {
          audioEl.currentTime = Number(st.currentTime || 0);
        }

        if (st.isPlaying) {
          if (audioEl.paused) {
            try {
              await audioEl.play();
              autoplayBlocked = false;
              if (rfb) statusEl.classList.add('hidden');
            } catch (_) {
              autoplayBlocked = true;
              statusEl.textContent = 'Click anywhere to enable preview audio';
              statusEl.classList.remove('hidden');
            }
          }
        } else if (!audioEl.paused) {
          audioEl.pause();
        }
      } catch (_) {
        // Ignore transient polling hiccups during startup/shutdown
      }
    }

    function connect() {
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      statusEl.textContent = 'Connecting to addrianpod...';
      statusEl.classList.remove('hidden');

      rfb = new RFB(screenEl, buildWsUrl(), { shared: true });
      rfb.scaleViewport = true;
      rfb.resizeSession = false;
      rfb.focusOnClick = true;

      rfb.addEventListener('connect', () => {
        if (!autoplayBlocked) {
          statusEl.classList.add('hidden');
        }
      });

      rfb.addEventListener('disconnect', () => {
        statusEl.textContent = 'Reconnecting to addrianpod...';
        statusEl.classList.remove('hidden');
        reconnectTimer = setTimeout(connect, 1200);
      });
    }

    connect();
    setInterval(pollAudioState, 180);
  </script>
</body>
</html>
"""


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) == 0


def _pick_free_display(start: int = 99) -> int:
    for num in range(start, start + 20):
        lock_file = Path(f"/tmp/.X{num}-lock")
        sock_file = Path(f"/tmp/.X11-unix/X{num}")
        if not lock_file.exists() and not sock_file.exists():
            return num
    return start


def _set_pdeathsig() -> None:
    """Ensure child processes exit if the parent main.py process dies."""
    try:
        import ctypes
        import signal

        libc = ctypes.CDLL("libc.so.6")
        pr_set_pdeathsig = 1
        libc.prctl(pr_set_pdeathsig, signal.SIGTERM)
    except Exception:
        pass


def _build_preview_request_handler(audio_ref: dict[str, Any]) -> type:
    """Create a websockify ProxyRequestHandler subclass serving /__audio/* endpoints."""
    from websockify.websocketproxy import ProxyRequestHandler

    class AddrianPodPreviewHandler(ProxyRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            path_only = self.path.split("?", 1)[0]
            engine = audio_ref.get("engine")

            if path_only == "/__audio/state":
                payload = (
                    engine.get_preview_audio_state()
                    if engine is not None
                    else {"trackId": None, "isPlaying": False, "currentTime": 0.0, "volume": 0.78, "seekSeq": 0, "clickSeq": 0}
                )
                self._send_bytes(200, "application/json", json.dumps(payload).encode("utf-8"))
                return

            if path_only == "/__audio/click":
                wav_bytes = engine.clicker_wav_bytes if engine is not None else b""
                self._send_bytes(200, "audio/wav", wav_bytes)
                return

            if path_only.startswith("/__audio/track/"):
                track_id = path_only[len("/__audio/track/") :].strip("/")
                file_path = engine.get_track_audio_file(track_id) if engine is not None else None
                if not file_path or not os.path.isfile(file_path):
                    self._send_bytes(404, "text/plain", b"Track audio not found")
                    return

                total_size = os.path.getsize(file_path)
                mime, _ = mimetypes.guess_type(file_path)
                ctype = mime or "audio/wav"

                range_hdr = self.headers.get("Range")
                start = 0
                end = total_size - 1
                status = 200
                if range_hdr:
                    m = re.match(r"bytes=(\d*)-(\d*)", range_hdr.strip())
                    if m:
                        if m.group(1):
                            start = int(m.group(1))
                        if m.group(2):
                            end = min(total_size - 1, int(m.group(2)))
                        status = 206

                if start >= total_size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total_size}")
                    self.end_headers()
                    return

                length = end - start + 1
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                with open(file_path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                return

            super().do_GET()

    return AddrianPodPreviewHandler


class HeadlessPreviewBridge:
    """Manages Xvfb + window manager + x11vnc + Python WebSocket/Audio server on port 3000."""

    def __init__(self, width: int = 1220, height: int = 800, web_port: int = 3000) -> None:
        self.width = width
        self.height = height
        self.web_port = web_port
        self.display_num = _pick_free_display(99)
        self.display_str = f":{self.display_num}"
        self.vnc_port = 5900 + (self.display_num % 100)
        self._procs: list[subprocess.Popen[bytes]] = []
        self._audio_ref: dict[str, Any] = {"engine": None}
        self._ws_server: Any = None
        self._ws_thread: Optional[threading.Thread] = None

    @classmethod
    def is_available(cls) -> bool:
        try:
            import websockify  # noqa: F401
        except ImportError:
            return False
        return (
            os.name != "nt"
            and NOVNC_DIR.is_dir()
            and bool(shutil.which("Xvfb"))
            and bool(shutil.which("x11vnc"))
        )

    def attach_audio_engine(self, audio_engine: Any) -> None:
        self._audio_ref["engine"] = audio_engine

    def start(self) -> None:
        from websockify.websocketproxy import WebSocketProxy

        index_file = NOVNC_DIR / "index.html"
        index_file.write_text(NOVNC_INDEX_HTML, encoding="utf-8")

        xvfb_proc = subprocess.Popen(
            [
                "Xvfb",
                self.display_str,
                "-screen",
                "0",
                f"{self.width}x{self.height}x24",
                "-nolisten",
                "tcp",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=_set_pdeathsig,
        )
        self._procs.append(xvfb_proc)

        sock_path = Path(f"/tmp/.X11-unix/X{self.display_num}")
        deadline = time.monotonic() + 5.0
        while not sock_path.exists() and time.monotonic() < deadline:
            time.sleep(0.05)

        os.environ["DISPLAY"] = self.display_str
        env = dict(os.environ)

        if shutil.which("matchbox-window-manager"):
            wm_proc = subprocess.Popen(
                ["matchbox-window-manager", "-use_titlebar", "no"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                preexec_fn=_set_pdeathsig,
            )
            self._procs.append(wm_proc)
            time.sleep(0.15)

        vnc_proc = subprocess.Popen(
            [
                "x11vnc",
                "-display",
                self.display_str,
                "-rfbport",
                str(self.vnc_port),
                "-forever",
                "-shared",
                "-nopw",
                "-quiet",
                "-noxdamage",
                "-wait",
                "12",
                "-defer",
                "12",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=_set_pdeathsig,
        )
        self._procs.append(vnc_proc)

        deadline = time.monotonic() + 5.0
        while not _is_port_open("127.0.0.1", self.vnc_port) and time.monotonic() < deadline:
            time.sleep(0.05)

        handler_cls = _build_preview_request_handler(self._audio_ref)
        proxy = WebSocketProxy(
            RequestHandlerClass=handler_cls,
            listen_host="0.0.0.0",
            listen_port=self.web_port,
            target_host="127.0.0.1",
            target_port=self.vnc_port,
            web=str(NOVNC_DIR),
        )
        self._ws_server = proxy
        self._stop_event = threading.Event()
        lsock = proxy.socket(
            "0.0.0.0",
            self.web_port,
            False,
            False,
            tcp_keepalive=True,
        )
        self._lsock = lsock

        def _handle_client(sock_conn: socket.socket, addr: Any) -> None:
            try:
                proxy.top_new_client(sock_conn, addr)
            except Exception:
                pass
            finally:
                try:
                    sock_conn.close()
                except Exception:
                    pass

        def _serve_loop() -> None:
            import select

            while not self._stop_event.is_set():
                try:
                    ready = select.select([lsock], [], [], 0.4)[0]
                    if lsock in ready:
                        conn, addr = lsock.accept()
                        threading.Thread(target=_handle_client, args=(conn, addr), daemon=True).start()
                except OSError:
                    break
                except Exception:
                    if self._stop_event.is_set():
                        break

        self._ws_thread = threading.Thread(target=_serve_loop, daemon=True)
        self._ws_thread.start()

    def stop(self) -> None:
        if hasattr(self, "_stop_event"):
            self._stop_event.set()
        if hasattr(self, "_lsock") and self._lsock is not None:
            try:
                self._lsock.close()
            except Exception:
                pass
            self._lsock = None
        self._ws_server = None
        for proc in reversed(self._procs):
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self._procs.clear()
