# AddrianPod Migration Notes (Web/Pyodide to Pure Python + Tkinter)

## Architecture Mapping

| Original Web Implementation | Pure Python + Tkinter Desktop Equivalent |
|---|---|
| `index.html` + Tailwind DOM shell (`python_client/main.py`) | Native `tkinter` & `tkinter.ttk` widgets in `app/interface.py` launched by `main.py` |
| Three.js WebGL 3D scene (`python_client/ipod_scene.py`) | 3D perspective-projected Pillow + `tkinter.Canvas` renderer in `app/ipod_canvas.py` |
| HTML5 2D Canvas LCD (`python_client/lcd_renderer.py`) | Pillow `512x384` LCD compositor with bundled `Silkscreen` & `VT323` fonts in `app/lcd_renderer.py` |
| Web Audio API + `AudioContext` (`python_client/audio_engine.py`) | `pygame.mixer.music` playback + synthesized PCM piezo clicker tick + `numpy` 12-band FFT spectrum in `app/audio_engine.py` |
| IndexedDB offline cache + HTTP server (`python_app/server.py`) | Direct local `music/` media storage + `sqlite3` database in `app/storage.py` |
| Server/client state sync via JSON endpoints | Direct JSON persistence in `data/settings.json` (`app/settings.py`) + local `app/ipod_os.py` |
| HTTP `/api/music/search` & `/api/music/import` | Background-threaded `app/music_search.py` using `threading` and `root.after(...)` UI dispatch |

## Intentional Desktop Adaptations & Notes

1. **3D Viewport Rendering**: Because Tkinter does not embed a WebGL shader pipeline, `app/ipod_canvas.py` projects the front roseberry-pink shell, 3D side bevels, top Hold switch / 3.5mm jack, bottom 30-pin dock port, and engraved Chrome Backplate onto a `tkinter.Canvas` via 3D rotation math and Pillow perspective transforms. All gestures (wheel clicks, circular dragging, touchpad/mousewheel scrolling, orbit dragging, zoom, recenter, and Snap-to-Center) work identically.
2. **Drag-and-Drop File Picker**: Tkinter does not ship built-in OS file drag-and-drop without extra C extensions, so clicking the **Choose audio file** or **Cover art** cards opens native OS file selection dialogs (`tkinter.filedialog.askopenfilename`).
3. **High-Res Codec Support**: `.wav`, `.flac`, `.ogg`, and `.mp3` load directly in `pygame.mixer.music`. Proprietary containers such as `.m4a`, `.alac`, `.aac`, and SoundCloud HLS streams are decoded cleanly to cached `.wav` files via `ffmpeg` when available on `PATH`.
4. **Offline PWA Removal**: Browser Service Worker (`sw.js`) and Web App Manifest (`manifest.webmanifest`) were removed because the application now runs natively offline on the desktop.
5. **Cloud Preview Viewer (`app/preview_display.py`)**: On Windows (and desktop OSes with an active display), `python main.py` launches the native Tkinter window directly. When executed inside a headless Linux preview container without `$DISPLAY`, `main.py` starts an isolated `Xvfb` + `matchbox-window-manager` + `x11vnc` + `noVNC` (`websockify` on port `3000`) display bridge so the real running Tkinter application is interactive inside the preview viewport.
