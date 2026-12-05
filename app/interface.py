"""Main Tkinter desktop interface for addrianpod."""

from __future__ import annotations

import io
import os
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Any, Optional
from urllib.request import Request, urlopen
from PIL import Image, ImageTk

from app.audio_engine import DesktopAudioEngine
from app.ipod_canvas import DEFAULT_ZOOM_Z, IPodCanvasView
from app.ipod_os import IPodOS
from app.music_library import MusicLibrary
from app.music_search import USER_AGENT, resolve_and_download_track, search_music
from app.settings import (
    BACKDROP_LABELS,
    ICONS_DIR,
    SettingsManager,
    register_bundled_fonts,
)
from app.storage import LibraryStore


SEARCH_TABS = (
    ("all", "All"),
    ("youtube", "YouTube"),
    ("spotify", "Spotify"),
    ("catalog", "Catalog"),
)

AUDIO_FILE_TYPES = [
    (
        "Audio Files",
        "*.flac *.wav *.wave *.aiff *.aif *.aifc *.m4a *.alac *.aac *.ogg *.oga *.opus *.mp3 *.webm",
    ),
    ("All Files", "*.*"),
]

IMAGE_FILE_TYPES = [
    ("Image Files", "*.png *.jpg *.jpeg *.webp *.gif"),
    ("All Files", "*.*"),
]


def _format_duration(sec: float) -> str:
    if not sec or sec <= 0:
        return "--:--"
    total = round(sec)
    return f"{total // 60}:{total % 60:02d}"


def _source_badge_colors(source: str) -> tuple[str, str]:
    if source == "youtube":
        return "#FEE2E2", "#B91C1C"
    if source == "spotify":
        return "#DCFCE7", "#15803D"
    if source == "soundcloud":
        return "#FFEDD5", "#C2410C"
    if source == "apple":
        return "#FCE7F3", "#BE185D"
    return "#EDE9FE", "#6D28D9"


class AddrianPodWindow:
    """Complete Tkinter desktop application preserving the addrianpod experience."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        register_bundled_fonts()

        self.root.title("addrianpod — Y2K High-Res 3D Music Player")
        self.root.geometry("1220x800")
        self.root.minsize(860, 620)
        self.root.configure(bg="#1B1320")
        self._set_window_icon()

        # Core services
        self.settings = SettingsManager()
        self.store = LibraryStore()
        self.library = MusicLibrary(self.store)
        self.os_state_mgr = IPodOS(self.store, self.settings)
        self.audio = DesktopAudioEngine()

        self.audio.set_volume(self.os_state_mgr.volume)
        self.audio.on_time_update = self._on_audio_time_update
        self.audio.on_ended = lambda: self._handle_wheel_action("TRACK_ENDED", 0)
        self.audio.on_error = self.show_hint

        # Fonts (cross-platform with Silkscreen when available)
        ui_family = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
        self.ui_family = ui_family
        self.font_pixel = ("Silkscreen", 11, "bold") if os.name == "nt" else ("DejaVu Sans Mono", 11, "bold")
        self.font_ui = (ui_family, 10)
        self.font_ui_bold = (ui_family, 10, "bold")
        self.font_small = (ui_family, 9)
        self.font_small_bold = (ui_family, 9, "bold")
        self.font_xs = (ui_family, 8)
        self.font_xs_bold = (ui_family, 8, "bold")
        self.font_xxs_bold = (ui_family, 7, "bold")

        # UI state
        self.upload_open = False
        self.dock_collapsed = False
        self.auto_return = bool(self.settings.get("auto_return", True))
        self.active_backdrop = str(self.settings.get("backdrop", "skate"))
        self.zoom_percent = int(self.settings.get("zoom_percent", 100))

        self.selected_audio_path: Optional[str] = None
        self.selected_cover_path: Optional[str] = None
        self.cover_preview_photo: Optional[ImageTk.PhotoImage] = None
        self.is_submitting = False

        self.search_source = "all"
        self.search_results: list[dict[str, Any]] = []
        self.search_thumbs: dict[str, ImageTk.PhotoImage] = {}
        self.is_searching = False
        self.spotify_configured = True
        self.importing_id: Optional[str] = None
        self.added_ids: dict[str, bool] = {}
        self._search_after_id: Optional[str] = None
        self._search_seq = 0
        self._hint_after_id: Optional[str] = None
        self._poll_after_id: Optional[str] = None
        self._closed = False

        self._build_ui()
        self._sync_scene_state()
        self._render_library_list()
        self._bind_shortcuts()

        # Apply saved zoom & auto-return
        self.canvas_view.set_auto_return(self.auto_return)
        if self.zoom_percent > 0:
            self.canvas_view.target_zoom_z = DEFAULT_ZOOM_Z / (self.zoom_percent / 100.0)
            self.canvas_view.current_zoom_z = self.canvas_view.target_zoom_z
            self._set_zoom_label(self.canvas_view.get_zoom_percent())

        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._poll_audio()

    def _set_window_icon(self) -> None:
        icon_file = ICONS_DIR / "app_icon.png"
        if icon_file.is_file():
            try:
                img = Image.open(icon_file)
                self._win_icon = ImageTk.PhotoImage(img)
                self.root.iconphoto(True, self._win_icon)
            except Exception:
                pass

    def _build_ui(self) -> None:
        # 1. Full-viewport 3D-projected Canvas
        self.canvas_view = IPodCanvasView(
            self.root,
            on_wheel_action=self._handle_wheel_action,
            on_screen_tap_hint=lambda: self.show_hint("Navigate using the 3D click wheel below"),
            on_zoom_change=self._set_zoom_label,
            get_spectrum_bars=lambda: self.audio.get_spectrum_bars(12),
            initial_backdrop=self.active_backdrop,
        )

        # 2. Top-Left Floating Brand Header
        self.header_frame = tk.Frame(
            self.root,
            bg="#FFFFFF",
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            padx=12,
            pady=5,
        )
        self.header_frame.place(x=16, y=16, anchor="nw")
        tk.Label(
            self.header_frame,
            text="addrianpod",
            bg="#FFFFFF",
            fg="#831843",
            font=self.font_pixel,
        ).pack()

        # 3. Top-Center Toast Hint Banner
        self.hint_label = tk.Label(
            self.root,
            text="",
            bg="#FFFFFF",
            fg="#831843",
            font=self.font_small_bold,
            highlightbackground="#FBCFE8",
            highlightthickness=1,
            padx=14,
            pady=5,
        )

        # 4. Top-Right Upload Toggle Button
        self.upload_toggle_btn = tk.Button(
            self.root,
            text="↑ Upload",
            command=self._toggle_upload_drawer,
            bg="#FFFFFF",
            fg="#2D1B28",
            activebackground="#FFF5F9",
            activeforeground="#831843",
            font=self.font_ui_bold,
            relief="flat",
            bd=0,
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            padx=14,
            pady=6,
            cursor="hand2",
        )
        self.upload_toggle_btn.place(relx=1.0, x=-16, y=16, anchor="ne")

        # 5. Upload & Search Floating Drawer
        self._build_upload_drawer()

        # 6. Collapsible Bottom Control Dock
        self._build_bottom_dock()

    def _build_upload_drawer(self) -> None:
        self.drawer_outer = tk.Frame(
            self.root,
            bg="#FFFFFF",
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            width=392,
            height=590,
        )
        self.drawer_outer.pack_propagate(False)

        self.drawer_scroll_canvas = tk.Canvas(
            self.drawer_outer,
            bg="#FFFFFF",
            highlightthickness=0,
            bd=0,
        )
        drawer_vsb = ttk.Scrollbar(
            self.drawer_outer,
            orient="vertical",
            command=self.drawer_scroll_canvas.yview,
        )
        self.drawer_scroll_canvas.configure(yscrollcommand=drawer_vsb.set)
        drawer_vsb.pack(side="right", fill="y")
        self.drawer_scroll_canvas.pack(side="left", fill="both", expand=True)

        self.drawer_inner = tk.Frame(self.drawer_scroll_canvas, bg="#FFFFFF", padx=14, pady=12)
        self._drawer_win_id = self.drawer_scroll_canvas.create_window(
            (0, 0), window=self.drawer_inner, anchor="nw", width=372
        )
        self.drawer_inner.bind(
            "<Configure>",
            lambda _e: self.drawer_scroll_canvas.configure(
                scrollregion=self.drawer_scroll_canvas.bbox("all")
            ),
        )
        self.root.bind_all("<MouseWheel>", self._on_global_scroll_windows, add="+")
        self.root.bind_all("<Button-4>", self._on_global_scroll_linux, add="+")
        self.root.bind_all("<Button-5>", self._on_global_scroll_linux, add="+")

        # --- Search Music Section ---
        s_hdr = tk.Frame(self.drawer_inner, bg="#FFFFFF")
        s_hdr.pack(fill="x")
        tk.Label(s_hdr, text="Search Music", bg="#FFFFFF", fg="#2D1B28", font=self.font_ui_bold).pack(side="left")
        tk.Label(s_hdr, text="YouTube · Spotify · Catalog", bg="#FFFFFF", fg="#7A5C71", font=self.font_small).pack(side="right")

        s_bar = tk.Frame(self.drawer_inner, bg="#FFFFFF")
        s_bar.pack(fill="x", pady=(8, 6))

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._on_search_var_change())
        self.search_entry = tk.Entry(
            s_bar,
            textvariable=self.search_var,
            bg="#FAF8FB",
            fg="#2D1B28",
            insertbackground="#DB2777",
            relief="flat",
            highlightbackground="#EBD8E5",
            highlightcolor="#DB2777",
            highlightthickness=1,
            font=self.font_small,
        )
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.search_entry.bind("<Return>", lambda _e: self._trigger_search_now())

        self.search_clear_btn = tk.Button(
            s_bar,
            text="×",
            command=self._clear_search,
            bg="#FAF8FB",
            fg="#7A5C71",
            relief="flat",
            bd=0,
            font=self.font_small_bold,
            cursor="hand2",
            padx=5,
        )

        self.search_btn = tk.Button(
            s_bar,
            text="Search",
            command=self._trigger_search_now,
            bg="#FFFFFF",
            fg="#831843",
            activebackground="#FFF5F9",
            relief="flat",
            bd=0,
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            font=self.font_small_bold,
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.search_btn.pack(side="right", padx=(6, 0))

        # Source tabs
        self.search_tabs_frame = tk.Frame(self.drawer_inner, bg="#F5EDF3", padx=3, pady=3)
        self.search_tabs_frame.pack(fill="x", pady=(0, 6))
        self.search_tab_btns: dict[str, tk.Button] = {}
        for col, (tid, label) in enumerate(SEARCH_TABS):
            self.search_tabs_frame.columnconfigure(col, weight=1)
            btn = tk.Button(
                self.search_tabs_frame,
                text=label,
                command=lambda s=tid: self._select_search_source(s),
                relief="flat",
                bd=0,
                font=self.font_small_bold,
                pady=3,
                cursor="hand2",
            )
            btn.grid(row=0, column=col, sticky="ew", padx=1)
            self.search_tab_btns[tid] = btn
        self._refresh_search_tabs()

        self.search_status_label = tk.Label(
            self.drawer_inner,
            text="",
            bg="#FFF1F2",
            fg="#BE123C",
            font=self.font_small,
            wraplength=330,
            justify="left",
            padx=8,
            pady=5,
        )

        self.spotify_notice_frame = tk.Frame(
            self.drawer_inner,
            bg="#FFF8FB",
            highlightbackground="#FBCFE8",
            highlightthickness=1,
            padx=8,
            pady=6,
        )
        tk.Label(
            self.spotify_notice_frame,
            text="Direct Spotify API search requires SPOTIFY_CLIENT_ID & SPOTIFY_CLIENT_SECRET.",
            bg="#FFF8FB",
            fg="#7A5C71",
            font=self.font_small,
            wraplength=325,
            justify="left",
        ).pack(anchor="w")
        tk.Button(
            self.spotify_notice_frame,
            text="Show YouTube & Streaming Catalog results instead",
            command=lambda: self._select_search_source("all"),
            bg="#FFF8FB",
            fg="#DB2777",
            relief="flat",
            bd=0,
            font=self.font_small_bold,
            cursor="hand2",
        ).pack(anchor="w", pady=(3, 0))

        self.search_results_frame = tk.Frame(self.drawer_inner, bg="#FFFFFF")

        # Divider
        div = tk.Frame(self.drawer_inner, bg="#FFFFFF", pady=8)
        div.pack(fill="x")
        tk.Frame(div, bg="#F0E2EC", height=1).pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(div, text=" OR UPLOAD LOCAL FILE ", bg="#FFFFFF", fg="#9D7A91", font=self.font_xs_bold).pack(side="left")
        tk.Frame(div, bg="#F0E2EC", height=1).pack(side="left", fill="x", expand=True, pady=6)

        # --- Local Upload Section ---
        u_hdr = tk.Frame(self.drawer_inner, bg="#FFFFFF")
        u_hdr.pack(fill="x")
        tk.Label(u_hdr, text="Song & Cover", bg="#FFFFFF", fg="#2D1B28", font=self.font_small_bold).pack(side="left")
        tk.Label(u_hdr, text="FLAC · WAV · ALAC · MP3", bg="#FFFFFF", fg="#7A5C71", font=self.font_small).pack(side="right")

        self.audio_drop_btn = tk.Frame(
            self.drawer_inner,
            bg="#FAF8FB",
            highlightbackground="#DFC8D8",
            highlightthickness=1,
            padx=10,
            pady=9,
            cursor="hand2",
        )
        self.audio_drop_btn.pack(fill="x", pady=(6, 8))
        self.audio_drop_title = tk.Label(
            self.audio_drop_btn,
            text="♫ Choose audio file",
            bg="#FAF8FB",
            fg="#2D1B28",
            font=self.font_small_bold,
        )
        self.audio_drop_title.pack()
        self.audio_drop_sub = tk.Label(
            self.audio_drop_btn,
            text="Click to browse lossless / hi-res tracks",
            bg="#FAF8FB",
            fg="#7A5C71",
            font=self.font_xs,
        )
        self.audio_drop_sub.pack()
        for w in (self.audio_drop_btn, self.audio_drop_title, self.audio_drop_sub):
            w.bind("<Button-1>", lambda _e: self._choose_audio_file())

        meta_row = tk.Frame(self.drawer_inner, bg="#FFFFFF")
        meta_row.pack(fill="x")

        self.cover_box = tk.Frame(
            meta_row,
            bg="#FAF8FB",
            highlightbackground="#DFC8D8",
            highlightthickness=1,
            width=84,
            height=84,
            cursor="hand2",
        )
        self.cover_box.pack(side="left")
        self.cover_box.pack_propagate(False)
        self.cover_preview_label = tk.Label(
            self.cover_box,
            text="+\nCover art",
            bg="#FAF8FB",
            fg="#7A5C71",
            font=self.font_xs_bold,
            cursor="hand2",
        )
        self.cover_preview_label.pack(fill="both", expand=True)
        for w in (self.cover_box, self.cover_preview_label):
            w.bind("<Button-1>", lambda _e: self._choose_cover_file())

        fields_col = tk.Frame(meta_row, bg="#FFFFFF")
        fields_col.pack(side="left", fill="both", expand=True, padx=(10, 0))

        tk.Label(fields_col, text="Song name", bg="#FFFFFF", fg="#7A5C71", font=self.font_xs_bold).pack(anchor="w")
        self.song_name_var = tk.StringVar()
        self.song_entry = tk.Entry(
            fields_col,
            textvariable=self.song_name_var,
            bg="#FFFFFF",
            fg="#2D1B28",
            relief="flat",
            highlightbackground="#EBD8E5",
            highlightcolor="#DB2777",
            highlightthickness=1,
            font=self.font_small,
        )
        self.song_entry.pack(fill="x", ipady=3, pady=(1, 5))

        tk.Label(fields_col, text="Artist name", bg="#FFFFFF", fg="#7A5C71", font=self.font_xs_bold).pack(anchor="w")
        self.artist_name_var = tk.StringVar()
        self.artist_entry = tk.Entry(
            fields_col,
            textvariable=self.artist_name_var,
            bg="#FFFFFF",
            fg="#2D1B28",
            relief="flat",
            highlightbackground="#EBD8E5",
            highlightcolor="#DB2777",
            highlightthickness=1,
            font=self.font_small,
        )
        self.artist_entry.pack(fill="x", ipady=3, pady=(1, 0))

        self.upload_error_label = tk.Label(
            self.drawer_inner,
            text="",
            bg="#FFF1F2",
            fg="#BE123C",
            font=self.font_small,
            wraplength=330,
            justify="left",
            padx=8,
            pady=4,
        )

        self.upload_submit_btn = tk.Button(
            self.drawer_inner,
            text="Add to addrianpod",
            command=self._submit_local_upload,
            bg="#F3C6DA",
            fg="#FFFFFF",
            activebackground="#BE185D",
            activeforeground="#FFFFFF",
            disabledforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=self.font_small_bold,
            pady=7,
            cursor="hand2",
            state="disabled",
        )
        self.upload_submit_btn.pack(fill="x", pady=(10, 0))

        # --- Saved Library Section ---
        self.library_section = tk.Frame(self.drawer_inner, bg="#FFFFFF", pady=10)
        tk.Frame(self.library_section, bg="#F3E6EF", height=1).pack(fill="x", pady=(0, 8))
        lib_hdr = tk.Frame(self.library_section, bg="#FFFFFF")
        lib_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(lib_hdr, text="Library", bg="#FFFFFF", fg="#7A5C71", font=self.font_small_bold).pack(side="left")
        self.library_count_label = tk.Label(lib_hdr, text="0 tracks", bg="#FFFFFF", fg="#7A5C71", font=self.font_small)
        self.library_count_label.pack(side="right")
        self.library_list_frame = tk.Frame(self.library_section, bg="#FFFFFF")
        self.library_list_frame.pack(fill="x")

    def _build_bottom_dock(self) -> None:
        self.dock_panel = tk.Frame(
            self.root,
            bg="#FFFFFF",
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            padx=10,
            pady=6,
        )
        self.dock_panel.place(relx=0.5, rely=1.0, y=-12, anchor="s")

        self.dock_collapse_btn = tk.Button(
            self.root,
            text="⌄ Hide Controls",
            command=self._toggle_dock,
            bg="#FFFFFF",
            fg="#7A5C71",
            activebackground="#FFF5F9",
            relief="flat",
            bd=0,
            highlightbackground="#EBD8E5",
            highlightthickness=1,
            font=self.font_xs_bold,
            padx=10,
            pady=3,
            cursor="hand2",
        )
        self.dock_collapse_btn.place(relx=0.5, rely=1.0, y=-62, anchor="s")

        # Backdrop tabs
        bg_box = tk.Frame(self.dock_panel, bg="#FAF5F8", padx=3, pady=3)
        bg_box.pack(side="left", padx=(0, 8))
        self.backdrop_btns: dict[str, tk.Button] = {}
        for bid, label in BACKDROP_LABELS:
            btn = tk.Button(
                bg_box,
                text=label,
                command=lambda b=bid: self._select_backdrop(b),
                relief="flat",
                bd=0,
                font=self.font_small_bold,
                padx=9,
                pady=3,
                cursor="hand2",
            )
            btn.pack(side="left", padx=1)
            self.backdrop_btns[bid] = btn
        self._refresh_backdrop_tabs()

        # Zoom controls
        zoom_box = tk.Frame(self.dock_panel, bg="#FAF5F8", padx=4, pady=3)
        zoom_box.pack(side="left", padx=(0, 8))
        tk.Button(
            zoom_box,
            text="−",
            command=self._zoom_out,
            bg="#FAF5F8",
            fg="#DB2777",
            activebackground="#FCE7F3",
            relief="flat",
            bd=0,
            font=self.font_ui_bold,
            width=2,
            cursor="hand2",
        ).pack(side="left")
        self.zoom_label = tk.Label(
            zoom_box,
            text=f"{self.zoom_percent}%",
            bg="#FAF5F8",
            fg="#2D1B28",
            font=self.font_small_bold,
            width=5,
        )
        self.zoom_label.pack(side="left")
        tk.Button(
            zoom_box,
            text="+",
            command=self._zoom_in,
            bg="#FAF5F8",
            fg="#DB2777",
            activebackground="#FCE7F3",
            relief="flat",
            bd=0,
            font=self.font_ui_bold,
            width=2,
            cursor="hand2",
        ).pack(side="left")

        # Recenter button
        tk.Button(
            self.dock_panel,
            text="↺ Recenter",
            command=self._recenter,
            bg="#FAF5F8",
            fg="#2D1B28",
            activebackground="#FDF2F8",
            relief="flat",
            bd=0,
            font=self.font_small_bold,
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="left", padx=(0, 8))

        # Auto-return toggle
        self.autoreturn_btn = tk.Button(
            self.dock_panel,
            text="Snap to Center" if self.auto_return else "Free 3D Inspect",
            command=self._toggle_auto_return,
            bg="#FAF5F8",
            fg="#DB2777" if self.auto_return else "#7C3AED",
            activebackground="#FDF2F8",
            relief="flat",
            bd=0,
            font=self.font_small_bold,
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.autoreturn_btn.pack(side="left")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<KeyPress>", self._on_key_press)

    def _on_key_press(self, event: tk.Event) -> None:
        focus = self.root.focus_get()
        if isinstance(focus, (tk.Entry, tk.Text)):
            return
        keysym = event.keysym
        char = event.char
        if char in ("+", "=") or keysym in ("plus", "equal", "KP_Add"):
            self._zoom_in()
        elif char in ("-", "_") or keysym in ("minus", "underscore", "KP_Subtract"):
            self._zoom_out()
        elif keysym == "Escape" and self.upload_open:
            self._toggle_upload_drawer()
        elif keysym == "Up":
            self._handle_wheel_action("WHEEL_SCROLL", -1)
        elif keysym == "Down":
            self._handle_wheel_action("WHEEL_SCROLL", 1)
        elif keysym == "Left":
            self._handle_wheel_action("PREV", 0)
        elif keysym == "Right":
            self._handle_wheel_action("NEXT", 0)
        elif keysym == "Return":
            self._handle_wheel_action("SELECT", 0)
        elif keysym == "space":
            self._handle_wheel_action("PLAY_PAUSE", 0)

    # ── OS & Audio Sync ───────────────────────────────────────────────────────────────────
    def _sync_scene_state(self) -> None:
        tracks = [t.to_dict() for t in self.library.list_tracks()]
        os_state = self.os_state_mgr.serialize_state()
        self.canvas_view.sync_state(os_state, tracks)

    def _handle_wheel_action(self, action: str, delta: int = 0) -> None:
        cur_t = self.audio.get_current_time() if action != "TRACK_ENDED" else None
        result = self.os_state_mgr.handle_wheel(action, delta=delta, current_time=cur_t)
        os_state = result["osState"]
        effect = result["effect"]

        if effect.get("click"):
            self.audio.play_clicker_tick()

        etype = effect.get("type")
        if etype == "set_volume" and isinstance(effect.get("volume"), (int, float)):
            self.audio.set_volume(float(effect["volume"]))
        elif etype == "seek_to" and isinstance(effect.get("time"), (int, float)):
            self.audio.seek_to(float(effect["time"]))
        elif etype == "stop":
            self.audio.stop()
        elif etype == "toggle_play":
            if effect.get("isPlaying"):
                tid = effect.get("trackId") or os_state.get("currentTrackId")
                tr = self.library.get_track(str(tid)) if tid else None
                if tr and self.audio.current_track_id != tr.id:
                    try:
                        self.audio.play_track(tr)
                    except Exception as exc:
                        self.show_hint(str(exc))
                else:
                    self.audio.resume()
            else:
                self.audio.pause()
        elif etype == "play_track" and effect.get("trackId"):
            tr = self.library.get_track(str(effect["trackId"]))
            if tr:
                self.audio.set_volume(float(os_state.get("volume", 0.78)))
                try:
                    self.audio.play_track(tr)
                except Exception as exc:
                    self.show_hint(f"Playback failed: {exc}")

        self._sync_scene_state()

    def _on_audio_time_update(self, cur_time: float, dur: float) -> None:
        self.os_state_mgr.current_time = cur_time
        if dur > 0:
            self.os_state_mgr.duration = dur
        self._sync_scene_state()

    def _poll_audio(self) -> None:
        if self._closed:
            return
        self.audio.poll()
        self._poll_after_id = self.root.after(120, self._poll_audio)

    # ── Toast & Dock Actions ──────────────────────────────────────────────────────────────
    def show_hint(self, message: str) -> None:
        self.hint_label.configure(text=message)
        self.hint_label.place(relx=0.5, y=58, anchor="n")
        if self._hint_after_id is not None:
            try:
                self.root.after_cancel(self._hint_after_id)
            except Exception:
                pass
        self._hint_after_id = self.root.after(2600, self._hide_hint)

    def _hide_hint(self) -> None:
        self.hint_label.place_forget()
        self._hint_after_id = None

    def _toggle_upload_drawer(self) -> None:
        self.upload_open = not self.upload_open
        if self.upload_open:
            self.upload_toggle_btn.configure(text="× Close")
            self.drawer_outer.place(relx=1.0, x=-16, y=56, anchor="ne")
        else:
            self.upload_toggle_btn.configure(text="↑ Upload")
            self.drawer_outer.place_forget()

    def _toggle_dock(self) -> None:
        self.dock_collapsed = not self.dock_collapsed
        if self.dock_collapsed:
            self.dock_panel.place_forget()
            self.dock_collapse_btn.configure(text="⌃ Show Controls")
            self.dock_collapse_btn.place(relx=0.5, rely=1.0, y=-12, anchor="s")
        else:
            self.dock_panel.place(relx=0.5, rely=1.0, y=-12, anchor="s")
            self.dock_collapse_btn.configure(text="⌄ Hide Controls")
            self.dock_collapse_btn.place(relx=0.5, rely=1.0, y=-62, anchor="s")

    def _refresh_backdrop_tabs(self) -> None:
        for bid, btn in self.backdrop_btns.items():
            active = bid == self.active_backdrop
            btn.configure(
                bg="#DB2777" if active else "#FAF5F8",
                fg="#FFFFFF" if active else "#6D4D63",
                activebackground="#BE185D" if active else "#FDF2F8",
            )

    def _select_backdrop(self, backdrop_id: str) -> None:
        self.active_backdrop = backdrop_id
        self.settings.set("backdrop", backdrop_id)
        self.canvas_view.set_backdrop(backdrop_id)
        self._refresh_backdrop_tabs()

    def _zoom_in(self) -> None:
        pct = self.canvas_view.zoom_in()
        self.settings.set("zoom_percent", pct)

    def _zoom_out(self) -> None:
        pct = self.canvas_view.zoom_out()
        self.settings.set("zoom_percent", pct)

    def _set_zoom_label(self, pct: int) -> None:
        self.zoom_percent = pct
        self.zoom_label.configure(text=f"{pct}%")

    def _recenter(self) -> None:
        self.canvas_view.recenter()
        self.settings.set("zoom_percent", 100)

    def _toggle_auto_return(self) -> None:
        self.auto_return = not self.auto_return
        self.settings.set("auto_return", self.auto_return)
        self.canvas_view.set_auto_return(self.auto_return)
        self.autoreturn_btn.configure(
            text="Snap to Center" if self.auto_return else "Free 3D Inspect",
            fg="#DB2777" if self.auto_return else "#7C3AED",
        )

    # ── Music Search ──────────────────────────────────────────────────────────────────────
    def _on_search_var_change(self) -> None:
        q = self.search_var.get()
        if q:
            self.search_clear_btn.pack(side="left", padx=(2, 0))
        else:
            self.search_clear_btn.pack_forget()
        if self._search_after_id is not None:
            try:
                self.root.after_cancel(self._search_after_id)
            except Exception:
                pass
            self._search_after_id = None

        trimmed = q.strip()
        if len(trimmed) < 2:
            if not trimmed:
                self.search_results = []
                self._render_search_results()
            return
        self._search_after_id = self.root.after(420, self._trigger_search_now)

    def _clear_search(self) -> None:
        self.search_var.set("")
        self.search_results = []
        self.search_status_label.pack_forget()
        self.spotify_notice_frame.pack_forget()
        self._render_search_results()

    def _select_search_source(self, source: str) -> None:
        self.search_source = source
        self._refresh_search_tabs()
        if self.search_var.get().strip():
            self._trigger_search_now()

    def _refresh_search_tabs(self) -> None:
        for tid, btn in self.search_tab_btns.items():
            active = self.search_source == tid
            btn.configure(
                bg="#FFFFFF" if active else "#F5EDF3",
                fg="#831843" if active else "#7A5C71",
            )

    def _trigger_search_now(self) -> None:
        query = self.search_var.get().strip()
        if not query:
            return
        self._search_seq += 1
        seq = self._search_seq
        source = self.search_source
        self.is_searching = True
        self.search_btn.configure(text="...", state="disabled")
        self.search_status_label.pack_forget()
        self.spotify_notice_frame.pack_forget()
        self._render_search_results()

        def worker() -> None:
            try:
                payload = search_music(query, source)
                err = None
            except Exception as exc:
                payload = {"results": [], "spotifyConfigured": True}
                err = f"Search failed: {exc}"
            if not self._closed:
                self.root.after(0, lambda: self._on_search_complete(seq, payload, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_search_complete(self, seq: int, payload: dict[str, Any], error: Optional[str]) -> None:
        if seq != self._search_seq:
            return
        self.is_searching = False
        self.search_btn.configure(text="Search", state="normal")
        self.spotify_configured = bool(payload.get("spotifyConfigured", True))
        self.search_results = list(payload.get("results", []))

        if error:
            self.search_status_label.configure(text=error)
            self.search_status_label.pack(fill="x", pady=(0, 6))
        if self.search_source == "spotify" and not self.spotify_configured and self.search_var.get().strip():
            self.spotify_notice_frame.pack(fill="x", pady=(0, 6))
        self._render_search_results()

    def _render_search_results(self) -> None:
        for child in self.search_results_frame.winfo_children():
            child.destroy()

        if self.is_searching and not self.search_results:
            self.search_results_frame.pack(fill="x", pady=(4, 0))
            tk.Label(
                self.search_results_frame,
                text="Searching tracks...",
                bg="#FFFFFF",
                fg="#7A5C71",
                font=self.font_small,
                pady=12,
            ).pack()
            return

        if not self.search_results:
            self.search_results_frame.pack_forget()
            return

        self.search_results_frame.pack(fill="x", pady=(4, 0))
        for item in self.search_results[:12]:
            item_id = str(item.get("id", ""))
            row = tk.Frame(
                self.search_results_frame,
                bg="#FAF8FB",
                highlightbackground="#F0E2EC",
                highlightthickness=1,
                padx=6,
                pady=6,
            )
            row.pack(fill="x", pady=2)

            thumb_lbl = tk.Label(row, text="♫", bg="#EFE4EC", fg="#9D7A91", width=4, height=2)
            thumb_lbl.pack(side="left")
            cover_url = str(item.get("cover_url") or "")
            if cover_url in self.search_thumbs:
                thumb_lbl.configure(image=self.search_thumbs[cover_url], text="", width=36, height=36)
            elif cover_url:
                self._fetch_search_thumb(cover_url, thumb_lbl)

            info = tk.Frame(row, bg="#FAF8FB")
            info.pack(side="left", fill="both", expand=True, padx=8)
            tk.Label(
                info,
                text=str(item.get("song_name", ""))[:32],
                bg="#FAF8FB",
                fg="#2D1B28",
                font=self.font_small_bold,
                anchor="w",
            ).pack(fill="x")

            sub_row = tk.Frame(info, bg="#FAF8FB")
            sub_row.pack(fill="x", pady=(2, 0))
            b_bg, b_fg = _source_badge_colors(str(item.get("source", "")))
            tk.Label(
                sub_row,
                text=str(item.get("source_label", "")),
                bg=b_bg,
                fg=b_fg,
                font=self.font_xxs_bold,
                padx=4,
                pady=1,
            ).pack(side="left")
            dur = float(item.get("duration_sec", 0.0) or 0.0)
            artist_txt = str(item.get("artist_name", ""))[:20]
            if dur > 0:
                artist_txt += f" · {_format_duration(dur)}"
            tk.Label(sub_row, text=artist_txt, bg="#FAF8FB", fg="#7A5C71", font=self.font_xs).pack(side="left", padx=(4, 0))

            is_adding = self.importing_id == item_id
            is_added = bool(self.added_ids.get(item_id))
            btn_text = "Adding" if is_adding else ("✓ Added" if is_added else "+ Add")
            btn_bg = "#DCFCE7" if is_added else "#DB2777"
            btn_fg = "#15803D" if is_added else "#FFFFFF"
            btn = tk.Button(
                row,
                text=btn_text,
                command=lambda it=item: self._add_search_result(it),
                bg=btn_bg,
                fg=btn_fg,
                activebackground="#BE185D",
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=self.font_xs_bold,
                padx=8,
                pady=4,
                cursor="hand2",
                state="disabled" if (self.importing_id is not None) else "normal",
            )
            btn.pack(side="right")

    def _is_inside_drawer(self, widget: Any) -> bool:
        if self._closed or not self.upload_open or widget is None:
            return False
        cur = widget
        while cur is not None:
            if cur == self.drawer_outer:
                return True
            cur = getattr(cur, "master", None)
        return False

    def _on_global_scroll_windows(self, event: tk.Event) -> None:
        if self._is_inside_drawer(event.widget):
            step = -1 if event.delta > 0 else 1
            self.drawer_scroll_canvas.yview_scroll(step * 2, "units")

    def _on_global_scroll_linux(self, event: tk.Event) -> None:
        if self._is_inside_drawer(event.widget):
            step = -2 if event.num == 4 else 2
            self.drawer_scroll_canvas.yview_scroll(step, "units")

    def _fetch_search_thumb(self, url: str, target_label: tk.Label) -> None:
        def worker() -> None:
            try:
                req = Request(url, headers={"User-Agent": USER_AGENT})
                with urlopen(req, timeout=6.0) as resp:
                    raw = resp.read()
                pil_img = Image.open(io.BytesIO(raw)).convert("RGB").resize((36, 36), Image.Resampling.BILINEAR)
                if not self._closed:
                    self.root.after(0, lambda: self._apply_search_thumb(url, pil_img, target_label))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _apply_search_thumb(self, url: str, pil_img: Image.Image, target_label: tk.Label) -> None:
        if not target_label.winfo_exists():
            return
        photo = ImageTk.PhotoImage(pil_img)
        self.search_thumbs[url] = photo
        target_label.configure(image=photo, text="", width=36, height=36)

    def _add_search_result(self, item: dict[str, Any]) -> None:
        if self.importing_id:
            return
        # Auto-fill upload form fields immediately
        self.song_name_var.set(str(item.get("song_name", "")))
        self.artist_name_var.set(str(item.get("artist_name", "")))
        self.importing_id = str(item.get("id", ""))
        self.search_status_label.pack_forget()
        self._render_search_results()

        def worker() -> None:
            try:
                resolved = resolve_and_download_track(item)
                record = self.library.import_resolved_track(resolved)
                self.os_state_mgr.on_tracks_changed(newly_added_id=record.id)
                err = None
                audio_kind = resolved.get("audio_kind", "full")
            except Exception as exc:
                record = None
                audio_kind = "full"
                err = str(exc) or "Failed to import selected track"
            if not self._closed:
                self.root.after(0, lambda: self._on_import_complete(item, record, audio_kind, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_import_complete(
        self,
        item: dict[str, Any],
        record: Any,
        audio_kind: str,
        error: Optional[str],
    ) -> None:
        item_id = str(item.get("id", ""))
        self.importing_id = None
        if error or record is None:
            self.search_status_label.configure(text=error or "Import failed")
            self.search_status_label.pack(fill="x", pady=(0, 6))
        else:
            self.added_ids[item_id] = True
            if record.cover_path:
                self._show_cover_preview(record.cover_path)
            self._sync_scene_state()
            self._render_library_list()
            kind_label = " (30s preview)" if audio_kind == "preview" else ""
            self.show_hint(f'Added "{record.song_name}"{kind_label} · Use Click Wheel to play')
        self._render_search_results()

    # ── Local Upload & Library ────────────────────────────────────────────────────────────
    def _choose_audio_file(self) -> None:
        path = filedialog.askopenfilename(title="Select Audio Track", filetypes=AUDIO_FILE_TYPES)
        if not path:
            return
        self.selected_audio_path = path
        p = Path(path)
        mb = p.stat().st_size / (1024 * 1024)
        self.audio_drop_title.configure(text=p.name[:34])
        self.audio_drop_sub.configure(text=f"{mb:.2f} MB · Click to replace")
        self.audio_drop_btn.configure(highlightbackground="#F472B6", bg="#FFF8FB")
        self.audio_drop_title.configure(bg="#FFF8FB")
        self.audio_drop_sub.configure(bg="#FFF8FB")

        if not self.song_name_var.get().strip():
            self.song_name_var.set(p.stem.replace("_", " ").replace("-", " ").strip())

        self.upload_error_label.pack_forget()
        self.upload_submit_btn.configure(state="normal", bg="#DB2777")

    def _choose_cover_file(self) -> None:
        path = filedialog.askopenfilename(title="Select Cover Art", filetypes=IMAGE_FILE_TYPES)
        if not path:
            return
        self.selected_cover_path = path
        self._show_cover_preview(path)

    def _show_cover_preview(self, path: str) -> None:
        try:
            img = Image.open(path).convert("RGB").resize((82, 82), Image.Resampling.BILINEAR)
            self.cover_preview_photo = ImageTk.PhotoImage(img)
            self.cover_preview_label.configure(image=self.cover_preview_photo, text="")
        except Exception:
            pass

    def _submit_local_upload(self) -> None:
        if not self.selected_audio_path or self.is_submitting:
            return
        self.is_submitting = True
        self.upload_submit_btn.configure(text="Importing to addrianpod...", state="disabled")
        self.upload_error_label.pack_forget()

        audio_path = self.selected_audio_path
        cover_path = self.selected_cover_path
        song = self.song_name_var.get()
        artist = self.artist_name_var.get()

        def worker() -> None:
            try:
                rec = self.library.import_local_file(
                    audio_path=audio_path,
                    cover_path=cover_path,
                    song_name=song,
                    artist_name=artist,
                )
                self.os_state_mgr.on_tracks_changed(newly_added_id=rec.id)
                err = None
            except Exception as exc:
                rec = None
                err = f"Upload failed: {exc}"
            if not self._closed:
                self.root.after(0, lambda: self._on_upload_complete(rec, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_upload_complete(self, record: Any, error: Optional[str]) -> None:
        self.is_submitting = False
        if error or record is None:
            self.upload_error_label.configure(text=error or "Upload failed")
            self.upload_error_label.pack(fill="x", pady=(6, 0))
            self.upload_submit_btn.configure(text="Add to addrianpod", state="normal", bg="#DB2777")
            return

        # Reset form
        self.selected_audio_path = None
        self.selected_cover_path = None
        self.cover_preview_photo = None
        self.cover_preview_label.configure(image="", text="+\nCover art")
        self.song_name_var.set("")
        self.artist_name_var.set("")
        self.audio_drop_title.configure(text="♫ Choose audio file", bg="#FAF8FB")
        self.audio_drop_sub.configure(text="Click to browse lossless / hi-res tracks", bg="#FAF8FB")
        self.audio_drop_btn.configure(highlightbackground="#DFC8D8", bg="#FAF8FB")
        self.upload_submit_btn.configure(text="Add to addrianpod", state="disabled", bg="#F3C6DA")

        self._sync_scene_state()
        self._render_library_list()
        self.show_hint(f'Added "{record.song_name}" · Use Click Wheel to play')

    def _render_library_list(self) -> None:
        for child in self.library_list_frame.winfo_children():
            child.destroy()

        tracks = self.library.list_tracks()
        if not tracks:
            self.library_section.pack_forget()
            return

        self.library_section.pack(fill="x")
        self.library_count_label.configure(text=f"{len(tracks)} tracks")

        for tr in tracks:
            row = tk.Frame(self.library_list_frame, bg="#FAF8FB", padx=8, pady=5)
            row.pack(fill="x", pady=2)

            info = tk.Frame(row, bg="#FAF8FB")
            info.pack(side="left", fill="both", expand=True)
            tk.Label(
                info,
                text=tr.song_name[:30],
                bg="#FAF8FB",
                fg="#2D1B28",
                font=self.font_small_bold,
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                info,
                text=f"{tr.artist_name[:22]} · {tr.format_label}",
                bg="#FAF8FB",
                fg="#7A5C71",
                font=self.font_xs,
                anchor="w",
            ).pack(fill="x")

            tk.Button(
                row,
                text="✕",
                command=lambda tid=tr.id: self._delete_track(tid),
                bg="#FAF8FB",
                fg="#9D7A91",
                activebackground="#FCE7F3",
                activeforeground="#BE123C",
                relief="flat",
                bd=0,
                font=self.font_small_bold,
                padx=6,
                cursor="hand2",
            ).pack(side="right")

    def _delete_track(self, track_id: str) -> None:
        if self.os_state_mgr.current_track_id == track_id:
            self.audio.stop()
        self.audio.clear_track_cache(track_id)
        self.library.delete_track(track_id)
        self.os_state_mgr.on_tracks_changed()
        self._sync_scene_state()
        self._render_library_list()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for attr in ("_poll_after_id", "_search_after_id", "_hint_after_id"):
            tid = getattr(self, attr, None)
            if tid is not None:
                try:
                    self.root.after_cancel(tid)
                except Exception:
                    pass
                setattr(self, attr, None)
        self.canvas_view.dispose()
        self.audio.dispose()
        self.root.destroy()
