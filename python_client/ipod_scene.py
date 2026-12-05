"""3D Three.js roseberry-pink addrianpod scene controller written in Python (Pyodide)."""

from __future__ import annotations

import math
import random
import re
from typing import Any, Callable, Optional
import js
from pyodide.ffi import create_proxy

from python_client.interop import js_obj, perf_now, three, three_addons
from python_client.lcd_renderer import Y2KLcdRenderer


BACKDROP_URLS: dict[str, str] = {
    "skate": "/static/images/bg_skate_graffiti_1794974607915.jpg",
    "band": "/static/images/bg_band_stage_1794974609394.jpg",
    "lounge": "/static/images/bg_y2k_lounge_1794974609923.jpg",
}

DEFAULT_ZOOM_Z = 7.1
MIN_ZOOM_Z = 4.4
MAX_ZOOM_Z = 10.8


def detect_software_webgl() -> bool:
    try:
        probe = js.document.createElement("canvas")
        gl = probe.getContext("webgl2") or probe.getContext("webgl")
        if not gl:
            return True
        ext = gl.getExtension("WEBGL_debug_renderer_info")
        param = ext.UNMASKED_RENDERER_WEBGL if ext else gl.RENDERER
        gpu = str(gl.getParameter(param) or "")
        lose_ext = gl.getExtension("WEBGL_lose_context")
        if lose_ext:
            lose_ext.loseContext()
        return bool(re.search(r"SwiftShader|llvmpipe|softpipe|Software|Basic Render", gpu, re.I))
    except Exception:
        return True


def create_rounded_rect_shape(width: float, height: float, radius: float) -> Any:
    THREE = three()
    s = THREE.Shape.new()
    hw = width / 2.0
    hh = height / 2.0
    r = min(radius, hw, hh)
    s.moveTo(-hw + r, -hh)
    s.lineTo(hw - r, -hh)
    s.quadraticCurveTo(hw, -hh, hw, -hh + r)
    s.lineTo(hw, hh - r)
    s.quadraticCurveTo(hw, hh, hw - r, hh)
    s.lineTo(-hw + r, hh)
    s.quadraticCurveTo(-hw, hh, -hw, hh - r)
    s.lineTo(-hw, -hh + r)
    s.quadraticCurveTo(-hw, -hh, -hw + r, -hh)
    return s


def create_brushed_metal_maps() -> tuple[Any, Any]:
    THREE = three()
    size = 512
    r_canvas = js.document.createElement("canvas")
    r_canvas.width = size
    r_canvas.height = size
    r_ctx = r_canvas.getContext("2d")

    r_ctx.fillStyle = "#B8B8B8"
    r_ctx.fillRect(0, 0, size, size)

    for x in range(size):
        v = 165 + int(math.floor((math.sin(x * 0.73) * 0.5 + 0.5) * 30 + (random.random() - 0.5) * 24))
        r_ctx.fillStyle = f"rgb({v},{v},{v})"
        r_ctx.fillRect(x, 0, 1, size)

    roughness_map = THREE.CanvasTexture.new(r_canvas)
    roughness_map.wrapS = THREE.RepeatWrapping
    roughness_map.wrapT = THREE.RepeatWrapping
    roughness_map.repeat.set(2, 2)
    roughness_map.needsUpdate = True

    bump_map = THREE.CanvasTexture.new(r_canvas)
    bump_map.wrapS = THREE.RepeatWrapping
    bump_map.wrapT = THREE.RepeatWrapping
    bump_map.repeat.set(2, 2)
    bump_map.needsUpdate = True
    return roughness_map, bump_map


def create_click_wheel_texture() -> Any:
    THREE = three()
    size = 512
    canvas = js.document.createElement("canvas")
    canvas.width = size
    canvas.height = size
    ctx = canvas.getContext("2d")

    cx = size / 2.0
    cy = size / 2.0

    rad_grad = ctx.createRadialGradient(cx, cy, 74, cx, cy, 256)
    rad_grad.addColorStop(0, "#F5D0E0")
    rad_grad.addColorStop(0.62, "#E6AAC5")
    rad_grad.addColorStop(1, "#CE7FA4")
    ctx.fillStyle = rad_grad
    ctx.fillRect(0, 0, size, size)

    ctx.strokeStyle = "rgba(131, 24, 67, 0.08)"
    ctx.lineWidth = 1
    for r in range(98, 246, 5):
        ctx.beginPath()
        ctx.arc(cx, cy, r, 0, math.pi * 2)
        ctx.stroke()

    ctx.strokeStyle = "rgba(131, 24, 67, 0.34)"
    ctx.lineWidth = 4
    ctx.beginPath()
    ctx.arc(cx, cy, 242, 0, math.pi * 2)
    ctx.stroke()

    ctx.fillStyle = "#5B0C2E"
    ctx.textAlign = "center"
    ctx.textBaseline = "middle"

    ctx.font = '700 28px "Silkscreen", monospace'
    ctx.fillText("MENU", cx, 62)

    ctx.beginPath()
    ctx.moveTo(cx - 22, 434)
    ctx.lineTo(cx - 4, 446)
    ctx.lineTo(cx - 22, 458)
    ctx.closePath()
    ctx.fill()
    ctx.fillRect(cx + 4, 435, 6, 22)
    ctx.fillRect(cx + 15, 435, 6, 22)

    rx = 444.0
    ctx.beginPath()
    ctx.moveTo(rx - 22, cy - 11)
    ctx.lineTo(rx - 6, cy)
    ctx.lineTo(rx - 22, cy + 11)
    ctx.closePath()
    ctx.fill()
    ctx.beginPath()
    ctx.moveTo(rx - 5, cy - 11)
    ctx.lineTo(rx + 11, cy)
    ctx.lineTo(rx - 5, cy + 11)
    ctx.closePath()
    ctx.fill()
    ctx.fillRect(rx + 13, cy - 11, 5, 22)

    lx = 68.0
    ctx.fillRect(lx - 18, cy - 11, 5, 22)
    ctx.beginPath()
    ctx.moveTo(lx - 11, cy)
    ctx.lineTo(lx + 5, cy - 11)
    ctx.lineTo(lx + 5, cy + 11)
    ctx.closePath()
    ctx.fill()
    ctx.beginPath()
    ctx.moveTo(lx + 6, cy)
    ctx.lineTo(lx + 22, cy - 11)
    ctx.lineTo(lx + 22, cy + 11)
    ctx.closePath()
    ctx.fill()

    tex = THREE.CanvasTexture.new(canvas)
    tex.colorSpace = THREE.SRGBColorSpace
    tex.needsUpdate = True
    return tex


def create_backplate_texture() -> Any:
    THREE = three()
    w = 512
    h = 840
    canvas = js.document.createElement("canvas")
    canvas.width = w
    canvas.height = h
    ctx = canvas.getContext("2d")

    grad = ctx.createLinearGradient(0, 0, w, h)
    grad.addColorStop(0, "#F8FAFC")
    grad.addColorStop(0.5, "#E2E8F0")
    grad.addColorStop(1, "#F1F5F9")
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, w, h)

    ctx.strokeStyle = "rgba(255,255,255,0.28)"
    ctx.lineWidth = 1
    for y in range(0, h, 3):
        ctx.beginPath()
        ctx.moveTo(0, y)
        ctx.lineTo(w, y)
        ctx.stroke()

    ctx.fillStyle = "rgba(71, 85, 105, 0.55)"
    ctx.strokeStyle = "rgba(71, 85, 105, 0.55)"
    ctx.lineWidth = 4
    ctx.beginPath()
    ctx.arc(w / 2, 235, 34, 0, math.pi * 2)
    ctx.stroke()
    ctx.beginPath()
    ctx.arc(w / 2, 235, 11, 0, math.pi * 2)
    ctx.fill()

    ctx.textAlign = "center"
    ctx.font = '700 32px "Silkscreen", monospace'
    ctx.fillText("addrianpod", w / 2, 320)

    ctx.font = '400 18px "JetBrains Mono", monospace'
    ctx.fillStyle = "rgba(71, 85, 105, 0.48)"
    ctx.fillText("HI-RES LOSSLESS AUDIO", w / 2, 362)

    ctx.font = '700 22px "JetBrains Mono", monospace'
    ctx.fillText("128GB · 24-BIT / 96KHZ", w / 2, 650)

    ctx.font = '400 14px "JetBrains Mono", monospace'
    ctx.fillText("DESIGNED IN Y2K SPIRIT · SAKURA EDITION", w / 2, 700)

    tex = THREE.CanvasTexture.new(canvas)
    tex.colorSpace = THREE.SRGBColorSpace
    tex.needsUpdate = True
    return tex


def create_glass_sheen_texture() -> Any:
    THREE = three()
    size = 256
    canvas = js.document.createElement("canvas")
    canvas.width = size
    canvas.height = size
    ctx = canvas.getContext("2d")

    grad = ctx.createLinearGradient(0, 0, size, size)
    grad.addColorStop(0, "rgba(255,255,255,0.42)")
    grad.addColorStop(0.32, "rgba(255,255,255,0.12)")
    grad.addColorStop(0.36, "rgba(255,255,255,0.0)")
    grad.addColorStop(1, "rgba(255,255,255,0.04)")
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, size, size)

    tex = THREE.CanvasTexture.new(canvas)
    tex.colorSpace = THREE.SRGBColorSpace
    tex.needsUpdate = True
    return tex


class IPodSceneController:
    def __init__(
        self,
        container: Any,
        *,
        on_wheel_action: Callable[[str, int], None],
        on_screen_tap_hint: Callable[[], None],
        on_zoom_change: Optional[Callable[[int], None]],
        on_context_lost: Optional[Callable[[bool], None]],
        get_spectrum_bars: Callable[[], list[float]],
        initial_backdrop: str = "skate",
    ) -> None:
        THREE = three()
        ADDONS = three_addons()

        self.container = container
        self.on_wheel_action = on_wheel_action
        self.on_screen_tap_hint = on_screen_tap_hint
        self.on_zoom_change = on_zoom_change
        self.on_context_lost = on_context_lost
        self.get_spectrum_bars = get_spectrum_bars

        self.is_software_gl = detect_software_webgl()
        self.disposables: list[Any] = []
        self._backdrop_textures: dict[str, Any] = {}

        self._vec3 = THREE.Vector3.new()
        self._local_pt = THREE.Vector3.new()
        self.raycaster = THREE.Raycaster.new()
        self.pointer_ndc = THREE.Vector2.new()

        width = max(1, int(container.clientWidth))
        height = max(1, int(container.clientHeight))

        self.renderer = THREE.WebGLRenderer.new(
            js_obj(
                {
                    "antialias": not self.is_software_gl,
                    "alpha": False,
                    "powerPreference": "high-performance",
                }
            )
        )
        self.renderer.outputColorSpace = THREE.SRGBColorSpace
        self.renderer.toneMapping = THREE.ACESFilmicToneMapping
        self.renderer.toneMappingExposure = 1.06
        dpr = 1 if self.is_software_gl else min(float(js.window.devicePixelRatio or 1), 2.0)
        self.renderer.setPixelRatio(dpr)
        self.renderer.setSize(width, height)
        self.renderer.shadowMap.enabled = not self.is_software_gl
        self.renderer.shadowMap.type = THREE.PCFSoftShadowMap

        dom = self.renderer.domElement
        dom.style.width = "100%"
        dom.style.height = "100%"
        dom.style.display = "block"
        dom.style.touchAction = "none"
        container.appendChild(dom)

        self.scene = THREE.Scene.new()
        self.scene.background = THREE.Color.new("#1B1320")

        self.camera = THREE.PerspectiveCamera.new(34, width / height, 0.1, 80)
        self.camera.position.set(0, 0.06, DEFAULT_ZOOM_Z)
        self.camera.lookAt(0, 0, 0)

        pmrem_gen = THREE.PMREMGenerator.new(self.renderer)
        env_tex = pmrem_gen.fromScene(ADDONS.RoomEnvironment.new(), 0.04).texture
        self.scene.environment = env_tex
        self.disposables.append(env_tex)
        pmrem_gen.dispose()

        # Curved 16:9 panoramic backdrop wall behind the iPod
        backdrop_geo = THREE.PlaneGeometry.new(34, 19.125, 36, 1)
        pos_attr = backdrop_geo.attributes.position
        for i in range(int(pos_attr.count)):
            x = float(pos_attr.getX(i))
            pos_attr.setZ(i, (x * x) * 0.022)
        backdrop_geo.computeVertexNormals()

        self.backdrop_mat = THREE.MeshBasicMaterial.new(
            js_obj({"color": THREE.Color.new("#ECE4F0"), "toneMapped": False})
        )
        self.disposables.extend([backdrop_geo, self.backdrop_mat])
        backdrop_mesh = THREE.Mesh.new(backdrop_geo, self.backdrop_mat)
        backdrop_mesh.position.set(0, 0.1, -11.5)
        self.scene.add(backdrop_mesh)

        self.texture_loader = THREE.TextureLoader.new()
        self._preload_backdrops()
        self.set_backdrop(initial_backdrop)

        # Camera-anchored rig: keeps iPod still & centered while camera pans across scenery
        self.ipod_rig_group = THREE.Group.new()
        self.scene.add(self.ipod_rig_group)

        self._setup_lighting()

        self.ipod_group = THREE.Group.new()
        self.ipod_rig_group.add(self.ipod_group)

        self.lcd_renderer = Y2KLcdRenderer()
        self.lcd_texture = THREE.CanvasTexture.new(self.lcd_renderer.canvas)
        self.lcd_texture.colorSpace = THREE.SRGBColorSpace
        self.lcd_texture.generateMipmaps = False
        self.lcd_texture.minFilter = THREE.LinearFilter
        self.lcd_texture.magFilter = THREE.LinearFilter
        self.lcd_texture.anisotropy = self.renderer.capabilities.getMaxAnisotropy()
        self.disposables.append(self.lcd_texture)

        parts = self._build_ipod_model()
        self.click_wheel_group = parts["click_wheel_group"]
        self.center_button_mesh = parts["center_button_mesh"]
        self.center_button_mat = parts["center_button_mat"]
        self.wheel_bevel_mat = parts["wheel_bevel_mat"]
        self.wheel_hit_mesh = parts["wheel_hit_mesh"]
        self.screen_hit_mesh = parts["screen_hit_mesh"]

        if not self.is_software_gl:
            self.renderer.compile(self.scene, self.camera)

        # Runtime state
        self.frame_id = 0
        self.disposed = False
        self.start_time = perf_now()
        self.last_time = self.start_time

        self.os_state: Optional[dict[str, Any]] = None
        self.tracks: list[dict[str, Any]] = []

        self.target_yaw = 0.0
        self.target_pitch = 0.0
        self.current_yaw = math.pi * 1.15
        self.current_pitch = -0.14
        self.hover_tilt_x = 0.0
        self.hover_tilt_y = 0.0
        self.auto_return = True

        self.target_zoom_z = DEFAULT_ZOOM_Z
        self.current_zoom_z = DEFAULT_ZOOM_Z

        self.wheel_tilt_x = 0.0
        self.wheel_tilt_y = 0.0
        self.wheel_depress_z = 0.0
        self.center_depress_z = 0.0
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
        self.active_pointer_id: Optional[int] = None

        self._proxies: list[Any] = []
        self._tick_proxy = create_proxy(self._tick)
        self._bind_events()
        self._start_loop()

    def _preload_backdrops(self) -> None:
        THREE = three()
        max_aniso = self.renderer.capabilities.getMaxAnisotropy()
        for bid, url in BACKDROP_URLS.items():
            tex = self.texture_loader.load(url)
            tex.colorSpace = THREE.SRGBColorSpace
            tex.anisotropy = max_aniso
            self._backdrop_textures[bid] = tex
            self.disposables.append(tex)

    def set_backdrop(self, backdrop_id: str) -> None:
        tex = self._backdrop_textures.get(backdrop_id)
        if tex:
            self.backdrop_mat.map = tex
            self.backdrop_mat.needsUpdate = True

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

    def _setup_lighting(self) -> None:
        THREE = three()
        ADDONS = three_addons()

        hemi = THREE.HemisphereLight.new(0xF3E8FF, 0xFFE4E6, 0.95)
        self.scene.add(hemi)

        key_light = THREE.DirectionalLight.new(0xFFF7FA, 1.55)
        key_light.position.set(4.5, 6.2, 5.8)
        if not self.is_software_gl:
            key_light.castShadow = True
            key_light.shadow.mapSize.set(2048, 2048)
            key_light.shadow.camera.near = 1
            key_light.shadow.camera.far = 22
            key_light.shadow.camera.left = -3.8
            key_light.shadow.camera.right = 3.8
            key_light.shadow.camera.top = 3.8
            key_light.shadow.camera.bottom = -3.8
            key_light.shadow.bias = -0.0004
            key_light.shadow.normalBias = 0.02
        self.ipod_rig_group.add(key_light)

        fill_light = THREE.DirectionalLight.new(0xE0E7FF, 0.75)
        fill_light.position.set(-5.0, 2.2, 3.8)
        self.ipod_rig_group.add(fill_light)

        rim_light = THREE.DirectionalLight.new(0xFFD6EA, 1.5)
        rim_light.position.set(-3.2, 3.8, -5.8)
        self.ipod_rig_group.add(rim_light)

        bounce_light = THREE.PointLight.new(0xFBCFE8, 0.9, 14, 1.5)
        bounce_light.position.set(1.8, -3.2, 3.5)
        self.ipod_rig_group.add(bounce_light)

        if not self.is_software_gl:
            ADDONS.RectAreaLightUniformsLib.init()

            soft_top = THREE.RectAreaLight.new(0xFFF8FB, 2.2, 6.5, 3.5)
            soft_top.position.set(0, 5.2, 3.2)
            soft_top.lookAt(0, 0, 0)
            self.ipod_rig_group.add(soft_top)

            soft_left = THREE.RectAreaLight.new(0xFFCBE4, 2.4, 2.6, 6.4)
            soft_left.position.set(-5.4, 1.0, 3.2)
            soft_left.lookAt(0, 0, 0)
            self.ipod_rig_group.add(soft_left)

            soft_right = THREE.RectAreaLight.new(0xDBEAFE, 2.1, 2.6, 6.0)
            soft_right.position.set(5.4, -0.4, 3.2)
            soft_right.lookAt(0, 0, 0)
            self.ipod_rig_group.add(soft_right)

    def _build_ipod_model(self) -> dict[str, Any]:
        THREE = three()
        body_w = 2.42
        body_h = 4.06
        corner_r = 0.28
        max_aniso = self.renderer.capabilities.getMaxAnisotropy()

        roughness_map, bump_map = create_brushed_metal_maps()
        roughness_map.anisotropy = max_aniso
        bump_map.anisotropy = max_aniso
        self.disposables.extend([roughness_map, bump_map])

        # 1. Darker Anodized Roseberry-Pink Front Aluminum Shell
        front_shape = create_rounded_rect_shape(body_w, body_h, corner_r)
        front_geo = THREE.ExtrudeGeometry.new(
            front_shape,
            js_obj(
                {
                    "depth": 0.22,
                    "bevelEnabled": True,
                    "bevelThickness": 0.045,
                    "bevelSize": 0.04,
                    "bevelSegments": 6,
                    "curveSegments": 28,
                }
            ),
        )
        front_geo.translate(0, 0, -0.02)
        pink_shell_mat = THREE.MeshPhysicalMaterial.new(
            js_obj(
                {
                    "color": THREE.Color.new("#C44D80"),
                    "metalness": 0.5,
                    "roughness": 0.32,
                    "roughnessMap": roughness_map,
                    "bumpMap": bump_map,
                    "bumpScale": 0.0025,
                    "clearcoat": 0.62,
                    "clearcoatRoughness": 0.16,
                    "sheen": 0.25,
                    "sheenColor": THREE.Color.new("#F472B6"),
                    "envMapIntensity": 1.12,
                }
            )
        )
        self.disposables.extend([front_geo, pink_shell_mat])
        front_shell = THREE.Mesh.new(front_geo, pink_shell_mat)
        front_shell.castShadow = True
        front_shell.receiveShadow = True
        self.ipod_group.add(front_shell)

        # 2. Mirror Chrome Backplate + Engraved Y2K Details
        back_shape = create_rounded_rect_shape(body_w * 0.99, body_h * 0.99, corner_r)
        back_geo = THREE.ExtrudeGeometry.new(
            back_shape,
            js_obj(
                {
                    "depth": 0.16,
                    "bevelEnabled": True,
                    "bevelThickness": 0.055,
                    "bevelSize": 0.05,
                    "bevelSegments": 6,
                    "curveSegments": 28,
                }
            ),
        )
        back_geo.translate(0, 0, -0.22)
        chrome_mat = THREE.MeshPhysicalMaterial.new(
            js_obj(
                {
                    "color": THREE.Color.new("#F8FAFC"),
                    "metalness": 0.96,
                    "roughness": 0.09,
                    "clearcoat": 0.7,
                    "clearcoatRoughness": 0.06,
                    "envMapIntensity": 1.45,
                }
            )
        )
        self.disposables.extend([back_geo, chrome_mat])
        back_shell = THREE.Mesh.new(back_geo, chrome_mat)
        back_shell.castShadow = True
        self.ipod_group.add(back_shell)

        back_plate_tex = create_backplate_texture()
        back_plate_tex.anisotropy = max_aniso
        back_decal_geo = THREE.PlaneGeometry.new(1.92, 3.32)
        back_decal_mat = THREE.MeshStandardMaterial.new(
            js_obj(
                {
                    "map": back_plate_tex,
                    "metalness": 0.84,
                    "roughness": 0.20,
                    "polygonOffset": True,
                    "polygonOffsetFactor": -1,
                    "polygonOffsetUnits": -1,
                }
            )
        )
        self.disposables.extend([back_plate_tex, back_decal_geo, back_decal_mat])
        back_decal = THREE.Mesh.new(back_decal_geo, back_decal_mat)
        back_decal.position.set(0, 0, -0.278)
        back_decal.rotation.y = math.pi
        self.ipod_group.add(back_decal)

        # 3. Machined Chrome Outer Screen Trim + Dark-Berry Display Bezel
        trim_shape = create_rounded_rect_shape(2.16, 1.66, 0.13)
        trim_geo = THREE.ExtrudeGeometry.new(
            trim_shape,
            js_obj(
                {
                    "depth": 0.01,
                    "bevelEnabled": True,
                    "bevelThickness": 0.006,
                    "bevelSize": 0.006,
                    "bevelSegments": 2,
                    "curveSegments": 16,
                }
            ),
        )
        self.disposables.append(trim_geo)
        trim_mesh = THREE.Mesh.new(trim_geo, chrome_mat)
        trim_mesh.position.set(0, 0.98, 0.238)
        self.ipod_group.add(trim_mesh)

        bezel_shape = create_rounded_rect_shape(2.10, 1.60, 0.11)
        bezel_geo = THREE.ExtrudeGeometry.new(
            bezel_shape,
            js_obj(
                {
                    "depth": 0.014,
                    "bevelEnabled": True,
                    "bevelThickness": 0.007,
                    "bevelSize": 0.007,
                    "bevelSegments": 2,
                    "curveSegments": 16,
                }
            ),
        )
        bezel_mat = THREE.MeshStandardMaterial.new(
            js_obj({"color": THREE.Color.new("#2E0F24"), "roughness": 0.32, "metalness": 0.18})
        )
        self.disposables.extend([bezel_geo, bezel_mat])
        bezel_mesh = THREE.Mesh.new(bezel_geo, bezel_mat)
        bezel_mesh.position.set(0, 0.98, 0.244)
        self.ipod_group.add(bezel_mesh)

        # 4. Crisp Self-Illuminated Y2K Pixel LCD Screen
        lcd_w = 1.96
        lcd_h = 1.47
        lcd_geo = THREE.PlaneGeometry.new(lcd_w, lcd_h)
        lcd_mat = THREE.MeshBasicMaterial.new(js_obj({"map": self.lcd_texture, "toneMapped": False}))
        self.disposables.extend([lcd_geo, lcd_mat])
        lcd_mesh = THREE.Mesh.new(lcd_geo, lcd_mat)
        lcd_mesh.position.set(0, 0.98, 0.268)
        self.ipod_group.add(lcd_mesh)

        screen_hit_geo = THREE.PlaneGeometry.new(lcd_w, lcd_h)
        screen_hit_mat = THREE.MeshBasicMaterial.new(js_obj({"visible": False}))
        self.disposables.extend([screen_hit_geo, screen_hit_mat])
        screen_hit_mesh = THREE.Mesh.new(screen_hit_geo, screen_hit_mat)
        screen_hit_mesh.position.set(0, 0.98, 0.28)
        screen_hit_mesh.layers.set(1)
        self.ipod_group.add(screen_hit_mesh)

        # 5. Delicate Diagonal Glass Specular Glint
        sheen_tex = create_glass_sheen_texture()
        glass_shape = create_rounded_rect_shape(2.04, 1.54, 0.10)
        glass_geo = THREE.ShapeGeometry.new(glass_shape, 16)
        glass_mat = THREE.MeshBasicMaterial.new(
            js_obj({"map": sheen_tex, "transparent": True, "opacity": 0.22, "depthWrite": False})
        )
        self.disposables.extend([sheen_tex, glass_geo, glass_mat])
        glass_mesh = THREE.Mesh.new(glass_geo, glass_mat)
        glass_mesh.position.set(0, 0.98, 0.273)
        glass_mesh.renderOrder = 2
        self.ipod_group.add(glass_mesh)

        # 6. Tactile Click Wheel Assembly
        click_wheel_group = THREE.Group.new()
        click_wheel_group.position.set(0, -0.84, 0.256)
        self.ipod_group.add(click_wheel_group)

        wheel_outer_r = 0.84
        wheel_inner_r = 0.30
        wheel_ring_geo = THREE.RingGeometry.new(wheel_inner_r, wheel_outer_r, 64)
        wheel_tex = create_click_wheel_texture()
        wheel_tex.anisotropy = max_aniso

        ring_pos = wheel_ring_geo.attributes.position
        ring_uv = wheel_ring_geo.attributes.uv
        for i in range(int(ring_pos.count)):
            x = float(ring_pos.getX(i))
            y = float(ring_pos.getY(i))
            ring_uv.setXY(i, x / (wheel_outer_r * 2) + 0.5, y / (wheel_outer_r * 2) + 0.5)
        ring_uv.needsUpdate = True

        wheel_ring_mat = THREE.MeshStandardMaterial.new(
            js_obj({"map": wheel_tex, "roughness": 0.48, "metalness": 0.05})
        )
        self.disposables.extend([wheel_ring_geo, wheel_tex, wheel_ring_mat])
        wheel_ring_mesh = THREE.Mesh.new(wheel_ring_geo, wheel_ring_mat)
        wheel_ring_mesh.position.z = 0.016
        click_wheel_group.add(wheel_ring_mesh)

        wheel_bevel_geo = THREE.TorusGeometry.new(wheel_outer_r, 0.017, 14, 64)
        wheel_bevel_mat = THREE.MeshStandardMaterial.new(
            js_obj(
                {
                    "color": THREE.Color.new("#DF7AA8"),
                    "emissive": THREE.Color.new("#DB2777"),
                    "emissiveIntensity": 0,
                    "metalness": 0.48,
                    "roughness": 0.22,
                }
            )
        )
        self.disposables.extend([wheel_bevel_geo, wheel_bevel_mat])
        wheel_bevel = THREE.Mesh.new(wheel_bevel_geo, wheel_bevel_mat)
        wheel_bevel.position.z = 0.01
        click_wheel_group.add(wheel_bevel)

        # 7. Center Metallic-Pink Select Button
        center_geo = THREE.CylinderGeometry.new(wheel_inner_r - 0.01, wheel_inner_r, 0.036, 48)
        center_geo.rotateX(math.pi / 2)
        center_button_mat = THREE.MeshPhysicalMaterial.new(
            js_obj(
                {
                    "color": THREE.Color.new("#A3265B"),
                    "emissive": THREE.Color.new("#DB2777"),
                    "emissiveIntensity": 0,
                    "metalness": 0.48,
                    "roughness": 0.24,
                    "clearcoat": 0.72,
                    "clearcoatRoughness": 0.1,
                }
            )
        )
        self.disposables.extend([center_geo, center_button_mat])
        center_button_mesh = THREE.Mesh.new(center_geo, center_button_mat)
        center_button_mesh.position.z = 0.01
        click_wheel_group.add(center_button_mesh)

        center_collar_geo = THREE.TorusGeometry.new(wheel_inner_r, 0.009, 10, 48)
        self.disposables.append(center_collar_geo)
        center_collar = THREE.Mesh.new(center_collar_geo, chrome_mat)
        center_collar.position.z = 0.018
        click_wheel_group.add(center_collar)

        wheel_hit_geo = THREE.CircleGeometry.new(wheel_outer_r + 0.04, 48)
        wheel_hit_mat = THREE.MeshBasicMaterial.new(js_obj({"visible": False}))
        self.disposables.extend([wheel_hit_geo, wheel_hit_mat])
        wheel_hit_mesh = THREE.Mesh.new(wheel_hit_geo, wheel_hit_mat)
        wheel_hit_mesh.position.z = 0.028
        wheel_hit_mesh.layers.set(1)
        click_wheel_group.add(wheel_hit_mesh)

        # 8. Top-Edge Hold Switch & 3.5mm Headphone Jack Collar
        hold_track_geo = THREE.BoxGeometry.new(0.32, 0.04, 0.08)
        hold_track_mat = THREE.MeshStandardMaterial.new(js_obj({"color": "#5B0C2E", "roughness": 0.5}))
        hold_knob_geo = THREE.BoxGeometry.new(0.14, 0.06, 0.07)
        hold_knob_mat = THREE.MeshStandardMaterial.new(
            js_obj({"color": "#E89BC0", "metalness": 0.5, "roughness": 0.25})
        )
        self.disposables.extend([hold_track_geo, hold_track_mat, hold_knob_geo, hold_knob_mat])
        hold_track = THREE.Mesh.new(hold_track_geo, hold_track_mat)
        hold_track.position.set(-0.56, body_h / 2 + 0.04, -0.02)
        self.ipod_group.add(hold_track)
        hold_knob = THREE.Mesh.new(hold_knob_geo, hold_knob_mat)
        hold_knob.position.set(-0.63, body_h / 2 + 0.055, -0.02)
        self.ipod_group.add(hold_knob)

        jack_collar_geo = THREE.CylinderGeometry.new(0.10, 0.10, 0.04, 24)
        jack_hole_geo = THREE.CylinderGeometry.new(0.065, 0.065, 0.05, 24)
        jack_hole_mat = THREE.MeshBasicMaterial.new(js_obj({"color": "#1F121B"}))
        self.disposables.extend([jack_collar_geo, jack_hole_geo, jack_hole_mat])
        jack_collar = THREE.Mesh.new(jack_collar_geo, chrome_mat)
        jack_collar.position.set(0.54, body_h / 2 + 0.04, -0.02)
        self.ipod_group.add(jack_collar)
        jack_hole = THREE.Mesh.new(jack_hole_geo, jack_hole_mat)
        jack_hole.position.set(0.54, body_h / 2 + 0.042, -0.02)
        self.ipod_group.add(jack_hole)

        # 9. Bottom 30-Pin Dock Port with Gold Contacts
        dock_geo = THREE.BoxGeometry.new(0.86, 0.04, 0.11)
        dock_inner_geo = THREE.BoxGeometry.new(0.76, 0.05, 0.06)
        dock_pins_geo = THREE.BoxGeometry.new(0.66, 0.052, 0.015)
        dock_pins_mat = THREE.MeshStandardMaterial.new(
            js_obj({"color": "#FDE68A", "metalness": 0.9, "roughness": 0.2})
        )
        self.disposables.extend([dock_geo, dock_inner_geo, dock_pins_geo, dock_pins_mat])
        dock_bezel = THREE.Mesh.new(dock_geo, chrome_mat)
        dock_bezel.position.set(0, -body_h / 2 - 0.038, -0.02)
        self.ipod_group.add(dock_bezel)
        dock_inner = THREE.Mesh.new(dock_inner_geo, jack_hole_mat)
        dock_inner.position.set(0, -body_h / 2 - 0.04, -0.02)
        self.ipod_group.add(dock_inner)
        dock_pins = THREE.Mesh.new(dock_pins_geo, dock_pins_mat)
        dock_pins.position.set(0, -body_h / 2 - 0.04, -0.02)
        self.ipod_group.add(dock_pins)

        return {
            "click_wheel_group": click_wheel_group,
            "center_button_mesh": center_button_mesh,
            "center_button_mat": center_button_mat,
            "wheel_bevel_mat": wheel_bevel_mat,
            "wheel_hit_mesh": wheel_hit_mesh,
            "screen_hit_mesh": screen_hit_mesh,
        }

    def sync_state(self, os_state: dict[str, Any], tracks: list[dict[str, Any]]) -> None:
        self.os_state = os_state
        self.tracks = tracks
        cur_track = os_state.get("currentTrack")
        if cur_track and cur_track.get("cover_url"):
            self.lcd_renderer.preload_cover(cur_track["cover_url"])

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

    def _update_pointer_ndc(self, client_x: float, client_y: float) -> None:
        rect = self.renderer.domElement.getBoundingClientRect()
        self.pointer_ndc.x = ((client_x - rect.left) / rect.width) * 2 - 1
        self.pointer_ndc.y = -((client_y - rect.top) / rect.height) * 2 + 1

    def _get_wheel_hit_local(self, client_x: float, client_y: float) -> Optional[tuple[float, float]]:
        self._update_pointer_ndc(client_x, client_y)
        self.raycaster.layers.set(1)
        self.raycaster.setFromCamera(self.pointer_ndc, self.camera)
        hits = self.raycaster.intersectObject(self.wheel_hit_mesh, False)
        if len(hits) == 0:
            return None
        self._local_pt.copy(hits[0].point)
        self.click_wheel_group.worldToLocal(self._local_pt)
        return float(self._local_pt.x), float(self._local_pt.y)

    def _is_screen_hit(self, client_x: float, client_y: float) -> bool:
        self._update_pointer_ndc(client_x, client_y)
        self.raycaster.layers.set(1)
        self.raycaster.setFromCamera(self.pointer_ndc, self.camera)
        return len(self.raycaster.intersectObject(self.screen_hit_mesh, False)) > 0

    def _on_pointer_down(self, e: Any) -> None:
        if self.disposed:
            return
        self.active_pointer_id = int(e.pointerId)
        self.renderer.domElement.setPointerCapture(e.pointerId)
        cx = float(e.clientX)
        cy = float(e.clientY)
        self.last_pointer_x = cx
        self.last_pointer_y = cy

        wheel_pt = self._get_wheel_hit_local(cx, cy)
        if wheel_pt is not None:
            wx, wy = wheel_pt
            self.drag_mode = "wheel"
            self.wheel_down_local_x = wx
            self.wheel_down_local_y = wy
            self.prev_wheel_angle = math.atan2(wy, wx)
            self.wheel_accum_angle = 0.0
            self.wheel_moved = False
            self.press_hold_until = perf_now() + 115.0
            self.wheel_glow_strength = 0.85

            if math.hypot(wx, wy) <= 0.30:
                self.center_depress_z = -0.026
            else:
                self.wheel_depress_z = -0.015
                self._apply_quadrant_tilt(wx, wy)
            return

        self.drag_mode = "orbit"
        self.wheel_moved = False

    def _on_pointer_move(self, e: Any) -> None:
        if self.disposed:
            return
        THREE = three()
        cx = float(e.clientX)
        cy = float(e.clientY)

        if self.drag_mode == "none":
            self._update_pointer_ndc(cx, cy)
            self.hover_tilt_y = float(self.pointer_ndc.x) * 0.10
            self.hover_tilt_x = -float(self.pointer_ndc.y) * 0.08
            wheel_pt = self._get_wheel_hit_local(cx, cy)
            self.is_hovering_center = wheel_pt is not None and math.hypot(wheel_pt[0], wheel_pt[1]) <= 0.32
            self.renderer.domElement.style.cursor = "pointer" if wheel_pt is not None else "grab"
            return

        if int(e.pointerId) != self.active_pointer_id:
            return

        dx = cx - self.last_pointer_x
        dy = cy - self.last_pointer_y
        self.last_pointer_x = cx
        self.last_pointer_y = cy

        if math.hypot(dx, dy) > 3:
            self.wheel_moved = True

        if self.drag_mode == "wheel":
            wheel_pt = self._get_wheel_hit_local(cx, cy)
            if wheel_pt is None:
                return
            wx, wy = wheel_pt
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
            self.renderer.domElement.style.cursor = "grabbing"
            self.target_yaw += dx * 0.011
            self.target_pitch = float(
                THREE.MathUtils.clamp(self.target_pitch + dy * 0.009, -1.05, 1.05)
            )

    def _on_pointer_up(self, e: Any) -> None:
        if self.disposed or int(e.pointerId) != self.active_pointer_id:
            return
        try:
            self.renderer.domElement.releasePointerCapture(e.pointerId)
        except Exception:
            pass

        if self.drag_mode == "wheel":
            if not self.wheel_moved:
                self.press_hold_until = perf_now() + 115.0
                self.wheel_glow_strength = 1.0
                r = math.hypot(self.wheel_down_local_x, self.wheel_down_local_y)
                if r <= 0.30:
                    self.center_depress_z = -0.026
                    self.on_wheel_action("SELECT", 0)
                else:
                    self.wheel_depress_z = -0.016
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
            if not self.wheel_moved and self._is_screen_hit(float(e.clientX), float(e.clientY)):
                self.on_screen_tap_hint()
            if self.auto_return:
                self.target_yaw = 0.0
                self.target_pitch = 0.0
            self.renderer.domElement.style.cursor = "grab"

        self.drag_mode = "none"
        self.active_pointer_id = None

    def _on_mouse_wheel(self, e: Any) -> None:
        if self.disposed:
            return
        wheel_pt = self._get_wheel_hit_local(float(e.clientX), float(e.clientY))
        if wheel_pt is None:
            return

        e.preventDefault()
        dy = float(e.deltaY)
        dx = float(e.deltaX)
        raw_delta = dy if abs(dy) >= abs(dx) else dx
        if raw_delta == 0:
            return

        mode = int(e.deltaMode)
        line_mult = 24 if mode == 1 else (120 if mode == 2 else 1)
        delta_px = raw_delta * line_mult

        self.touchpad_scroll_accum += delta_px
        step_px = 28.0
        while abs(self.touchpad_scroll_accum) >= step_px:
            direction = 1 if self.touchpad_scroll_accum > 0 else -1
            self.touchpad_scroll_accum -= direction * step_px
            self.wheel_glow_strength = 1.0
            self.press_hold_until = perf_now() + 90.0
            self.center_depress_z = -0.012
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

    def _on_resize(self, _e: Any = None) -> None:
        if self.disposed:
            return
        width = max(1, int(self.container.clientWidth))
        height = max(1, int(self.container.clientHeight))
        self.camera.aspect = width / height
        self.camera.updateProjectionMatrix()
        self.renderer.setSize(width, height)

    def _on_context_lost(self, e: Any) -> None:
        e.preventDefault()
        if self.on_context_lost:
            self.on_context_lost(True)

    def _on_context_restored(self, _e: Any = None) -> None:
        if self.on_context_lost:
            self.on_context_lost(False)

    def _bind_events(self) -> None:
        dom = self.renderer.domElement

        def add_listener(target: Any, event: str, fn: Callable[..., Any], options: Any = None) -> None:
            proxy = create_proxy(fn)
            self._proxies.append((target, event, proxy))
            if options is not None:
                target.addEventListener(event, proxy, options)
            else:
                target.addEventListener(event, proxy)

        add_listener(dom, "pointerdown", self._on_pointer_down)
        add_listener(dom, "wheel", self._on_mouse_wheel, js_obj({"passive": False}))
        add_listener(js.window, "pointermove", self._on_pointer_move)
        add_listener(js.window, "pointerup", self._on_pointer_up)
        add_listener(js.window, "pointercancel", self._on_pointer_up)
        add_listener(js.window, "resize", self._on_resize)
        add_listener(dom, "webglcontextlost", self._on_context_lost)
        add_listener(dom, "webglcontextrestored", self._on_context_restored)

    def _after_draw(self) -> None:
        gl = self.renderer.getContext()
        if not gl or not hasattr(gl, "fenceSync"):
            self.frame_id = int(js.window.setTimeout(self._tick_proxy, 80))
            return
        sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0)
        gl.flush()

        def poll(_arg: Any = None) -> None:
            if self.disposed:
                if sync:
                    gl.deleteSync(sync)
                poll_proxy.destroy()
                return
            state = gl.getSyncParameter(sync, gl.SYNC_STATUS) if sync else None
            if state == gl.UNSIGNALED:
                self.frame_id = int(js.window.setTimeout(poll_proxy, 5))
            else:
                if sync:
                    gl.deleteSync(sync)
                poll_proxy.destroy()
                self.frame_id = int(js.window.setTimeout(self._tick_proxy, 80))

        poll_proxy = create_proxy(poll)
        self.frame_id = int(js.window.setTimeout(poll_proxy, 5))

    def _tick(self, _ts: Any = None) -> None:
        if self.disposed:
            return
        THREE = three()
        now = perf_now()
        dt = min(0.05, (now - self.last_time) / 1000.0)
        self.last_time = now
        elapsed_sec = (now - self.start_time) / 1000.0

        # Smooth damped camera zoom
        self.current_zoom_z = float(THREE.MathUtils.damp(self.current_zoom_z, self.target_zoom_z, 10, dt))

        # Gentle cinematic camera panning across the 16:9 panoramic backdrop while addrianpod stays still & centered
        pan_angle = math.sin(elapsed_sec * 0.16) * 0.22
        pan_y = math.sin(elapsed_sec * 0.11) * 0.12
        self.camera.position.set(
            math.sin(pan_angle) * self.current_zoom_z,
            0.06 + pan_y,
            math.cos(pan_angle) * self.current_zoom_z,
        )
        self.camera.lookAt(0, 0, 0)
        self.ipod_rig_group.lookAt(self.camera.position)

        if self.drag_mode != "wheel" and now >= self.press_hold_until:
            self.wheel_tilt_x = 0.0
            self.wheel_tilt_y = 0.0
            self.wheel_depress_z = 0.0
            self.center_depress_z = 0.0

        self.wheel_glow_strength = float(THREE.MathUtils.damp(self.wheel_glow_strength, 0.0, 10, dt))
        self.wheel_bevel_mat.emissiveIntensity = self.wheel_glow_strength * 0.75

        self.center_hover_glow = float(
            THREE.MathUtils.damp(
                self.center_hover_glow,
                0.32 if self.is_hovering_center else 0.0,
                12,
                dt,
            )
        )
        self.center_button_mat.emissiveIntensity = self.center_hover_glow + self.wheel_glow_strength * 0.35

        rot_lambda = 18.0 if self.drag_mode == "orbit" else 5.2
        desired_yaw = self.target_yaw + (self.hover_tilt_y if self.drag_mode == "none" else 0.0)
        desired_pitch = self.target_pitch + (self.hover_tilt_x if self.drag_mode == "none" else 0.0)

        self.current_yaw = float(THREE.MathUtils.damp(self.current_yaw, desired_yaw, rot_lambda, dt))
        self.current_pitch = float(THREE.MathUtils.damp(self.current_pitch, desired_pitch, rot_lambda, dt))

        self.ipod_group.rotation.y = self.current_yaw
        self.ipod_group.rotation.x = self.current_pitch

        press_lambda = 36.0 if (self.wheel_depress_z != 0.0 or self.center_depress_z != 0.0) else 18.0
        self.click_wheel_group.rotation.x = float(
            THREE.MathUtils.damp(self.click_wheel_group.rotation.x, self.wheel_tilt_x, press_lambda, dt)
        )
        self.click_wheel_group.rotation.y = float(
            THREE.MathUtils.damp(self.click_wheel_group.rotation.y, self.wheel_tilt_y, press_lambda, dt)
        )
        self.click_wheel_group.position.z = float(
            THREE.MathUtils.damp(self.click_wheel_group.position.z, 0.256 + self.wheel_depress_z, press_lambda, dt)
        )
        self.center_button_mesh.position.z = float(
            THREE.MathUtils.damp(self.center_button_mesh.position.z, 0.01 + self.center_depress_z, press_lambda, dt)
        )

        if self.os_state is not None:
            bars = self.get_spectrum_bars()
            self.lcd_renderer.render(self.os_state, self.tracks, bars, elapsed_sec)
            self.lcd_texture.needsUpdate = True

        self._vec3.set(0, 0, 0)
        self.renderer.render(self.scene, self.camera)

        if self.is_software_gl:
            self._after_draw()
        else:
            self.frame_id = int(js.requestAnimationFrame(self._tick_proxy))

    def _start_loop(self) -> None:
        if self.is_software_gl:
            self._tick()
        else:
            self.frame_id = int(js.requestAnimationFrame(self._tick_proxy))

    def dispose(self) -> None:
        self.disposed = True
        js.cancelAnimationFrame(self.frame_id)
        js.window.clearTimeout(self.frame_id)

        for target, event, proxy in self._proxies:
            target.removeEventListener(event, proxy)
            proxy.destroy()
        self._proxies.clear()
        self._tick_proxy.destroy()

        for item in self.disposables:
            item.dispose()
        self.renderer.dispose()
        dom = self.renderer.domElement
        if dom.parentNode == self.container:
            self.container.removeChild(dom)
