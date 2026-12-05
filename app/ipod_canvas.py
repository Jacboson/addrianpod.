"""3D-projected Roseberry-Pink addrianpod Canvas renderer and interactive click-wheel controller."""

from __future__ import annotations

import math
import time
import tkinter as tk
from typing import Any, Callable, Optional
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageTk

from app.lcd_renderer import Y2KLcdRenderer
from app.settings import BACKDROP_PATHS, font_path

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None


DEFAULT_ZOOM_Z = 7.1
MIN_ZOOM_Z = 4.4
MAX_ZOOM_Z = 10.8


def _solve_perspective_coeffs(
    src_pts: list[tuple[float, float]],
    dst_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    """Compute Pillow Image.Transform.PERSPECTIVE coefficients mapping dst -> src."""
    matrix: list[list[float]] = []
    rhs: list[float] = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        matrix.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -sx * dx, -sx * dy])
        rhs.append(sx)
        matrix.append([0.0, 0.0, 0.0, dx, dy, 1.0, -sy * dx, -sy * dy])
        rhs.append(sy)

    n = 8
    aug = [matrix[i] + [rhs[i]] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[pivot] = aug[pivot], aug[col]
        div = aug[col][col]
        if abs(div) < 1e-10:
            return (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
        for c in range(col, n + 1):
            aug[col][c] /= div
        for r in range(n):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                for c in range(col, n + 1):
                    aug[r][c] -= factor * aug[col][c]
    return tuple(aug[i][n] for i in range(n))


def _load_ttf(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = font_path(filename)
    if path.is_file():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    return ImageFont.load_default()


def _damp(current: float, target: float, lambd: float, dt: float) -> float:
    return target + (current - target) * math.exp(-lambd * dt)


def _rounded_rect_perimeter(
    hw: float,
    hh: float,
    radius: float,
    steps_per_corner: int = 7,
) -> list[tuple[float, float]]:
    """Sample ordered clockwise 2D points along a rounded rectangle silhouette."""
    r = min(radius, hw * 0.45, hh * 0.45)
    corners = [
        (-hw + r, hh - r, math.pi, math.pi * 0.5),          # Top-left
        (hw - r, hh - r, math.pi * 0.5, 0.0),               # Top-right
        (hw - r, -hh + r, 0.0, -math.pi * 0.5),             # Bottom-right
        (-hw + r, -hh + r, -math.pi * 0.5, -math.pi),       # Bottom-left
    ]
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for i in range(steps_per_corner + 1):
            t = i / steps_per_corner
            ang = a0 + (a1 - a0) * t
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


class IPodCanvasView:
    """Renders the panning backdrop + 3D-projected addrianpod with real interactive click wheel."""

    # Normalized body dimensions matching the Three.js model proportions
    BODY_W = 2.42
    BODY_H = 4.06
    CORNER_R = 0.27
    WHEEL_CENTER_Y = -0.84
    WHEEL_OUTER_R = 0.84
    WHEEL_INNER_R = 0.30
    SCREEN_CENTER_Y = 0.98
    SCREEN_W = 1.96
    SCREEN_H = 1.47

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_wheel_action: Callable[[str, int], None],
        on_screen_tap_hint: Callable[[], None],
        on_zoom_change: Optional[Callable[[int], None]],
        get_spectrum_bars: Callable[[], list[float]],
        initial_backdrop: str = "skate",
    ) -> None:
        self.on_wheel_action = on_wheel_action
        self.on_screen_tap_hint = on_screen_tap_hint
        self.on_zoom_change = on_zoom_change
        self.get_spectrum_bars = get_spectrum_bars

        self.canvas = tk.Canvas(parent, bg="#1B1320", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.lcd_renderer = Y2KLcdRenderer()
        self.os_state: Optional[dict[str, Any]] = None
        self.tracks: list[dict[str, Any]] = []

        # Camera / 3D pose state
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.current_yaw = math.pi * 1.15  # Entrance spin from Chrome Backplate
        self.current_pitch = -0.14
        self.hover_tilt_x = 0.0
        self.hover_tilt_y = 0.0
        self.auto_return = True

        self.target_zoom_z = DEFAULT_ZOOM_Z
        self.current_zoom_z = DEFAULT_ZOOM_Z

        # Click wheel tactile state
        self.wheel_tilt_x = 0.0
        self.wheel_tilt_y = 0.0
        self.wheel_glow_strength = 0.0
        self.center_hover_glow = 0.0
        self.is_hovering_center = False
        self.press_hold_until = 0.0
        self.touchpad_scroll_accum = 0.0

        self.drag_mode = "none"  # 'none' | 'wheel' | 'orbit'
        self.last_pointer_x = 0.0
        self.last_pointer_y = 0.0
        self.prev_wheel_angle = 0.0
        self.wheel_accum_angle = 0.0
        self.wheel_moved = False
        self.wheel_down_local_x = 0.0
        self.wheel_down_local_y = 0.0

        self.width = 1200
        self.height = 760
        self.active_backdrop = initial_backdrop
        self._raw_backdrops: dict[str, Image.Image] = {}
        self._scaled_backdrops: dict[tuple[str, int, int], Image.Image] = {}

        self._perimeter = _rounded_rect_perimeter(self.BODY_W * 0.5, self.BODY_H * 0.5, self.CORNER_R, 7)
        self._front_tex = self._build_front_shell_texture()
        self._back_tex = self._build_backplate_texture()
        self._shadow_tex = self._build_shadow_texture()
        self._lcd_sheen = self._build_lcd_sheen_overlay()
        self._photo_ref: Optional[ImageTk.PhotoImage] = None
        self._canvas_img_id: Optional[int] = None

        self._start_time = time.perf_counter()
        self._last_time = self._start_time
        self._running = True
        self._after_id: Optional[str] = None

        self._preload_backdrops()
        self._bind_events()
        self._schedule_next_frame()

    def _preload_backdrops(self) -> None:
        for bid, path in BACKDROP_PATHS.items():
            if path.is_file():
                try:
                    self._raw_backdrops[bid] = Image.open(path).convert("RGB")
                except Exception:
                    pass

    def _get_scaled_backdrop(self, w: int, h: int) -> Optional[Image.Image]:
        raw = self._raw_backdrops.get(self.active_backdrop)
        if raw is None:
            return None
        target_w = max(w + 180, int(w * 1.18))
        target_h = max(h + 120, int(h * 1.18))
        key = (self.active_backdrop, target_w, target_h)
        cached = self._scaled_backdrops.get(key)
        if cached is not None:
            return cached

        rw, rh = raw.size
        scale = max(target_w / rw, target_h / rh)
        nw = int(round(rw * scale))
        nh = int(round(rh * scale))
        resized = raw.resize((nw, nh), Image.Resampling.BILINEAR)
        if len(self._scaled_backdrops) >= 4:
            self._scaled_backdrops.clear()
        self._scaled_backdrops[key] = resized
        return resized

    def _build_shadow_texture(self) -> Image.Image:
        """Pre-render a soft Gaussian rounded drop-shadow sprite with generous blur padding."""
        pad = 44
        w, h = 484 + pad * 2, 812 + pad * 2
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            (pad + 6, pad + 6, w - pad - 7, h - pad - 7),
            radius=58,
            fill=(18, 6, 22, 125),
        )
        return img.filter(ImageFilter.GaussianBlur(radius=22))

    def _build_lcd_sheen_overlay(self) -> Image.Image:
        """Subtle diagonal acrylic glass reflection across the LCD window."""
        sheen = Image.new("RGBA", (392, 294), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sheen)
        sd.polygon([(0, 0), (240, 0), (68, 294), (0, 294)], fill=(255, 255, 255, 22))
        sd.polygon([(0, 0), (145, 0), (0, 195)], fill=(255, 255, 255, 14))
        return sheen

    def _build_front_shell_texture(self) -> Image.Image:
        """Pre-render a 2x supersampled brushed roseberry-pink aluminum shell + satin click wheel."""
        sw, sh = 968, 1624  # 2x supersampled for razor-sharp curves and typography

        # 1. Brushed anodized roseberry-pink body with 3-point diagonal studio lighting
        if np is not None:
            yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
            nx = xx / (sw - 1)
            ny = yy / (sh - 1)

            # Warm top-left key light + smooth berry gradient + subtle rim bounce
            light = 1.10 - 0.24 * (0.55 * nx + 0.65 * ny)
            edge_x = np.abs(nx - 0.5) * 2.0
            edge_y = np.abs(ny - 0.5) * 2.0
            chamfer = np.clip((np.maximum(edge_x, edge_y) - 0.86) / 0.14, 0.0, 1.0)
            light = light - chamfer * 0.16

            # Fine brushed vertical aluminum micro-grain (subtle ±3 RGB levels)
            rng = np.random.default_rng(42)
            col_grain = rng.normal(0.0, 2.2, size=(1, sw)).astype(np.float32)
            micro_grain = rng.normal(0.0, 0.9, size=(sh, sw)).astype(np.float32)
            grain = col_grain + micro_grain

            # Roseberry aluminum base RGB (#C44A7E -> #9D2D5E)
            r = np.clip(208.0 * light + grain, 0, 255)
            g = np.clip(84.0 * (light * 0.96) + grain * 0.6, 0, 255)
            b = np.clip(140.0 * (light * 0.98) + grain * 0.8, 0, 255)
            rgba = np.stack([r, g, b, np.full_like(r, 255.0)], axis=-1).astype(np.uint8)
            body_tex = Image.fromarray(rgba, mode="RGBA")
        else:
            body_tex = Image.new("RGBA", (sw, sh), (196, 77, 128, 255))

        # Apply crisp rounded body alpha mask
        body_mask = Image.new("L", (sw, sh), 0)
        ImageDraw.Draw(body_mask).rounded_rectangle((6, 6, sw - 7, sh - 7), radius=108, fill=255)
        img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        img.paste(body_tex, (0, 0), body_mask)

        draw = ImageDraw.Draw(img)
        # Outer dark berry chamfer + inner top-left specular rim highlight
        draw.rounded_rectangle((6, 6, sw - 7, sh - 7), radius=108, outline=(120, 30, 72, 255), width=5)
        draw.rounded_rectangle((12, 12, sw - 13, sh - 13), radius=103, outline=(250, 185, 215, 145), width=3)

        # 2. Chrome outer trim + recessed smoked-plum display bezel
        scx, scy = sw // 2, 420
        trim_w, trim_h = 864, 664
        bez_w, bez_h = 836, 636

        # Chrome outer rim with subtle top sheen
        draw.rounded_rectangle(
            (scx - trim_w // 2, scy - trim_h // 2, scx + trim_w // 2, scy + trim_h // 2),
            radius=52,
            fill=(226, 232, 240, 255),
            outline=(255, 255, 255, 235),
            width=4,
        )
        draw.rounded_rectangle(
            (scx - trim_w // 2 + 4, scy - trim_h // 2 + 4, scx + trim_w // 2 - 4, scy + trim_h // 2 - 4),
            radius=48,
            outline=(148, 163, 184, 175),
            width=3,
        )
        # Dark-plum recessed screen pocket
        draw.rounded_rectangle(
            (scx - bez_w // 2, scy - bez_h // 2, scx + bez_w // 2, scy + bez_h // 2),
            radius=42,
            fill=(38, 13, 30, 255),
            outline=(22, 6, 18, 255),
            width=4,
        )

        # 3. Smooth satin dusty-rose click wheel (NumPy radial + directional lighting)
        wcx, wcy = sw // 2, 1148
        outer_r = 336
        inner_r = 120

        # Subtle recessed pocket shadow around wheel
        draw.ellipse(
            (wcx - outer_r - 6, wcy - outer_r - 6, wcx + outer_r + 6, wcy + outer_r + 6),
            fill=(110, 28, 66, 175),
        )

        if np is not None:
            wy, wx = np.mgrid[0 : outer_r * 2 + 2, 0 : outer_r * 2 + 2].astype(np.float32)
            dx = wx - outer_r
            dy = wy - outer_r
            dist = np.sqrt(dx * dx + dy * dy)
            t = np.clip((dist - inner_r) / max(1.0, outer_r - inner_r), 0.0, 1.0)

            # Smooth satin directional shade (lit top-left, shaded bottom-right)
            dir_shade = 1.0 + (-0.06 * (dx / outer_r) - 0.08 * (dy / outer_r))
            # Gentle crown profile across wheel surface (no striped rings!)
            crown = np.sin(t * math.pi) * 10.0

            wr = np.clip((246.0 - 34.0 * (t ** 1.15) + crown) * dir_shade, 0, 255)
            wg = np.clip((210.0 - 76.0 * (t ** 1.10) + crown * 0.8) * dir_shade, 0, 255)
            wb = np.clip((226.0 - 54.0 * (t ** 1.12) + crown * 0.9) * dir_shade, 0, 255)
            alpha = np.where((dist <= outer_r) & (dist >= inner_r - 4), 255, 0).astype(np.uint8)
            wheel_arr = np.stack([wr, wg, wb, alpha], axis=-1).astype(np.uint8)
            wheel_img = Image.fromarray(wheel_arr, mode="RGBA")
            img.alpha_composite(wheel_img, (wcx - outer_r, wcy - outer_r))
        else:
            draw.ellipse((wcx - outer_r, wcy - outer_r, wcx + outer_r, wcy + outer_r), fill=(230, 170, 197, 255))

        # Crisp wheel outer bevel & highlight ring
        draw.ellipse(
            (wcx - outer_r, wcy - outer_r, wcx + outer_r, wcy + outer_r),
            outline=(152, 46, 94, 220),
            width=4,
        )
        draw.ellipse(
            (wcx - outer_r + 4, wcy - outer_r + 4, wcx + outer_r - 4, wcy + outer_r - 4),
            outline=(255, 234, 244, 110),
            width=2,
        )

        # Click wheel labels (#580B2C) at 2x crispness
        label_col = (88, 11, 44, 240)
        menu_font = _load_ttf("Silkscreen-Bold.ttf", 38)
        draw.text((wcx, wcy - 248), "MENU", font=menu_font, fill=label_col, anchor="mm")

        # Bottom Play/Pause glyph
        py = wcy + 248
        draw.polygon([(wcx - 28, py - 16), (wcx - 4, py), (wcx - 28, py + 16)], fill=label_col)
        draw.rectangle((wcx + 6, py - 14, wcx + 14, py + 14), fill=label_col)
        draw.rectangle((wcx + 22, py - 14, wcx + 30, py + 14), fill=label_col)

        # Right Next glyph
        rx = wcx + 248
        draw.polygon([(rx - 28, wcy - 14), (rx - 8, wcy), (rx - 28, wcy + 14)], fill=label_col)
        draw.polygon([(rx - 6, wcy - 14), (rx + 14, wcy), (rx - 6, wcy + 14)], fill=label_col)
        draw.rectangle((rx + 18, wcy - 14, rx + 26, wcy + 14), fill=label_col)

        # Left Prev glyph
        lx = wcx - 248
        draw.rectangle((lx - 26, wcy - 14, lx - 18, wcy + 14), fill=label_col)
        draw.polygon([(lx - 14, wcy), (lx + 6, wcy - 14), (lx + 6, wcy + 14)], fill=label_col)
        draw.polygon([(lx + 8, wcy), (lx + 28, wcy - 14), (lx + 28, wcy + 14)], fill=label_col)

        # 4. Domed 3D Center Select button + chrome collar
        draw.ellipse(
            (wcx - inner_r - 5, wcy - inner_r - 5, wcx + inner_r + 5, wcy + inner_r + 5),
            fill=(241, 245, 249, 255),
            outline=(148, 163, 184, 220),
            width=3,
        )
        if np is not None:
            cy_g, cx_g = np.mgrid[0 : inner_r * 2 + 2, 0 : inner_r * 2 + 2].astype(np.float32)
            cdx = (cx_g - inner_r) / inner_r
            cdy = (cy_g - inner_r) / inner_r
            cd = np.sqrt(cdx * cdx + cdy * cdy)
            # Soft concave/domed metallic berry shading
            dome = 1.0 - 0.20 * (cdx * 0.55 + cdy * 0.70) - 0.12 * (cd ** 2)
            br = np.clip(182.0 * dome, 0, 255)
            bg = np.clip(42.0 * dome, 0, 255)
            bb = np.clip(104.0 * dome, 0, 255)
            b_alpha = np.where(cd <= 0.97, 255, 0).astype(np.uint8)
            btn_arr = np.stack([br, bg, bb, b_alpha], axis=-1).astype(np.uint8)
            img.alpha_composite(Image.fromarray(btn_arr, mode="RGBA"), (wcx - inner_r, wcy - inner_r))
        else:
            draw.ellipse(
                (wcx - inner_r + 4, wcy - inner_r + 4, wcx + inner_r - 4, wcy + inner_r - 4),
                fill=(163, 38, 91, 255),
            )

        draw.arc(
            (wcx - inner_r + 12, wcy - inner_r + 12, wcx + inner_r - 12, wcy + inner_r - 12),
            205,
            335,
            fill=(255, 214, 236, 125),
            width=5,
        )

        # Downsample 2x -> 1x with Lanczos for silky anti-aliasing
        return img.resize((484, 812), Image.Resampling.LANCZOS)

    def _build_backplate_texture(self) -> Image.Image:
        """Pre-render a 2x supersampled Mirror Chrome Backplate with engraved addrianpod details."""
        sw, sh = 968, 1624
        if np is not None:
            yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
            nx = xx / (sw - 1)
            ny = yy / (sh - 1)
            # Diagonal metallic chrome studio reflection bands
            diag = nx * 0.65 + ny * 0.45
            tone = 216.0 + 30.0 * np.sin(diag * math.pi * 2.1) - 18.0 * np.abs(nx - 0.5)
            r = np.clip(tone, 0, 255)
            g = np.clip(tone + 3.0, 0, 255)
            b = np.clip(tone + 10.0, 0, 255)
            chrome_arr = np.stack([r, g, b, np.full_like(r, 255.0)], axis=-1).astype(np.uint8)
            chrome_tex = Image.fromarray(chrome_arr, mode="RGBA")
        else:
            chrome_tex = Image.new("RGBA", (sw, sh), (226, 232, 240, 255))

        mask = Image.new("L", (sw, sh), 0)
        ImageDraw.Draw(mask).rounded_rectangle((6, 6, sw - 7, sh - 7), radius=108, fill=255)
        img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        img.paste(chrome_tex, (0, 0), mask)

        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((6, 6, sw - 7, sh - 7), radius=108, outline=(248, 250, 252, 255), width=6)
        draw.rounded_rectangle((14, 14, sw - 15, sh - 15), radius=101, outline=(148, 163, 184, 150), width=3)

        # Diagonal specular chrome gleam
        sheen = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        ImageDraw.Draw(sheen).polygon([(40, 250), (390, 20), (690, 20), (40, 520)], fill=(255, 255, 255, 92))
        sheen_clipped = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        sheen_clipped.paste(sheen, (0, 0), mask)
        img = Image.alpha_composite(img, sheen_clipped)
        draw = ImageDraw.Draw(img)

        engrave = (71, 85, 105, 175)
        draw.ellipse((sw // 2 - 68, 400, sw // 2 + 68, 536), outline=engrave, width=7)
        draw.ellipse((sw // 2 - 22, 446, sw // 2 + 22, 490), fill=engrave)

        f_title = _load_ttf("Silkscreen-Bold.ttf", 60)
        f_sub = _load_ttf("JetBrainsMono-Regular.ttf", 34)
        f_spec = _load_ttf("JetBrainsMono-Bold.ttf", 40)
        f_foot = _load_ttf("JetBrainsMono-Regular.ttf", 26)

        draw.text((sw // 2, 630), "addrianpod", font=f_title, fill=engrave, anchor="mm")
        draw.text((sw // 2, 710), "HI-RES LOSSLESS AUDIO", font=f_sub, fill=(71, 85, 105, 138), anchor="mm")
        draw.text((sw // 2, 1250), "128GB · 24-BIT / 96KHZ", font=f_spec, fill=(71, 85, 105, 155), anchor="mm")
        draw.text((sw // 2, 1344), "DESIGNED IN Y2K SPIRIT · SAKURA EDITION", font=f_foot, fill=(71, 85, 105, 138), anchor="mm")

        return img.resize((484, 812), Image.Resampling.LANCZOS)

    def sync_state(self, os_state: dict[str, Any], tracks: list[dict[str, Any]]) -> None:
        self.os_state = os_state
        self.tracks = tracks

    def set_backdrop(self, backdrop_id: str) -> None:
        self.active_backdrop = backdrop_id

    def zoom_in(self) -> int:
        self.target_zoom_z = max(MIN_ZOOM_Z, self.target_zoom_z - 0.75)
        pct = self.get_zoom_percent()
        if self.on_zoom_change:
            self.on_zoom_change(pct)
        return pct

    def zoom_out(self) -> int:
        self.target_zoom_z = min(MAX_ZOOM_Z, self.target_zoom_z + 0.75)
        pct = self.get_zoom_percent()
        if self.on_zoom_change:
            self.on_zoom_change(pct)
        return pct

    def get_zoom_percent(self) -> int:
        return round((DEFAULT_ZOOM_Z / self.target_zoom_z) * 100)

    def set_auto_return(self, enabled: bool) -> None:
        self.auto_return = enabled
        if enabled and self.drag_mode != "orbit":
            self.target_yaw = 0.0
            self.target_pitch = 0.0

    def recenter(self) -> None:
        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.target_zoom_z = DEFAULT_ZOOM_Z
        if self.on_zoom_change:
            self.on_zoom_change(self.get_zoom_percent())

    def _project_point(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """Project 3D iPod coordinates onto 2D Tkinter Canvas pixels."""
        cy = math.cos(self.current_yaw)
        sy = math.sin(self.current_yaw)
        cp = math.cos(self.current_pitch)
        sp = math.sin(self.current_pitch)

        x1 = x * cy + z * sy
        z1 = -x * sy + z * cy
        y2 = y * cp - z1 * sp
        z2 = y * sp + z1 * cp

        fov_scale = (self.height * 0.92) / max(1.0, (self.current_zoom_z / DEFAULT_ZOOM_Z) * 4.95)
        persp = 9.0 / max(2.5, 9.0 - z2)
        px = self.width * 0.5 + x1 * fov_scale * persp
        py = self.height * 0.5 - y2 * fov_scale * persp
        return px, py, z2

    def _screen_to_ipod_local(self, cx: float, cy: float) -> Optional[tuple[float, float]]:
        """Approximate inverse projection onto the front face (z = 0.23) when front-facing."""
        if math.cos(self.current_yaw) <= 0.12:
            return None
        p_center = self._project_point(0.0, 0.0, 0.23)
        p_right = self._project_point(1.0, 0.0, 0.23)
        p_top = self._project_point(0.0, 1.0, 0.23)
        ux = p_right[0] - p_center[0]
        uy = p_right[1] - p_center[1]
        vx = p_top[0] - p_center[0]
        vy = p_top[1] - p_center[1]
        det = ux * vy - uy * vx
        if abs(det) < 1e-4:
            return None
        dx = cx - p_center[0]
        dy = cy - p_center[1]
        lx = (dx * vy - dy * vx) / det
        ly = (ux * dy - uy * dx) / det
        return lx, ly

    def _get_wheel_hit_local(self, cx: float, cy: float) -> Optional[tuple[float, float]]:
        pt = self._screen_to_ipod_local(cx, cy)
        if pt is None:
            return None
        lx, ly = pt
        wy = ly - self.WHEEL_CENTER_Y
        if math.hypot(lx, wy) <= self.WHEEL_OUTER_R + 0.05:
            return lx, wy
        return None

    def _is_screen_hit(self, cx: float, cy: float) -> bool:
        pt = self._screen_to_ipod_local(cx, cy)
        if pt is None:
            return False
        lx, ly = pt
        return (
            abs(lx) <= self.SCREEN_W * 0.5
            and abs(ly - self.SCREEN_CENTER_Y) <= self.SCREEN_H * 0.5
        )

    def _bind_events(self) -> None:
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<ButtonPress-1>", self._on_pointer_down)
        self.canvas.bind("<B1-Motion>", self._on_pointer_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_pointer_up)
        self.canvas.bind("<Motion>", self._on_pointer_hover)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Button-4>", self._on_mouse_wheel_linux)
        self.canvas.bind("<Button-5>", self._on_mouse_wheel_linux)

    def _on_configure(self, event: tk.Event) -> None:
        self.width = max(320, int(event.width))
        self.height = max(240, int(event.height))

    def _on_pointer_hover(self, event: tk.Event) -> None:
        if self.drag_mode != "none":
            return
        cx, cy = float(event.x), float(event.y)
        ndc_x = (cx / max(1, self.width)) * 2.0 - 1.0
        ndc_y = -((cy / max(1, self.height)) * 2.0 - 1.0)
        self.hover_tilt_y = ndc_x * 0.10
        self.hover_tilt_x = -ndc_y * 0.08
        wpt = self._get_wheel_hit_local(cx, cy)
        self.is_hovering_center = wpt is not None and math.hypot(wpt[0], wpt[1]) <= 0.32
        self.canvas.config(cursor="hand2" if wpt is not None else "fleur")

    def _on_pointer_down(self, event: tk.Event) -> None:
        cx, cy = float(event.x), float(event.y)
        self.last_pointer_x = cx
        self.last_pointer_y = cy
        wpt = self._get_wheel_hit_local(cx, cy)
        if wpt is not None:
            wx, wy = wpt
            self.drag_mode = "wheel"
            self.wheel_down_local_x = wx
            self.wheel_down_local_y = wy
            self.prev_wheel_angle = math.atan2(wy, wx)
            self.wheel_accum_angle = 0.0
            self.wheel_moved = False
            self.press_hold_until = time.perf_counter() + 0.12
            self.wheel_glow_strength = 0.85
            if math.hypot(wx, wy) > self.WHEEL_INNER_R:
                self._apply_quadrant_tilt(wx, wy)
            return

        self.drag_mode = "orbit"
        self.wheel_moved = False

    def _on_pointer_drag(self, event: tk.Event) -> None:
        cx, cy = float(event.x), float(event.y)
        dx = cx - self.last_pointer_x
        dy = cy - self.last_pointer_y
        self.last_pointer_x = cx
        self.last_pointer_y = cy

        if math.hypot(dx, dy) > 3.0:
            self.wheel_moved = True

        if self.drag_mode == "wheel":
            wpt = self._get_wheel_hit_local(cx, cy)
            if wpt is None:
                return
            wx, wy = wpt
            if math.hypot(wx, wy) > 0.25:
                angle = math.atan2(wy, wx)
                d_angle = angle - self.prev_wheel_angle
                if d_angle > math.pi:
                    d_angle -= math.pi * 2
                if d_angle < -math.pi:
                    d_angle += math.pi * 2
                self.prev_wheel_angle = angle

                self.wheel_accum_angle += -d_angle
                step_rad = 0.22
                while abs(self.wheel_accum_angle) >= step_rad:
                    direction = 1 if self.wheel_accum_angle > 0 else -1
                    self.wheel_accum_angle -= direction * step_rad
                    self.wheel_glow_strength = 1.0
                    self.on_wheel_action("WHEEL_SCROLL", direction)
        elif self.drag_mode == "orbit":
            self.target_yaw += dx * 0.011
            self.target_pitch = max(-1.05, min(1.05, self.target_pitch + dy * 0.009))

    def _on_pointer_up(self, event: tk.Event) -> None:
        cx, cy = float(event.x), float(event.y)
        if self.drag_mode == "wheel":
            if not self.wheel_moved:
                self.press_hold_until = time.perf_counter() + 0.12
                self.wheel_glow_strength = 1.0
                r = math.hypot(self.wheel_down_local_x, self.wheel_down_local_y)
                if r <= self.WHEEL_INNER_R:
                    self.on_wheel_action("SELECT", 0)
                else:
                    self._apply_quadrant_tilt(self.wheel_down_local_x, self.wheel_down_local_y)
                    angle = math.atan2(self.wheel_down_local_y, self.wheel_down_local_x)
                    if math.pi * 0.25 <= angle < math.pi * 0.75:
                        self.on_wheel_action("MENU", 0)
                    elif -math.pi * 0.25 <= angle < math.pi * 0.25:
                        self.on_wheel_action("NEXT", 0)
                    elif -math.pi * 0.75 <= angle < -math.pi * 0.25:
                        self.on_wheel_action("PLAY_PAUSE", 0)
                    else:
                        self.on_wheel_action("PREV", 0)
        elif self.drag_mode == "orbit":
            if not self.wheel_moved and self._is_screen_hit(cx, cy):
                self.on_screen_tap_hint()
            if self.auto_return:
                self.target_yaw = 0.0
                self.target_pitch = 0.0

        self.drag_mode = "none"

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        wpt = self._get_wheel_hit_local(float(event.x), float(event.y))
        if wpt is None:
            return
        delta = -float(event.delta)
        self._process_wheel_scroll_delta(delta * 0.35)

    def _on_mouse_wheel_linux(self, event: tk.Event) -> None:
        wpt = self._get_wheel_hit_local(float(event.x), float(event.y))
        if wpt is None:
            return
        delta = -28.0 if event.num == 4 else 28.0
        self._process_wheel_scroll_delta(delta)

    def _process_wheel_scroll_delta(self, delta_px: float) -> None:
        self.touchpad_scroll_accum += delta_px
        step_px = 28.0
        while abs(self.touchpad_scroll_accum) >= step_px:
            direction = 1 if self.touchpad_scroll_accum > 0 else -1
            self.touchpad_scroll_accum -= direction * step_px
            self.wheel_glow_strength = 1.0
            self.press_hold_until = time.perf_counter() + 0.09
            self.on_wheel_action("WHEEL_SCROLL", direction)

    def _apply_quadrant_tilt(self, x: float, y: float) -> None:
        angle = math.atan2(y, x)
        if math.pi * 0.25 <= angle < math.pi * 0.75:
            self.wheel_tilt_x = -0.072
        elif -math.pi * 0.25 <= angle < math.pi * 0.25:
            self.wheel_tilt_y = 0.072
        elif -math.pi * 0.75 <= angle < -math.pi * 0.25:
            self.wheel_tilt_x = 0.072
        else:
            self.wheel_tilt_y = -0.072

    def _compose_frame(self, elapsed_sec: float) -> Image.Image:
        w, h = self.width, self.height
        bg = self._get_scaled_backdrop(w, h)
        if bg is not None:
            bw, bh = bg.size
            max_pan_x = max(0, bw - w)
            max_pan_y = max(0, bh - h)
            pan_x = int((0.5 + 0.48 * math.sin(elapsed_sec * 0.16)) * max_pan_x)
            pan_y = int((0.5 + 0.48 * math.sin(elapsed_sec * 0.11)) * max_pan_y)
            frame = bg.crop((pan_x, pan_y, pan_x + w, pan_y + h)).copy()
        else:
            frame = Image.new("RGB", (w, h), (27, 19, 32))

        hw = self.BODY_W * 0.5
        hh = self.BODY_H * 0.5
        z_front = 0.23
        z_back = -0.23

        # 1. Soft Gaussian-blurred rounded drop shadow behind the iPod
        sh_pad_u = (44 / 484) * self.BODY_W
        sh_pad_v = (44 / 812) * self.BODY_H
        sh_quad_3d = [
            (-hw - sh_pad_u, hh + sh_pad_v, z_back - 0.16),
            (hw + sh_pad_u, hh + sh_pad_v, z_back - 0.16),
            (hw + sh_pad_u, -hh - sh_pad_v, z_back - 0.16),
            (-hw - sh_pad_u, -hh - sh_pad_v, z_back - 0.16),
        ]
        sh_pts = [self._project_point(x + 0.10, y - 0.12, z) for (x, y, z) in sh_quad_3d]
        self._paste_perspective_face(frame, self._shadow_tex, [(p[0], p[1]) for p in sh_pts])

        front_corners = [
            self._project_point(-hw, hh, z_front),
            self._project_point(hw, hh, z_front),
            self._project_point(hw, -hh, z_front),
            self._project_point(-hw, -hh, z_front),
        ]
        back_corners = [
            self._project_point(-hw, hh, z_back),
            self._project_point(hw, hh, z_back),
            self._project_point(hw, -hh, z_back),
            self._project_point(-hw, -hh, z_back),
        ]

        facing_front = math.cos(self.current_yaw) >= 0.0

        # 2. True rounded-perimeter 3D side extrusion (zero rectangular corner spikes)
        if abs(math.sin(self.current_yaw)) > 0.015 or abs(math.sin(self.current_pitch)) > 0.015:
            draw = ImageDraw.Draw(frame, "RGBA")
            f_ring = [self._project_point(px, py, z_front) for (px, py) in self._perimeter]
            m_ring = [self._project_point(px, py, 0.0) for (px, py) in self._perimeter]
            b_ring = [self._project_point(px, py, z_back) for (px, py) in self._perimeter]

            segs: list[tuple[float, int, int]] = []
            n_pts = len(self._perimeter)
            for i in range(n_pts):
                j = (i + 1) % n_pts
                z_avg = (f_ring[i][2] + f_ring[j][2] + b_ring[i][2] + b_ring[j][2]) * 0.25
                segs.append((z_avg, i, j))
            segs.sort(key=lambda item: item[0])

            for _z, i, j in segs:
                nx = self._perimeter[i][0] + self._perimeter[j][0]
                ny = self._perimeter[i][1] + self._perimeter[j][1]
                light = max(0.68, min(1.18, 0.94 - 0.14 * (nx / hw) + 0.14 * (ny / hh)))
                pink_col = (
                    min(255, int(172 * light)),
                    min(255, int(58 * light)),
                    min(255, int(108 * light)),
                    255,
                )
                chrome_v = max(175, min(248, int(218 * light)))
                chrome_col = (chrome_v, min(255, chrome_v + 4), min(255, chrome_v + 12), 255)
                draw.polygon(
                    [
                        (b_ring[i][0], b_ring[i][1]),
                        (b_ring[j][0], b_ring[j][1]),
                        (m_ring[j][0], m_ring[j][1]),
                        (m_ring[i][0], m_ring[i][1]),
                    ],
                    fill=chrome_col,
                )
                draw.polygon(
                    [
                        (m_ring[i][0], m_ring[i][1]),
                        (m_ring[j][0], m_ring[j][1]),
                        (f_ring[j][0], f_ring[j][1]),
                        (f_ring[i][0], f_ring[i][1]),
                    ],
                    fill=pink_col,
                )

            # Top Hold switch & headphone jack when tilted forward
            if math.sin(self.current_pitch) > 0.06:
                hs1 = self._project_point(-0.72, hh + 0.02, 0.02)
                hs2 = self._project_point(-0.40, hh + 0.02, 0.02)
                draw.line((hs1[0], hs1[1], hs2[0], hs2[1]), fill=(91, 12, 46, 255), width=6)
                jk = self._project_point(0.54, hh + 0.02, -0.02)
                draw.ellipse(
                    (jk[0] - 8, jk[1] - 5, jk[0] + 8, jk[1] + 5),
                    fill=(31, 18, 27, 255),
                    outline=(226, 232, 240, 255),
                    width=2,
                )

            # Bottom 30-pin dock port with gold contacts when tilted upward
            if math.sin(self.current_pitch) < -0.06:
                d1 = self._project_point(-0.42, -hh - 0.02, -0.02)
                d2 = self._project_point(0.42, -hh - 0.02, -0.02)
                draw.line((d1[0], d1[1], d2[0], d2[1]), fill=(226, 232, 240, 255), width=9)
                draw.line((d1[0] + 4, d1[1], d2[0] - 4, d2[1]), fill=(31, 18, 27, 255), width=5)
                draw.line((d1[0] + 10, d1[1], d2[0] - 10, d2[1]), fill=(253, 230, 138, 255), width=2)

        # 3. Composite front or backplate face using perspective transform
        if facing_front:
            body_tex = self._front_tex.copy()
            if self.os_state is not None:
                bars = self.get_spectrum_bars()
                lcd_img = self.lcd_renderer.render(self.os_state, self.tracks, bars, elapsed_sec)
                lcd_scaled = lcd_img.resize((392, 294), Image.Resampling.BILINEAR)
                body_tex.paste(lcd_scaled, (46, 63))
                body_tex.alpha_composite(self._lcd_sheen, (46, 63))

            if self.wheel_glow_strength > 0.03 or self.center_hover_glow > 0.03:
                glow = Image.new("RGBA", body_tex.size, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                if self.wheel_glow_strength > 0.03:
                    a = int(125 * min(1.0, self.wheel_glow_strength))
                    gd.ellipse((242 - 169, 574 - 169, 242 + 169, 574 + 169), outline=(236, 72, 153, a), width=6)
                c_alpha = int(115 * min(1.0, self.center_hover_glow + self.wheel_glow_strength * 0.40))
                if c_alpha > 4:
                    gd.ellipse((242 - 58, 574 - 58, 242 + 58, 574 + 58), fill=(244, 114, 182, c_alpha))
                body_tex = Image.alpha_composite(body_tex, glow)

            lit = 0.96 + 0.07 * math.cos(self.current_yaw) - 0.05 * math.sin(self.current_pitch)
            if abs(lit - 1.0) > 0.025:
                body_tex = ImageEnhance.Brightness(body_tex).enhance(max(0.75, min(1.12, lit)))

            quad = [(p[0], p[1]) for p in front_corners]
        else:
            body_tex = self._back_tex
            quad = [
                (back_corners[1][0], back_corners[1][1]),
                (back_corners[0][0], back_corners[0][1]),
                (back_corners[3][0], back_corners[3][1]),
                (back_corners[2][0], back_corners[2][1]),
            ]

        self._paste_perspective_face(frame, body_tex, quad)
        return frame

    def _paste_perspective_face(
        self,
        target: Image.Image,
        face: Image.Image,
        quad: list[tuple[float, float]],
    ) -> None:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        min_x = max(0, int(math.floor(min(xs))) - 1)
        min_y = max(0, int(math.floor(min(ys))) - 1)
        max_x = min(target.width, int(math.ceil(max(xs))) + 1)
        max_y = min(target.height, int(math.ceil(max(ys))) + 1)
        bw = max_x - min_x
        bh = max_y - min_y
        if bw <= 4 or bh <= 4:
            return

        fw, fh = face.size
        src_pts = [(0.0, 0.0), (float(fw), 0.0), (float(fw), float(fh)), (0.0, float(fh))]
        dst_pts = [(x - min_x, y - min_y) for (x, y) in quad]
        coeffs = _solve_perspective_coeffs(src_pts, dst_pts)
        warped = face.transform((bw, bh), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BILINEAR)
        target.paste(warped, (min_x, min_y), warped)

    def _tick(self) -> None:
        if not self._running:
            return
        now = time.perf_counter()
        dt = min(0.06, now - self._last_time)
        self._last_time = now
        elapsed_sec = now - self._start_time

        self.current_zoom_z = _damp(self.current_zoom_z, self.target_zoom_z, 10.0, dt)

        if self.drag_mode != "wheel" and now >= self.press_hold_until:
            self.wheel_tilt_x = 0.0
            self.wheel_tilt_y = 0.0

        self.wheel_glow_strength = _damp(self.wheel_glow_strength, 0.0, 10.0, dt)
        self.center_hover_glow = _damp(
            self.center_hover_glow,
            0.35 if self.is_hovering_center else 0.0,
            12.0,
            dt,
        )

        rot_lambda = 18.0 if self.drag_mode == "orbit" else 5.2
        desired_yaw = self.target_yaw + (self.hover_tilt_y if self.drag_mode == "none" else 0.0)
        desired_pitch = self.target_pitch + (self.hover_tilt_x if self.drag_mode == "none" else 0.0)
        self.current_yaw = _damp(self.current_yaw, desired_yaw, rot_lambda, dt)
        self.current_pitch = _damp(self.current_pitch, desired_pitch, rot_lambda, dt)

        try:
            frame = self._compose_frame(elapsed_sec)
            photo = ImageTk.PhotoImage(frame)
            self._photo_ref = photo
            if self._canvas_img_id is None:
                self._canvas_img_id = self.canvas.create_image(0, 0, anchor="nw", image=photo)
            else:
                self.canvas.itemconfig(self._canvas_img_id, image=photo)
        except Exception:
            pass

        self._schedule_next_frame()

    def _schedule_next_frame(self) -> None:
        if self._running:
            self._after_id = self.canvas.after(33, self._tick)

    def dispose(self) -> None:
        self._running = False
        if self._after_id is not None:
            try:
                self.canvas.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
