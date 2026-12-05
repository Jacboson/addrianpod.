"""Y2K pixel-font 512x384 2D Canvas LCD renderer written in Python (Pyodide)."""

from __future__ import annotations

import math
from typing import Any, Optional
import js


THEMES: dict[str, dict[str, str]] = {
    "sakura": {
        "bgTop": "#FFD6EB",
        "bgBottom": "#E6CCFF",
        "headerTop": "#FFB8DC",
        "headerBottom": "#F9A8D4",
        "headerBorder": "#BE185D",
        "textMain": "#2A071E",
        "textSub": "#6D2856",
        "highlightTop": "#EC4899",
        "highlightBottom": "#BE185D",
        "highlightText": "#FFFFFF",
        "glowAccent": "rgba(236, 72, 153, 0.25)",
        "barTrack": "#F5B8DA",
        "barFillA": "#DB2777",
        "barFillB": "#7C3AED",
    },
    "lavender": {
        "bgTop": "#E4DAFF",
        "bgBottom": "#C7DCFF",
        "headerTop": "#CFC0FF",
        "headerBottom": "#B8A5FF",
        "headerBorder": "#5B21B6",
        "textMain": "#1E0F45",
        "textSub": "#4C3782",
        "highlightTop": "#8B5CF6",
        "highlightBottom": "#5B21B6",
        "highlightText": "#FFFFFF",
        "glowAccent": "rgba(139, 92, 246, 0.25)",
        "barTrack": "#C8B8FA",
        "barFillA": "#6D28D9",
        "barFillB": "#2563EB",
    },
    "sky": {
        "bgTop": "#CCF0FF",
        "bgBottom": "#FAD4EC",
        "headerTop": "#A8E3FF",
        "headerBottom": "#7DD3FC",
        "headerBorder": "#0369A1",
        "textMain": "#0F1E33",
        "textSub": "#345270",
        "highlightTop": "#0EA5E9",
        "highlightBottom": "#0369A1",
        "highlightText": "#FFFFFF",
        "glowAccent": "rgba(14, 165, 233, 0.22)",
        "barTrack": "#B3DFF5",
        "barFillA": "#0284C7",
        "barFillB": "#DB2777",
    },
}


def format_time(sec: float) -> str:
    if not math.isfinite(sec) or sec <= 0:
        return "0:00"
    total = int(math.floor(sec))
    m = total // 60
    s = total % 60
    return f"{m}:{s:02d}"


def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024 * 1024:
        return f"{max(1, round(num_bytes / 1024))} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def draw_rounded_rect(ctx: Any, x: float, y: float, w: float, h: float, r: float) -> None:
    ctx.beginPath()
    ctx.moveTo(x + r, y)
    ctx.lineTo(x + w - r, y)
    ctx.quadraticCurveTo(x + w, y, x + w, y + r)
    ctx.lineTo(x + w, y + h - r)
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h)
    ctx.lineTo(x + r, y + h)
    ctx.quadraticCurveTo(x, y + h, x, y + h - r)
    ctx.lineTo(x, y + r)
    ctx.quadraticCurveTo(x, y, x + r, y)
    ctx.closePath()


class Y2KLcdRenderer:
    def __init__(self) -> None:
        self.canvas = js.document.createElement("canvas")
        self.canvas.width = 512
        self.canvas.height = 384
        self.ctx = self.canvas.getContext("2d")
        if not self.ctx:
            raise RuntimeError("Could not initialize 2D LCD canvas")
        self._cover_cache: dict[str, Any] = {}

    def preload_cover(self, url: Optional[str]) -> None:
        if not url or url in self._cover_cache:
            return
        img = js.Image.new()
        img.crossOrigin = "anonymous"
        img.src = url
        self._cover_cache[url] = img

    def render(
        self,
        os_state: dict[str, Any],
        tracks: list[dict[str, Any]],
        spectrum_bars: list[float],
        elapsed_sec: float,
    ) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        h = float(self.canvas.height)
        theme_key = str(os_state.get("backlightTheme", "sakura"))
        pal = THEMES.get(theme_key, THEMES["sakura"])

        # 1. High-contrast Y2K pastel gradient backdrop
        bg_grad = ctx.createLinearGradient(0, 0, 0, h)
        bg_grad.addColorStop(0, pal["bgTop"])
        bg_grad.addColorStop(1, pal["bgBottom"])
        ctx.fillStyle = bg_grad
        ctx.fillRect(0, 0, w, h)

        orb = ctx.createRadialGradient(w * 0.78, h * 0.3, 14, w * 0.78, h * 0.3, 210)
        orb.addColorStop(0, pal["glowAccent"])
        orb.addColorStop(1, "rgba(255,255,255,0)")
        ctx.fillStyle = orb
        ctx.fillRect(0, 0, w, h)

        # 2. Top LCD Status Header
        header_h = 56.0
        h_grad = ctx.createLinearGradient(0, 0, 0, header_h)
        h_grad.addColorStop(0, pal["headerTop"])
        h_grad.addColorStop(1, pal["headerBottom"])
        ctx.fillStyle = h_grad
        ctx.fillRect(0, 0, w, header_h)

        ctx.fillStyle = pal["headerBorder"]
        ctx.fillRect(0, header_h - 3, w, 3)

        screen = str(os_state.get("screen", "main"))
        screen_titles = {
            "main": "addrianpod",
            "songs": f"Songs ({len(tracks)})",
            "nowPlaying": "Now Playing",
            "settings": "Settings",
            "about": "About",
        }

        ctx.font = '700 22px "Silkscreen", monospace'
        ctx.fillStyle = pal["textMain"]
        ctx.textBaseline = "middle"
        ctx.textAlign = "left"
        ctx.fillText(screen_titles.get(screen, "addrianpod"), 18, header_h / 2 + 1)

        # Play/Pause indicator glyph
        if os_state.get("currentTrackId"):
            ctx.fillStyle = pal["textMain"]
            if os_state.get("isPlaying"):
                ctx.beginPath()
                ctx.moveTo(w - 88, 18)
                ctx.lineTo(w - 71, 28)
                ctx.lineTo(w - 88, 38)
                ctx.closePath()
                ctx.fill()
            else:
                ctx.fillRect(w - 88, 19, 6, 18)
                ctx.fillRect(w - 78, 19, 6, 18)

        # Crisp pixel battery glyph
        ctx.strokeStyle = pal["textMain"]
        ctx.lineWidth = 3
        ctx.strokeRect(w - 56, 18, 34, 20)
        ctx.fillStyle = pal["textMain"]
        ctx.fillRect(w - 22, 23, 5, 10)
        ctx.fillStyle = "#10B981"
        ctx.fillRect(w - 52, 22, 26, 12)

        # 3. Body screen content
        body_top = header_h + 10
        if screen == "main":
            items = [
                {"label": str(label), "rightText": ">"}
                for label in os_state.get("mainMenuItems", [])
            ]
            self._render_list(items, int(os_state.get("menuIndex", 0)), body_top, pal)
        elif screen == "songs":
            if not tracks:
                self._render_empty_songs(body_top, pal, elapsed_sec)
            else:
                self._render_songs_list(
                    tracks,
                    int(os_state.get("songsIndex", 0)),
                    os_state.get("currentTrackId"),
                    body_top,
                    pal,
                )
        elif screen == "settings":
            items = [
                {"label": str(it.get("label", "")), "rightText": str(it.get("value", ""))}
                for it in os_state.get("settingsItems", [])
            ]
            self._render_list(items, int(os_state.get("settingsIndex", 0)), body_top, pal)
        elif screen == "nowPlaying":
            self._render_now_playing(os_state, spectrum_bars, body_top, pal, elapsed_sec)
        elif screen == "about":
            self._render_about(os_state, tracks, body_top, pal)

        # 4. Crisp inner LCD frame + gentle scanlines
        ctx.strokeStyle = pal["headerBorder"]
        ctx.lineWidth = 4
        ctx.strokeRect(2, 2, w - 4, h - 4)

        ctx.fillStyle = "rgba(255, 255, 255, 0.05)"
        y = 0
        while y < int(h):
            ctx.fillRect(0, y, w, 1)
            y += 4

    def _render_list(
        self,
        items: list[dict[str, str]],
        selected_index: int,
        top_y: float,
        pal: dict[str, str],
    ) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        row_h = 54.0
        max_visible = 5
        start_idx = max(0, min(selected_index - 2, max(0, len(items) - max_visible)))

        for i in range(min(max_visible, len(items) - start_idx)):
            idx = start_idx + i
            item = items[idx]
            y = top_y + i * row_h
            selected = idx == selected_index

            if selected:
                g = ctx.createLinearGradient(0, y, 0, y + row_h - 4)
                g.addColorStop(0, pal["highlightTop"])
                g.addColorStop(1, pal["highlightBottom"])
                ctx.fillStyle = g
                draw_rounded_rect(ctx, 12, y + 2, w - 24, row_h - 6, 9)
                ctx.fill()

            ctx.font = '700 20px "Silkscreen", monospace'
            ctx.fillStyle = pal["highlightText"] if selected else pal["textMain"]
            ctx.textBaseline = "middle"
            ctx.textAlign = "left"
            ctx.fillText(item["label"][:20], 26, y + row_h / 2)

            ctx.font = '700 17px "Silkscreen", monospace'
            ctx.textAlign = "right"
            ctx.fillStyle = pal["highlightText"] if selected else pal["textSub"]
            ctx.fillText(item["rightText"], w - 26, y + row_h / 2)
            ctx.textAlign = "left"

    def _render_songs_list(
        self,
        tracks: list[dict[str, Any]],
        selected_index: int,
        current_track_id: Optional[str],
        top_y: float,
        pal: dict[str, str],
    ) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        row_h = 56.0
        max_visible = 5
        start_idx = max(0, min(selected_index - 2, max(0, len(tracks) - max_visible)))

        for i in range(min(max_visible, len(tracks) - start_idx)):
            idx = start_idx + i
            tr = tracks[idx]
            y = top_y + i * row_h
            selected = idx == selected_index
            is_current = tr.get("id") == current_track_id

            if selected:
                g = ctx.createLinearGradient(0, y, 0, y + row_h - 4)
                g.addColorStop(0, pal["highlightTop"])
                g.addColorStop(1, pal["highlightBottom"])
                ctx.fillStyle = g
                draw_rounded_rect(ctx, 12, y + 2, w - 24, row_h - 6, 9)
                ctx.fill()

            ctx.font = '700 18px "Silkscreen", monospace'
            ctx.fillStyle = pal["highlightText"] if selected else pal["textMain"]
            ctx.textBaseline = "middle"
            ctx.textAlign = "left"
            prefix = "♪ " if is_current else ""
            title = (prefix + str(tr.get("song_name", "")))[:20]
            ctx.fillText(title, 24, y + 20)

            ctx.font = '400 14px "Silkscreen", monospace'
            ctx.fillStyle = "rgba(255,255,255,0.92)" if selected else pal["textSub"]
            ctx.fillText(str(tr.get("artist_name", ""))[:22], 24, y + 41)

            ctx.textAlign = "right"
            ctx.font = '700 14px "Silkscreen", monospace'
            ctx.fillText(str(tr.get("format_label", "")), w - 24, y + 28)
            ctx.textAlign = "left"

    def _render_empty_songs(self, top_y: float, pal: dict[str, str], elapsed_sec: float) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        bounce = math.sin(elapsed_sec * 3.2) * 4

        ctx.fillStyle = pal["highlightBottom"]
        nx = w / 2 - 20
        ny = top_y + 32 + bounce
        ctx.fillRect(nx + 12, ny, 24, 8)
        ctx.fillRect(nx + 12, ny, 7, 42)
        ctx.fillRect(nx + 29, ny, 7, 36)
        ctx.fillRect(nx, ny + 34, 18, 12)
        ctx.fillRect(nx + 18, ny + 28, 18, 12)

        ctx.textAlign = "center"
        ctx.font = '700 22px "Silkscreen", monospace'
        ctx.fillStyle = pal["textMain"]
        ctx.fillText("NO SONGS YET", w / 2, top_y + 125)

        ctx.font = '400 24px "VT323", monospace'
        ctx.fillStyle = pal["textSub"]
        ctx.fillText("Use Upload in the top-right", w / 2, top_y + 162)
        ctx.fillText("corner to drop your tracks", w / 2, top_y + 190)

        ctx.font = '700 14px "Silkscreen", monospace'
        ctx.fillStyle = pal["highlightBottom"]
        ctx.fillText("FLAC · WAV · AIFF · ALAC · MP3", w / 2, top_y + 238)
        ctx.textAlign = "left"

    def _render_now_playing(
        self,
        os_state: dict[str, Any],
        spectrum_bars: list[float],
        top_y: float,
        pal: dict[str, str],
        elapsed_sec: float,
    ) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        tr = os_state.get("currentTrack")
        if not tr:
            self._render_empty_songs(top_y, pal, elapsed_sec)
            return

        art_x = 20.0
        art_y = top_y + 12.0
        art_size = 152.0

        ctx.save()
        draw_rounded_rect(ctx, art_x, art_y, art_size, art_size, 12)
        ctx.clip()

        cover_url = tr.get("cover_url")
        if cover_url:
            self.preload_cover(cover_url)
            img = self._cover_cache.get(cover_url)
            if img and img.complete and img.naturalWidth > 0:
                ctx.drawImage(img, art_x, art_y, art_size, art_size)
            else:
                self._draw_pixel_vinyl_fallback(art_x, art_y, art_size, pal)
        else:
            self._draw_pixel_vinyl_fallback(art_x, art_y, art_size, pal)
        ctx.restore()

        ctx.strokeStyle = pal["headerBorder"]
        ctx.lineWidth = 3
        draw_rounded_rect(ctx, art_x, art_y, art_size, art_size, 12)
        ctx.stroke()

        meta_x = art_x + art_size + 18
        meta_max_w = w - meta_x - 18

        ctx.font = '700 20px "Silkscreen", monospace'
        ctx.fillStyle = pal["textMain"]
        ctx.fillText(
            self._marquee_slice(str(tr.get("song_name", "")), 14, elapsed_sec),
            meta_x,
            art_y + 20,
            meta_max_w,
        )

        ctx.font = '400 16px "Silkscreen", monospace'
        ctx.fillStyle = pal["textSub"]
        ctx.fillText(
            self._marquee_slice(str(tr.get("artist_name", "")), 16, elapsed_sec),
            meta_x,
            art_y + 50,
            meta_max_w,
        )

        sr = int(tr.get("sample_rate", 44100) or 44100)
        sr_khz = f"{sr // 1000}" if sr % 1000 == 0 else f"{sr / 1000:.1f}"
        bit_depth = int(tr.get("bit_depth", 16) or 16)
        fmt = str(tr.get("format_label", ""))
        ctx.font = '700 14px "Silkscreen", monospace'
        ctx.fillStyle = pal["highlightBottom"]
        ctx.fillText(f"{bit_depth}b · {sr_khz}kHz {fmt}", meta_x, art_y + 82, meta_max_w)

        viz_y = art_y + 146
        bar_w = 14
        bar_gap = 5
        for i in range(min(12, len(spectrum_bars))):
            level = float(spectrum_bars[i])
            bh = max(6, round(level * 48))
            bx = meta_x + i * (bar_w + bar_gap)
            bar_grad = ctx.createLinearGradient(0, viz_y - bh, 0, viz_y)
            bar_grad.addColorStop(0, pal["barFillB"])
            bar_grad.addColorStop(1, pal["barFillA"])
            ctx.fillStyle = bar_grad
            ctx.fillRect(bx, viz_y - bh, bar_w, bh)

        bar_x = 22.0
        bar_y = top_y + 206
        bar_w_total = w - 44
        bar_h = 20.0

        ctx.fillStyle = pal["barTrack"]
        draw_rounded_rect(ctx, bar_x, bar_y, bar_w_total, bar_h, 10)
        ctx.fill()

        wheel_mode = str(os_state.get("wheelMode", "volume"))
        cur_time = float(os_state.get("currentTime", 0.0) or 0.0)
        duration = float(os_state.get("duration", 0.0) or 0.0)
        volume = float(os_state.get("volume", 0.78) or 0.0)

        if wheel_mode == "volume":
            ratio = volume
        elif duration > 0:
            ratio = min(1.0, cur_time / duration)
        else:
            ratio = 0.0

        if ratio > 0.01:
            fill_grad = ctx.createLinearGradient(bar_x, 0, bar_x + bar_w_total, 0)
            fill_grad.addColorStop(0, pal["barFillA"])
            fill_grad.addColorStop(1, pal["barFillB"])
            ctx.fillStyle = fill_grad
            draw_rounded_rect(ctx, bar_x, bar_y, max(20.0, bar_w_total * ratio), bar_h, 10)
            ctx.fill()

        ctx.font = '700 16px "Silkscreen", monospace'
        ctx.fillStyle = pal["textMain"]
        ctx.fillText(format_time(cur_time), bar_x, bar_y + 40)

        ctx.textAlign = "center"
        ctx.font = '700 12px "Silkscreen", monospace'
        ctx.fillStyle = pal["highlightBottom"]
        center_label = (
            f"VOL {round(volume * 100)}% · ◀▶ ±5S"
            if wheel_mode == "volume"
            else "SCRUB · ◀▶ ±5S"
        )
        ctx.fillText(center_label, w / 2, bar_y + 40)

        ctx.textAlign = "right"
        ctx.font = '700 16px "Silkscreen", monospace'
        ctx.fillStyle = pal["textMain"]
        ctx.fillText(format_time(duration), w - bar_x, bar_y + 40)
        ctx.textAlign = "left"

    def _render_about(
        self,
        os_state: dict[str, Any],
        tracks: list[dict[str, Any]],
        top_y: float,
        pal: dict[str, str],
    ) -> None:
        ctx = self.ctx
        w = float(self.canvas.width)
        lines = [
            ("Model", "addrianpod Pink"),
            ("Songs", f"{len(tracks)}"),
            ("Storage", format_bytes(int(os_state.get("totalBytes", 0) or 0))),
            ("Audio Engine", "Hi-Res Lossless"),
            ("LCD Theme", str(os_state.get("backlightTheme", "sakura")).upper()),
        ]
        for i, (k, v) in enumerate(lines):
            y = top_y + 26 + i * 48
            ctx.font = '400 17px "Silkscreen", monospace'
            ctx.fillStyle = pal["textSub"]
            ctx.textAlign = "left"
            ctx.fillText(k, 26, y)

            ctx.textAlign = "right"
            ctx.font = '700 17px "Silkscreen", monospace'
            ctx.fillStyle = pal["textMain"]
            ctx.fillText(v, w - 26, y)
        ctx.textAlign = "left"

    def _draw_pixel_vinyl_fallback(
        self,
        x: float,
        y: float,
        size: float,
        pal: dict[str, str],
    ) -> None:
        ctx = self.ctx
        grad = ctx.createLinearGradient(x, y, x + size, y + size)
        grad.addColorStop(0, pal["headerTop"])
        grad.addColorStop(1, pal["bgBottom"])
        ctx.fillStyle = grad
        ctx.fillRect(x, y, size, size)

        cx = x + size / 2
        cy = y + size / 2
        ctx.fillStyle = "#3B1D33"
        ctx.beginPath()
        ctx.arc(cx, cy, size * 0.34, 0, math.pi * 2)
        ctx.fill()

        ctx.fillStyle = pal["highlightTop"]
        ctx.beginPath()
        ctx.arc(cx, cy, size * 0.14, 0, math.pi * 2)
        ctx.fill()

        ctx.fillStyle = "#FFFFFF"
        ctx.beginPath()
        ctx.arc(cx, cy, size * 0.04, 0, math.pi * 2)
        ctx.fill()

    def _marquee_slice(self, text: str, max_chars: int, elapsed_sec: float) -> str:
        if len(text) <= max_chars:
            return text
        padded = f"{text}   ·   "
        offset = int(math.floor(elapsed_sec * 3.0)) % len(padded)
        doubled = padded + padded
        return doubled[offset : offset + max_chars]
