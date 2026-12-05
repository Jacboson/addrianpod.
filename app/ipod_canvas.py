"""3D-projected Roseberry-Pink addrianpod Canvas renderer and interactive click-wheel controller."""

from __future__ import annotations

import math
import time
import tkinter as tk
from typing import Any, Callable, Optional
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageTk

from app.lcd_renderer import Y2KLcdRenderer
from app.settings import BACKDROP_PATHS, font_path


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


class IPodCanvasView:
    """Renders the panning backdrop + 3D-projected addrianpod with real interactive click wheel."""

    # Normalized body dimensions matching the Three.js model proportions
    BODY_W = 2.42
    BODY_H = 4.06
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

        self._front_tex = self._build_front_shell_texture()
        self._back_tex = self._build_backplate_texture()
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
        # Render slightly larger than viewport so smooth panning stays inside the image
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
        # Keep only the most recent 4 cached sizes
        if len(self._scaled_backdrops) >= 4:
            self._scaled_backdrops.clear()
        self._scaled_backdrops[key] = resized
        return resized

    def _build_front_shell_texture(self) -> Image.Image:
        """Pre-render the darker roseberry-pink shell, chrome bezel, and dusty-rose click wheel."""
        w, h = 484, 812
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Roseberry-pink brushed aluminum body (#C44D80)
        draw.rounded_rectangle((4, 4, w - 5, h - 5), radius=54, fill=(196, 77, 128, 255), outline=(146, 44, 91, 255), width=3)
        # Subtle vertical metallic sheen bands
        for x in range(18, w - 18, 4):
            alpha = 12 if (x // 4) % 2 == 0 else 4
            draw.line((x, 22, x, h - 22), fill=(255, 224, 240, alpha), width=2)
        draw.rounded_rectangle((8, 8, w - 9, h - 9), radius=50, outline=(244, 158, 198, 130), width=2)

        # Chrome outer trim around screen + dark-berry display bezel
        # Screen center Y = 0.98 in world -> in 812px height (4.06 units => 200 px/unit):
        # center_y_px = 406 - 0.98 * 200 = 210
        scx, scy = w // 2, 210
        trim_w, trim_h = 432, 332
        bez_w, bez_h = 420, 320
        draw.rounded_rectangle(
            (scx - trim_w // 2, scy - trim_h // 2, scx + trim_w // 2, scy + trim_h // 2),
            radius=26,
            fill=(226, 232, 240, 255),
            outline=(248, 250, 252, 255),
            width=3,
        )
        draw.rounded_rectangle(
            (scx - bez_w // 2, scy - bez_h // 2, scx + bez_w // 2, scy + bez_h // 2),
            radius=22,
            fill=(46, 15, 36, 255),
        )

        # Click wheel assembly: center Y = -0.84 * 200 below middle => 406 + 168 = 574
        wcx, wcy = w // 2, 574
        outer_r = 168
        inner_r = 60

        # Radial dusty-rose wheel gradient rings
        for r in range(outer_r, inner_r - 1, -2):
            t = (r - inner_r) / max(1, outer_r - inner_r)
            if t < 0.62:
                u = t / 0.62
                c = (
                    int(245 + (230 - 245) * u),
                    int(208 + (170 - 208) * u),
                    int(224 + (197 - 224) * u),
                )
            else:
                u = (t - 0.62) / 0.38
                c = (
                    int(230 + (206 - 230) * u),
                    int(170 + (127 - 170) * u),
                    int(197 + (164 - 197) * u),
                )
            draw.ellipse((wcx - r, wcy - r, wcx + r, wcy + r), fill=c + (255,))

        # Tactile concentric micro-grooves
        for r in range(inner_r + 8, outer_r - 6, 6):
            draw.ellipse((wcx - r, wcy - r, wcx + r, wcy + r), outline=(131, 24, 67, 22), width=1)
        draw.ellipse((wcx - outer_r, wcy - outer_r, wcx + outer_r, wcy + outer_r), outline=(223, 122, 168, 255), width=4)

        # Click wheel labels (#5B0C2E)
        label_col = (91, 12, 46, 255)
        menu_font = _load_ttf("Silkscreen-Bold.ttf", 19)
        draw.text((wcx, wcy - 126), "MENU", font=menu_font, fill=label_col, anchor="mm")

        # Bottom Play/Pause glyph
        py = wcy + 126
        draw.polygon([(wcx - 14, py - 8), (wcx - 2, py), (wcx - 14, py + 8)], fill=label_col)
        draw.rectangle((wcx + 3, py - 7, wcx + 7, py + 7), fill=label_col)
        draw.rectangle((wcx + 11, py - 7, wcx + 15, py + 7), fill=label_col)

        # Right Next glyph
        rx = wcx + 126
        draw.polygon([(rx - 14, wcy - 7), (rx - 4, wcy), (rx - 14, wcy + 7)], fill=label_col)
        draw.polygon([(rx - 3, wcy - 7), (rx + 7, wcy), (rx - 3, wcy + 7)], fill=label_col)
        draw.rectangle((rx + 9, wcy - 7, rx + 13, wcy + 7), fill=label_col)

        # Left Prev glyph
        lx = wcx - 126
        draw.rectangle((lx - 13, wcy - 7, lx - 9, wcy + 7), fill=label_col)
        draw.polygon([(lx - 7, wcy), (lx + 3, wcy - 7), (lx + 3, wcy + 7)], fill=label_col)
        draw.polygon([(lx + 4, wcy), (lx + 14, wcy - 7), (lx + 14, wcy + 7)], fill=label_col)

        # Center Select button (#A3265B) + chrome collar
        draw.ellipse((wcx - inner_r - 2, wcy - inner_r - 2, wcx + inner_r + 2, wcy + inner_r + 2), fill=(241, 245, 249, 255))
        draw.ellipse((wcx - inner_r + 2, wcy - inner_r + 2, wcx + inner_r - 2, wcy + inner_r - 2), fill=(163, 38, 91, 255))
        # Subtle top specular arc on center button
        draw.arc((wcx - inner_r + 6, wcy - inner_r + 6, wcx + inner_r - 6, wcy + inner_r - 6), 205, 335, fill=(255, 210, 232, 110), width=3)

        return img

    def _build_backplate_texture(self) -> Image.Image:
        """Pre-render the Mirror Chrome Backplate with engraved addrianpod Y2K details."""
        w, h = 484, 812
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        draw.rounded_rectangle((4, 4, w - 5, h - 5), radius=54, fill=(226, 232, 240, 255), outline=(248, 250, 252, 255), width=4)
        for y in range(18, h - 18, 3):
            t = y / h
            tone = int(244 - 24 * math.sin(t * math.pi))
            draw.line((16, y, w - 16, y), fill=(tone, tone + 2, min(255, tone + 8), 255), width=1)

        # Chrome shine diagonal stripe
        draw.polygon([(30, 120), (190, 20), (350, 20), (30, 260)], fill=(255, 255, 255, 95))

        engrave = (71, 85, 105, 165)
        draw.ellipse((w // 2 - 34, 200, w // 2 + 34, 268), outline=engrave, width=4)
        draw.ellipse((w // 2 - 11, 223, w // 2 + 11, 245), fill=engrave)

        f_title = _load_ttf("Silkscreen-Bold.ttf", 30)
        f_sub = _load_ttf("JetBrainsMono-Regular.ttf", 17)
        f_spec = _load_ttf("JetBrainsMono-Bold.ttf", 20)
        f_foot = _load_ttf("JetBrainsMono-Regular.ttf", 13)

        draw.text((w // 2, 315), "addrianpod", font=f_title, fill=engrave, anchor="mm")
        draw.text((w // 2, 355), "HI-RES LOSSLESS AUDIO", font=f_sub, fill=(71, 85, 105, 130), anchor="mm")
        draw.text((w // 2, 625), "128GB · 24-BIT / 96KHZ", font=f_spec, fill=(71, 85, 105, 145), anchor="mm")
        draw.text((w // 2, 672), "DESIGNED IN Y2K SPIRIT · SAKURA EDITION", font=f_foot, fill=(71, 85, 105, 130), anchor="mm")
        return img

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

        # Rotate around Y (yaw), then X (pitch)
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
        """Approximate inverse projection onto the front face (z = 0.25) when front-facing."""
        if math.cos(self.current_yaw) <= 0.12:
            return None
        p_center = self._project_point(0.0, 0.0, 0.25)
        p_right = self._project_point(1.0, 0.0, 0.25)
        p_top = self._project_point(0.0, 1.0, 0.25)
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
        # Windows reports delta in multiples of 120; touchpad smooth scroll can be smaller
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

        draw = ImageDraw.Draw(frame, "RGBA")
        hw = self.BODY_W * 0.5
        hh = self.BODY_H * 0.5
        z_front = 0.25
        z_back = -0.25

        # Project front & back corners for 3D box depth and side bevels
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

        # Soft ambient drop shadow beneath the floating iPod
        sh_pts = [(p[0] + 18, p[1] + 24) for p in back_corners]
        draw.polygon([(p[0], p[1]) for p in sh_pts], fill=(16, 6, 20, 95))

        facing_front = math.cos(self.current_yaw) >= 0.0

        # Draw visible 3D side extrusions (back half chrome, front half anodized pink)
        sides = [
            (0, 1, (226, 232, 240, 255), (174, 62, 112, 255)),  # Top
            (2, 3, (203, 213, 225, 255), (146, 44, 91, 255)),   # Bottom
            (1, 2, (241, 245, 249, 255), (166, 56, 106, 255)),  # Right
            (3, 0, (203, 213, 225, 255), (186, 70, 122, 255)),  # Left
        ]
        for i1, i2, chrome_col, pink_col in sides:
            z_avg = (front_corners[i1][2] + front_corners[i2][2] + back_corners[i1][2] + back_corners[i2][2]) * 0.25
            if z_avg >= -0.05 or abs(math.sin(self.current_yaw)) > 0.08 or abs(math.sin(self.current_pitch)) > 0.08:
                m1 = (
                    (front_corners[i1][0] + back_corners[i1][0]) * 0.5,
                    (front_corners[i1][1] + back_corners[i1][1]) * 0.5,
                )
                m2 = (
                    (front_corners[i2][0] + back_corners[i2][0]) * 0.5,
                    (front_corners[i2][1] + back_corners[i2][1]) * 0.5,
                )
                draw.polygon(
                    [
                        (back_corners[i1][0], back_corners[i1][1]),
                        (back_corners[i2][0], back_corners[i2][1]),
                        m2,
                        m1,
                    ],
                    fill=chrome_col,
                )
                draw.polygon(
                    [
                        m1,
                        m2,
                        (front_corners[i2][0], front_corners[i2][1]),
                        (front_corners[i1][0], front_corners[i1][1]),
                    ],
                    fill=pink_col,
                )

        # Top edge hold switch & headphone jack when tilted downward
        if math.sin(self.current_pitch) > 0.06:
            hs1 = self._project_point(-0.72, hh + 0.03, 0.02)
            hs2 = self._project_point(-0.40, hh + 0.03, 0.02)
            draw.line((hs1[0], hs1[1], hs2[0], hs2[1]), fill=(91, 12, 46, 255), width=6)
            jk = self._project_point(0.54, hh + 0.03, -0.02)
            draw.ellipse((jk[0] - 8, jk[1] - 5, jk[0] + 8, jk[1] + 5), fill=(31, 18, 27, 255), outline=(226, 232, 240, 255), width=2)

        # Bottom 30-pin dock port with gold contacts when tilted upward
        if math.sin(self.current_pitch) < -0.06:
            d1 = self._project_point(-0.42, -hh - 0.03, -0.02)
            d2 = self._project_point(0.42, -hh - 0.03, -0.02)
            draw.line((d1[0], d1[1], d2[0], d2[1]), fill=(226, 232, 240, 255), width=9)
            draw.line((d1[0] + 4, d1[1], d2[0] - 4, d2[1]), fill=(31, 18, 27, 255), width=5)
            draw.line((d1[0] + 10, d1[1], d2[0] - 10, d2[1]), fill=(253, 230, 138, 255), width=2)

        # Composite front or backplate face using perspective transform
        if facing_front:
            body_tex = self._front_tex.copy()
            # Composite live 512x384 LCD onto the front bezel before perspective transform
            if self.os_state is not None:
                bars = self.get_spectrum_bars()
                lcd_img = self.lcd_renderer.render(self.os_state, self.tracks, bars, elapsed_sec)
                lcd_scaled = lcd_img.resize((392, 294), Image.Resampling.BILINEAR)
                # Screen center at (242, 210) => top-left (46, 63)
                body_tex.paste(lcd_scaled, (46, 63))
                # Delicate diagonal glass sheen across LCD
                sheen = Image.new("RGBA", (392, 294), (0, 0, 0, 0))
                ImageDraw.Draw(sheen).polygon([(0, 0), (240, 0), (60, 294), (0, 294)], fill=(255, 255, 255, 30))
                body_tex.alpha_composite(sheen, (46, 63))

            # Tactile click-wheel glow & center hover glow
            if self.wheel_glow_strength > 0.03 or self.center_hover_glow > 0.03:
                glow = Image.new("RGBA", body_tex.size, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                if self.wheel_glow_strength > 0.03:
                    a = int(145 * min(1.0, self.wheel_glow_strength))
                    gd.ellipse((242 - 170, 574 - 170, 242 + 170, 574 + 170), outline=(219, 39, 119, a), width=7)
                c_alpha = int(130 * min(1.0, self.center_hover_glow + self.wheel_glow_strength * 0.45))
                if c_alpha > 4:
                    gd.ellipse((242 - 58, 574 - 58, 242 + 58, 574 + 58), fill=(244, 114, 182, c_alpha))
                body_tex = Image.alpha_composite(body_tex, glow)

            # Subtle lighting shading based on tilt
            lit = 0.94 + 0.10 * math.cos(self.current_yaw) - 0.06 * math.sin(self.current_pitch)
            if abs(lit - 1.0) > 0.02:
                body_tex = ImageEnhance.Brightness(body_tex).enhance(max(0.7, min(1.15, lit)))

            quad = [(p[0], p[1]) for p in front_corners]
        else:
            body_tex = self._back_tex
            # Backplate corner order reversed horizontally so engraving reads properly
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
