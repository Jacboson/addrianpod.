"""Y2K pixel-font 512x384 LCD screen renderer built with Pillow."""

from __future__ import annotations

import math
import os
from typing import Any, Optional
from PIL import Image, ImageDraw, ImageFont

from app.settings import font_path


THEMES: dict[str, dict[str, Any]] = {
    "sakura": {
        "bgTop": (255, 214, 235),
        "bgBottom": (230, 204, 255),
        "headerTop": (255, 184, 220),
        "headerBottom": (249, 168, 212),
        "headerBorder": (190, 24, 93),
        "textMain": (42, 7, 30),
        "textSub": (109, 40, 86),
        "highlightTop": (236, 72, 153),
        "highlightBottom": (190, 24, 93),
        "highlightText": (255, 255, 255),
        "highlightSub": (255, 240, 248),
        "barTrack": (245, 184, 218),
        "barFillA": (219, 39, 119),
        "barFillB": (124, 58, 237),
    },
    "lavender": {
        "bgTop": (228, 218, 255),
        "bgBottom": (199, 220, 255),
        "headerTop": (207, 192, 255),
        "headerBottom": (184, 165, 255),
        "headerBorder": (91, 33, 182),
        "textMain": (30, 15, 69),
        "textSub": (76, 55, 130),
        "highlightTop": (139, 92, 246),
        "highlightBottom": (91, 33, 182),
        "highlightText": (255, 255, 255),
        "highlightSub": (243, 240, 255),
        "barTrack": (200, 184, 250),
        "barFillA": (109, 40, 217),
        "barFillB": (37, 99, 235),
    },
    "sky": {
        "bgTop": (204, 240, 255),
        "bgBottom": (250, 212, 236),
        "headerTop": (168, 227, 255),
        "headerBottom": (125, 211, 252),
        "headerBorder": (3, 105, 161),
        "textMain": (15, 30, 51),
        "textSub": (52, 82, 112),
        "highlightTop": (14, 165, 233),
        "highlightBottom": (3, 105, 161),
        "highlightText": (255, 255, 255),
        "highlightSub": (236, 249, 255),
        "barTrack": (179, 223, 245),
        "barFillA": (2, 132, 199),
        "barFillB": (219, 39, 119),
    },
}


def format_time(sec: float) -> str:
    if not math.isfinite(sec) or sec <= 0:
        return "0:00"
    total = int(math.floor(sec))
    return f"{total // 60}:{total % 60:02d}"


def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024 * 1024:
        return f"{max(1, round(num_bytes / 1024))} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _load_font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = font_path(filename)
    if path.is_file():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    return ImageFont.load_default()


def _make_vertical_gradient(w: int, h: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    strip = Image.new("RGB", (1, max(1, h)))
    px = strip.load()
    denom = max(1, h - 1)
    for y in range(h):
        px[0, y] = _lerp_color(top_rgb, bot_rgb, y / denom)
    return strip.resize((w, h), Image.Resampling.NEAREST)


class Y2KLcdRenderer:
    """Draws the crisp 512x384 addrianpod LCD display into a Pillow Image."""

    WIDTH = 512
    HEIGHT = 384

    def __init__(self) -> None:
        self._cover_cache: dict[str, Image.Image] = {}
        self._bg_cache: dict[str, Image.Image] = {}

        self.font_header = _load_font("Silkscreen-Bold.ttf", 21)
        self.font_list = _load_font("Silkscreen-Bold.ttf", 19)
        self.font_right = _load_font("Silkscreen-Bold.ttf", 16)
        self.font_song = _load_font("Silkscreen-Bold.ttf", 17)
        self.font_sub = _load_font("Silkscreen-Regular.ttf", 13)
        self.font_badge = _load_font("Silkscreen-Bold.ttf", 13)
        self.font_empty_title = _load_font("Silkscreen-Bold.ttf", 21)
        self.font_empty_body = _load_font("VT323-Regular.ttf", 26)
        self.font_np_title = _load_font("Silkscreen-Bold.ttf", 19)
        self.font_np_artist = _load_font("Silkscreen-Regular.ttf", 15)
        self.font_np_time = _load_font("Silkscreen-Bold.ttf", 15)
        self.font_np_mode = _load_font("Silkscreen-Bold.ttf", 11)
        self.font_about_k = _load_font("Silkscreen-Regular.ttf", 16)
        self.font_about_v = _load_font("Silkscreen-Bold.ttf", 16)

    def _get_base_backdrop(self, theme_key: str) -> Image.Image:
        if theme_key in self._bg_cache:
            return self._bg_cache[theme_key].copy()

        pal = THEMES.get(theme_key, THEMES["sakura"])
        base = _make_vertical_gradient(self.WIDTH, self.HEIGHT, pal["bgTop"], pal["bgBottom"]).convert("RGBA")
        # Header gradient bar
        header_h = 56
        header = _make_vertical_gradient(self.WIDTH, header_h, pal["headerTop"], pal["headerBottom"]).convert("RGBA")
        base.paste(header, (0, 0))

        draw = ImageDraw.Draw(base)
        draw.rectangle((0, header_h - 3, self.WIDTH, header_h), fill=pal["headerBorder"] + (255,))
        # Battery glyph on header right
        draw.rectangle((self.WIDTH - 56, 18, self.WIDTH - 22, 38), outline=pal["textMain"] + (255,), width=3)
        draw.rectangle((self.WIDTH - 22, 23, self.WIDTH - 17, 33), fill=pal["textMain"] + (255,))
        draw.rectangle((self.WIDTH - 52, 22, self.WIDTH - 26, 34), fill=(16, 185, 129, 255))

        # Subtle scanlines baked into backdrop
        scan = Image.new("RGBA", (self.WIDTH, self.HEIGHT), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(scan)
        for y in range(0, self.HEIGHT, 4):
            s_draw.line((0, y, self.WIDTH, y), fill=(255, 255, 255, 16))
        base = Image.alpha_composite(base, scan)

        self._bg_cache[theme_key] = base
        return base.copy()

    def _get_cover_image(self, cover_path: Optional[str]) -> Optional[Image.Image]:
        if not cover_path or not os.path.exists(cover_path):
            return None
        if cover_path in self._cover_cache:
            return self._cover_cache[cover_path]
        try:
            img = Image.open(cover_path).convert("RGBA").resize((152, 152), Image.Resampling.LANCZOS)
            mask = Image.new("L", (152, 152), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 151, 151), radius=12, fill=255)
            out = Image.new("RGBA", (152, 152), (0, 0, 0, 0))
            out.paste(img, (0, 0), mask)
            self._cover_cache[cover_path] = out
            return out
        except Exception:
            return None

    def render(
        self,
        os_state: dict[str, Any],
        tracks: list[dict[str, Any]],
        spectrum_bars: list[float],
        elapsed_sec: float,
    ) -> Image.Image:
        theme_key = str(os_state.get("backlightTheme", "sakura"))
        pal = THEMES.get(theme_key, THEMES["sakura"])
        img = self._get_base_backdrop(theme_key)
        draw = ImageDraw.Draw(img)

        header_h = 56
        screen = str(os_state.get("screen", "main"))
        titles = {
            "main": "addrianpod",
            "songs": f"Songs ({len(tracks)})",
            "nowPlaying": "Now Playing",
            "settings": "Settings",
            "about": "About",
        }
        draw.text((18, header_h // 2), titles.get(screen, "addrianpod"), font=self.font_header, fill=pal["textMain"], anchor="lm")

        # Play/Pause header indicator
        if os_state.get("currentTrackId"):
            if os_state.get("isPlaying"):
                draw.polygon(
                    [(self.WIDTH - 88, 18), (self.WIDTH - 71, 28), (self.WIDTH - 88, 38)],
                    fill=pal["textMain"],
                )
            else:
                draw.rectangle((self.WIDTH - 88, 19, self.WIDTH - 82, 37), fill=pal["textMain"])
                draw.rectangle((self.WIDTH - 78, 19, self.WIDTH - 72, 37), fill=pal["textMain"])

        body_top = header_h + 10
        if screen == "main":
            items = [{"label": str(label), "rightText": ">"} for label in os_state.get("mainMenuItems", [])]
            self._render_list(img, draw, items, int(os_state.get("menuIndex", 0)), body_top, pal)
        elif screen == "songs":
            if not tracks:
                self._render_empty_songs(draw, body_top, pal, elapsed_sec)
            else:
                self._render_songs_list(
                    img,
                    draw,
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
            self._render_list(img, draw, items, int(os_state.get("settingsIndex", 0)), body_top, pal)
        elif screen == "nowPlaying":
            self._render_now_playing(img, draw, os_state, spectrum_bars, body_top, pal, elapsed_sec)
        elif screen == "about":
            self._render_about(draw, os_state, tracks, body_top, pal)

        # Outer 4px LCD frame
        draw.rectangle((1, 1, self.WIDTH - 2, self.HEIGHT - 2), outline=pal["headerBorder"], width=4)
        return img

    def _draw_highlight_pill(
        self,
        img: Image.Image,
        x: int,
        y: int,
        w: int,
        h: int,
        pal: dict[str, Any],
    ) -> None:
        grad = _make_vertical_gradient(w, h, pal["highlightTop"], pal["highlightBottom"]).convert("RGBA")
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=9, fill=255)
        img.paste(grad, (x, y), mask)

    def _render_list(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        items: list[dict[str, str]],
        selected_index: int,
        top_y: int,
        pal: dict[str, Any],
    ) -> None:
        row_h = 54
        max_visible = 5
        start_idx = max(0, min(selected_index - 2, max(0, len(items) - max_visible)))
        for i in range(min(max_visible, len(items) - start_idx)):
            idx = start_idx + i
            item = items[idx]
            y = top_y + i * row_h
            selected = idx == selected_index
            if selected:
                self._draw_highlight_pill(img, 12, y + 2, self.WIDTH - 24, row_h - 6, pal)
            fg = pal["highlightText"] if selected else pal["textMain"]
            rfg = pal["highlightText"] if selected else pal["textSub"]
            draw.text((26, y + row_h // 2), item["label"][:20], font=self.font_list, fill=fg, anchor="lm")
            draw.text((self.WIDTH - 26, y + row_h // 2), item["rightText"], font=self.font_right, fill=rfg, anchor="rm")

    def _render_songs_list(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        tracks: list[dict[str, Any]],
        selected_index: int,
        current_track_id: Optional[str],
        top_y: int,
        pal: dict[str, Any],
    ) -> None:
        row_h = 56
        max_visible = 5
        start_idx = max(0, min(selected_index - 2, max(0, len(tracks) - max_visible)))
        for i in range(min(max_visible, len(tracks) - start_idx)):
            idx = start_idx + i
            tr = tracks[idx]
            y = top_y + i * row_h
            selected = idx == selected_index
            is_cur = tr.get("id") == current_track_id
            if selected:
                self._draw_highlight_pill(img, 12, y + 2, self.WIDTH - 24, row_h - 6, pal)
            fg = pal["highlightText"] if selected else pal["textMain"]
            sfg = pal["highlightSub"] if selected else pal["textSub"]
            prefix = ">> " if is_cur else ""
            title = (prefix + str(tr.get("song_name", "")))[:20]
            artist = str(tr.get("artist_name", ""))[:22]
            fmt = str(tr.get("format_label", ""))
            draw.text((24, y + 20), title, font=self.font_song, fill=fg, anchor="lm")
            draw.text((24, y + 41), artist, font=self.font_sub, fill=sfg, anchor="lm")
            draw.text((self.WIDTH - 24, y + 28), fmt, font=self.font_badge, fill=sfg, anchor="rm")

    def _render_empty_songs(
        self,
        draw: ImageDraw.ImageDraw,
        top_y: int,
        pal: dict[str, Any],
        elapsed_sec: float,
    ) -> None:
        bounce = int(round(math.sin(elapsed_sec * 3.2) * 4))
        nx = self.WIDTH // 2 - 20
        ny = top_y + 32 + bounce
        c = pal["highlightBottom"]
        draw.rectangle((nx + 12, ny, nx + 36, ny + 8), fill=c)
        draw.rectangle((nx + 12, ny, nx + 19, ny + 42), fill=c)
        draw.rectangle((nx + 29, ny, nx + 36, ny + 36), fill=c)
        draw.rectangle((nx, ny + 34, nx + 18, ny + 46), fill=c)
        draw.rectangle((nx + 18, ny + 28, nx + 36, ny + 40), fill=c)

        draw.text((self.WIDTH // 2, top_y + 125), "NO SONGS YET", font=self.font_empty_title, fill=pal["textMain"], anchor="mm")
        draw.text((self.WIDTH // 2, top_y + 162), "Use Upload in the top-right", font=self.font_empty_body, fill=pal["textSub"], anchor="mm")
        draw.text((self.WIDTH // 2, top_y + 190), "corner to drop your tracks", font=self.font_empty_body, fill=pal["textSub"], anchor="mm")
        draw.text((self.WIDTH // 2, top_y + 238), "FLAC · WAV · AIFF · ALAC · MP3", font=self.font_badge, fill=c, anchor="mm")

    def _render_now_playing(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        os_state: dict[str, Any],
        spectrum_bars: list[float],
        top_y: int,
        pal: dict[str, Any],
        elapsed_sec: float,
    ) -> None:
        tr = os_state.get("currentTrack")
        if not tr:
            self._render_empty_songs(draw, top_y, pal, elapsed_sec)
            return

        art_x, art_y, art_size = 20, top_y + 12, 152
        cover = self._get_cover_image(tr.get("cover_path"))
        if cover is not None:
            img.paste(cover, (art_x, art_y), cover)
        else:
            self._draw_pixel_vinyl_fallback(img, art_x, art_y, art_size, pal)
        draw.rounded_rectangle(
            (art_x, art_y, art_x + art_size - 1, art_y + art_size - 1),
            radius=12,
            outline=pal["headerBorder"],
            width=3,
        )

        meta_x = art_x + art_size + 18
        song_txt = self._marquee_slice(str(tr.get("song_name", "")), 14, elapsed_sec)
        artist_txt = self._marquee_slice(str(tr.get("artist_name", "")), 16, elapsed_sec)
        draw.text((meta_x, art_y + 20), song_txt, font=self.font_np_title, fill=pal["textMain"], anchor="lm")
        draw.text((meta_x, art_y + 50), artist_txt, font=self.font_np_artist, fill=pal["textSub"], anchor="lm")

        sr = int(tr.get("sample_rate", 44100) or 44100)
        sr_khz = f"{sr // 1000}" if sr % 1000 == 0 else f"{sr / 1000:.1f}"
        bit_depth = int(tr.get("bit_depth", 16) or 16)
        fmt = str(tr.get("format_label", ""))
        draw.text((meta_x, art_y + 82), f"{bit_depth}b · {sr_khz}kHz {fmt}", font=self.font_badge, fill=pal["highlightBottom"], anchor="lm")

        # 12-band spectrum visualizer
        viz_y = art_y + 146
        bar_w = 14
        bar_gap = 5
        for i in range(min(12, len(spectrum_bars))):
            level = float(spectrum_bars[i])
            bh = max(6, round(level * 48))
            bx = meta_x + i * (bar_w + bar_gap)
            bar_color = _lerp_color(pal["barFillA"], pal["barFillB"], 0.45)
            draw.rectangle((bx, viz_y - bh, bx + bar_w, viz_y), fill=bar_color)
            draw.rectangle((bx, viz_y - bh, bx + bar_w, viz_y - bh + max(2, bh // 3)), fill=pal["barFillB"])

        # Progress or Volume bar
        bar_x = 22
        bar_y = top_y + 206
        bar_w_total = self.WIDTH - 44
        bar_h = 20
        draw.rounded_rectangle((bar_x, bar_y, bar_x + bar_w_total, bar_y + bar_h), radius=10, fill=pal["barTrack"])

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
            fill_w = max(20, int(bar_w_total * ratio))
            draw.rounded_rectangle((bar_x, bar_y, bar_x + fill_w, bar_y + bar_h), radius=10, fill=pal["barFillA"])

        draw.text((bar_x, bar_y + 40), format_time(cur_time), font=self.font_np_time, fill=pal["textMain"], anchor="lm")
        center_label = f"VOL {round(volume * 100)}% · <<>> ±5S" if wheel_mode == "volume" else "SCRUB · <<>> ±5S"
        draw.text((self.WIDTH // 2, bar_y + 40), center_label, font=self.font_np_mode, fill=pal["highlightBottom"], anchor="mm")
        draw.text((self.WIDTH - bar_x, bar_y + 40), format_time(duration), font=self.font_np_time, fill=pal["textMain"], anchor="rm")

    def _render_about(
        self,
        draw: ImageDraw.ImageDraw,
        os_state: dict[str, Any],
        tracks: list[dict[str, Any]],
        top_y: int,
        pal: dict[str, Any],
    ) -> None:
        lines = [
            ("Model", "addrianpod Pink"),
            ("Songs", f"{len(tracks)}"),
            ("Storage", format_bytes(int(os_state.get("totalBytes", 0) or 0))),
            ("Audio Engine", "Hi-Res Lossless"),
            ("LCD Theme", str(os_state.get("backlightTheme", "sakura")).upper()),
        ]
        for i, (k, v) in enumerate(lines):
            y = top_y + 26 + i * 48
            draw.text((26, y), k, font=self.font_about_k, fill=pal["textSub"], anchor="lm")
            draw.text((self.WIDTH - 26, y), v, font=self.font_about_v, fill=pal["textMain"], anchor="rm")

    def _draw_pixel_vinyl_fallback(
        self,
        img: Image.Image,
        x: int,
        y: int,
        size: int,
        pal: dict[str, Any],
    ) -> None:
        bg = _make_vertical_gradient(size, size, pal["headerTop"], pal["bgBottom"]).convert("RGBA")
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=12, fill=255)
        img.paste(bg, (x, y), mask)

        draw = ImageDraw.Draw(img)
        cx = x + size // 2
        cy = y + size // 2
        r1 = int(size * 0.34)
        r2 = int(size * 0.14)
        r3 = int(size * 0.04)
        draw.ellipse((cx - r1, cy - r1, cx + r1, cy + r1), fill=(59, 29, 51, 255))
        draw.ellipse((cx - r2, cy - r2, cx + r2, cy + r2), fill=pal["highlightTop"] + (255,))
        draw.ellipse((cx - r3, cy - r3, cx + r3, cy + r3), fill=(255, 255, 255, 255))

    @staticmethod
    def _marquee_slice(text: str, max_chars: int, elapsed_sec: float) -> str:
        if len(text) <= max_chars:
            return text
        padded = f"{text}   ·   "
        offset = int(math.floor(elapsed_sec * 3.0)) % len(padded)
        doubled = padded + padded
        return doubled[offset : offset + max_chars]
