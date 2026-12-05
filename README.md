# addrianpod — Pure Python + Tkinter Desktop Edition

**addrianpod** is an interactive roseberry-pink Y2K music player desktop application built with **Python**, **Tkinter**, **Pillow**, and **pygame**.

## Features Preserved

- **Interactive 3D-Projected Roseberry-Pink iPod**: Drag outside the click wheel to tilt in 3D or flip around to inspect the engraved Mirror Chrome Backplate. Toggle **Snap to Center** or **Free 3D Inspect** from the bottom dock.
- **Tactile Click Wheel**:
  - **MENU** (top), **NEXT** (right, `+5s` in Now Playing), **PLAY/PAUSE** (bottom), **PREV** (left, `-5s` in Now Playing), **SELECT** (center).
  - Circular drag around the click wheel ring or mouse-wheel/touchpad scroll while hovering over the wheel to navigate menus, song lists, settings, volume, and scrub position.
- **Y2K Pixel LCD Screen**: Three backlight themes (`Sakura`, `Lavender`, `Sky`), marquee song/artist titles, album cover art with pixel vinyl fallback, bit-depth/sample-rate metadata, and a 12-band audio spectrum visualizer.
- **Three Panning Panoramic Backdrops**: Switch between `Skatepark`, `Band Stage`, and `Y2K Lounge` from the bottom dock, plus `-` / `+` zoom controls and `Recenter`.
- **Music Search & Discovery + Local Upload**:
  - Click **Upload** in the top-right corner to search **YouTube Music**, **Spotify** (when `SPOTIFY_CLIENT_ID` & `SPOTIFY_CLIENT_SECRET` are set), and **Streaming Catalog** (SoundCloud, Apple Music, Deezer), and auto-import tracks + cover art with one click.
  - Or browse local `.flac`, `.wav`, `.aiff`, `.m4a`, `.alac`, `.aac`, `.ogg`, `.opus`, and `.mp3` files with optional cover art.
- **Local Persistence**: Tracks and metadata are stored locally in `data/addrianpod.db` and `music/`, and preferences (`volume`, `backlight_theme`, `clicker_sound`, `shuffle`, `repeat`, `backdrop`, `zoom_percent`, `auto_return`) persist in `data/settings.json`.

## Project Structure

```text
AddrianPod/
├── main.py
├── requirements.txt
├── README.md
├── documentation/
│   └── migration_notes.md
├── app/
│   ├── __init__.py
│   ├── audio_engine.py
│   ├── audio_inspector.py
│   ├── interface.py
│   ├── ipod_canvas.py
│   ├── ipod_os.py
│   ├── lcd_renderer.py
│   ├── music_library.py
│   ├── music_search.py
│   ├── settings.py
│   └── storage.py
├── assets/
│   ├── backgrounds/
│   ├── fonts/
│   └── icons/
├── music/
└── data/
```

## Running on Windows (or Linux/macOS)

1. Install Python 3.10+ (ensure **tcl/tk and IDLE** are checked during the Windows installer).
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Optional: ensure `ffmpeg` and `ffprobe` are on your `PATH` if importing `.m4a` / `.alac` / `.aac` tracks or HLS streams.
4. Launch addrianpod:
   ```bash
   python main.py
   ```
