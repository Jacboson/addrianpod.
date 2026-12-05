"""Pure-Python browser application controller, DOM UI, and iPod OS state sync for addrianpod."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import html
import json
import math
import random
import re
from typing import Any, Optional
import js
from pyodide.ffi import create_proxy

from python_client.audio_engine import HighResAudioEngine, probe_audio_duration
from python_client.icons import svg_icon
from python_client.interop import js_obj, perf_now
from python_client.ipod_scene import IPodSceneController
from python_client.offline_cache import (
    cache_track_blobs,
    cache_tracks_snapshot,
    load_offline_snapshot,
    remove_cached_track,
)


INITIAL_OS_STATE: dict[str, Any] = {
    "screen": "main",
    "menuIndex": 0,
    "songsIndex": 0,
    "settingsIndex": 0,
    "mainMenuItems": ["Now Playing", "Songs", "Shuffle Songs", "Settings", "About"],
    "settingsItems": [
        {"id": "clicker", "label": "Clicker Sound", "value": "On"},
        {"id": "theme", "label": "LCD Glow", "value": "Sakura"},
        {"id": "shuffle", "label": "Shuffle", "value": "Off"},
        {"id": "repeat", "label": "Repeat", "value": "All"},
    ],
    "currentTrackId": None,
    "currentTrack": None,
    "trackCount": 0,
    "totalBytes": 0,
    "isPlaying": False,
    "currentTime": 0.0,
    "duration": 0.0,
    "wheelMode": "volume",
    "volume": 0.78,
    "clickerSound": True,
    "backlightTheme": "sakura",
    "shuffle": False,
    "repeat": "all",
}

BACKLIGHT_THEMES = ("sakura", "lavender", "sky")
REPEAT_MODES = ("off", "all", "one")

BACKDROP_OPTIONS = (
    ("skate", "Skatepark"),
    ("band", "Band Stage"),
    ("lounge", "Y2K Lounge"),
)

SEARCH_TABS = (
    ("all", "All"),
    ("youtube", "YouTube"),
    ("spotify", "Spotify"),
    ("catalog", "Catalog"),
)

ACCEPTED_AUDIO = (
    ".flac,.wav,.wave,.aiff,.aif,.aifc,.m4a,.alac,.aac,.ogg,.oga,.opus,.mp3,.webm,audio/*"
)
ACCEPTED_IMAGE = "image/png,image/jpeg,image/webp,image/gif"


def format_duration(sec: float) -> str:
    if not math.isfinite(sec) or sec <= 0:
        return "--:--"
    total = round(sec)
    mins = total // 60
    rem = total % 60
    return f"{mins}:{rem:02d}"


def source_badge_class(source: str) -> str:
    if source == "youtube":
        return "bg-[#FEE2E2] text-[#B91C1C]"
    if source == "spotify":
        return "bg-[#DCFCE7] text-[#15803D]"
    if source == "soundcloud":
        return "bg-[#FFEDD5] text-[#C2410C]"
    if source == "apple":
        return "bg-[#FCE7F3] text-[#BE185D]"
    return "bg-[#EDE9FE] text-[#6D28D9]"


def reduce_wheel_optimistic(
    prev: dict[str, Any],
    track_list: list[dict[str, Any]],
    action: str,
    delta: int = 0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    nxt = deepcopy(prev)
    effect: dict[str, Any] = {"type": "none", "click": bool(prev.get("clickerSound", True))}

    cur_id = prev.get("currentTrackId")
    current_idx = next((i for i, t in enumerate(track_list) if t.get("id") == cur_id), -1)

    def pick_next_track(direction: int, auto_advance: bool = False) -> Optional[dict[str, Any]]:
        if not track_list:
            nxt["currentTrackId"] = None
            nxt["currentTrack"] = None
            nxt["isPlaying"] = False
            return None
        if auto_advance and prev.get("repeat") == "one" and current_idx != -1:
            nxt["currentTime"] = 0.0
            nxt["isPlaying"] = True
            return track_list[current_idx]

        target_idx = 0
        if prev.get("shuffle") and len(track_list) > 1:
            candidates = [i for i in range(len(track_list)) if i != current_idx]
            target_idx = random.choice(candidates)
        elif current_idx != -1:
            target_idx = current_idx + direction
            if target_idx >= len(track_list):
                if auto_advance and prev.get("repeat") == "off":
                    nxt["isPlaying"] = False
                    nxt["currentTime"] = 0.0
                    return None
                target_idx = 0
            elif target_idx < 0:
                target_idx = len(track_list) - 1

        chosen = track_list[target_idx]
        nxt["currentTrackId"] = chosen["id"]
        nxt["currentTrack"] = chosen
        nxt["songsIndex"] = target_idx
        nxt["currentTime"] = 0.0
        nxt["duration"] = float(chosen.get("duration", 0.0) or 0.0)
        nxt["isPlaying"] = True
        return chosen

    if action == "MENU":
        if prev.get("screen") != "main":
            nxt["screen"] = "main"
        effect = {"type": "menu_back", "click": bool(prev.get("clickerSound", True))}

    elif action == "PLAY_PAUSE":
        if not track_list:
            nxt["screen"] = "songs"
            nxt["isPlaying"] = False
        elif not cur_id or current_idx == -1:
            target = track_list[min(int(prev.get("songsIndex", 0)), len(track_list) - 1)]
            nxt["currentTrackId"] = target["id"]
            nxt["currentTrack"] = target
            nxt["duration"] = float(target.get("duration", 0.0) or 0.0)
            nxt["currentTime"] = 0.0
            nxt["isPlaying"] = True
            effect = {"type": "play_track", "trackId": target["id"], "click": bool(prev.get("clickerSound", True))}
        else:
            nxt["isPlaying"] = not bool(prev.get("isPlaying", False))
            effect = {
                "type": "toggle_play",
                "isPlaying": nxt["isPlaying"],
                "trackId": cur_id,
                "click": bool(prev.get("clickerSound", True)),
            }

    elif action == "NEXT":
        if prev.get("screen") == "nowPlaying" and cur_id:
            target_time = float(prev.get("currentTime", 0.0) or 0.0) + 5.0
            dur = float(prev.get("duration", 0.0) or 0.0)
            if dur > 0:
                target_time = min(dur, target_time)
            nxt["currentTime"] = round(target_time, 2)
            effect = {"type": "seek_to", "time": nxt["currentTime"], "click": bool(prev.get("clickerSound", True))}
        else:
            chosen = pick_next_track(1)
            if chosen:
                effect = {"type": "play_track", "trackId": chosen["id"], "click": bool(prev.get("clickerSound", True))}

    elif action == "PREV":
        cur_t = float(prev.get("currentTime", 0.0) or 0.0)
        if prev.get("screen") == "nowPlaying" and cur_id:
            nxt["currentTime"] = round(max(0.0, cur_t - 5.0), 2)
            effect = {"type": "seek_to", "time": nxt["currentTime"], "click": bool(prev.get("clickerSound", True))}
        elif cur_id and cur_t > 3.0:
            nxt["currentTime"] = 0.0
            effect = {"type": "seek_to", "time": 0.0, "click": bool(prev.get("clickerSound", True))}
        else:
            chosen = pick_next_track(-1)
            if chosen:
                effect = {"type": "play_track", "trackId": chosen["id"], "click": bool(prev.get("clickerSound", True))}

    elif action == "SELECT":
        screen = prev.get("screen")
        if screen == "main":
            items = prev.get("mainMenuItems", [])
            item = items[int(prev.get("menuIndex", 0))]
            if item == "Now Playing":
                nxt["screen"] = "nowPlaying"
            elif item == "Songs":
                nxt["screen"] = "songs"
            elif item == "Shuffle Songs":
                if track_list:
                    nxt["shuffle"] = True
                    chosen = random.choice(track_list)
                    nxt["currentTrackId"] = chosen["id"]
                    nxt["currentTrack"] = chosen
                    nxt["currentTime"] = 0.0
                    nxt["duration"] = float(chosen.get("duration", 0.0) or 0.0)
                    nxt["isPlaying"] = True
                    nxt["screen"] = "nowPlaying"
                    effect = {"type": "play_track", "trackId": chosen["id"], "click": bool(prev.get("clickerSound", True))}
                else:
                    nxt["screen"] = "songs"
            elif item == "Settings":
                nxt["screen"] = "settings"
            elif item == "About":
                nxt["screen"] = "about"

        elif screen == "songs":
            if track_list:
                idx = max(0, min(int(prev.get("songsIndex", 0)), len(track_list) - 1))
                chosen = track_list[idx]
                nxt["currentTrackId"] = chosen["id"]
                nxt["currentTrack"] = chosen
                nxt["currentTime"] = 0.0
                nxt["duration"] = float(chosen.get("duration", 0.0) or 0.0)
                nxt["isPlaying"] = True
                nxt["screen"] = "nowPlaying"
                effect = {"type": "play_track", "trackId": chosen["id"], "click": bool(prev.get("clickerSound", True))}

        elif screen == "nowPlaying":
            nxt["wheelMode"] = "scrub" if prev.get("wheelMode") == "volume" else "volume"

        elif screen == "settings":
            s_idx = int(prev.get("settingsIndex", 0))
            selected = nxt["settingsItems"][s_idx]
            sid = selected.get("id")
            if sid == "clicker":
                nxt["clickerSound"] = not bool(prev.get("clickerSound", True))
                selected["value"] = "On" if nxt["clickerSound"] else "Off"
                effect["click"] = nxt["clickerSound"]
            elif sid == "theme":
                cur_theme = prev.get("backlightTheme", "sakura")
                idx = BACKLIGHT_THEMES.index(cur_theme) if cur_theme in BACKLIGHT_THEMES else 0
                nxt["backlightTheme"] = BACKLIGHT_THEMES[(idx + 1) % len(BACKLIGHT_THEMES)]
                selected["value"] = nxt["backlightTheme"].title()
            elif sid == "shuffle":
                nxt["shuffle"] = not bool(prev.get("shuffle", False))
                selected["value"] = "On" if nxt["shuffle"] else "Off"
            elif sid == "repeat":
                cur_rep = prev.get("repeat", "all")
                idx = REPEAT_MODES.index(cur_rep) if cur_rep in REPEAT_MODES else 0
                nxt["repeat"] = REPEAT_MODES[(idx + 1) % len(REPEAT_MODES)]
                selected["value"] = nxt["repeat"].title()

        elif screen == "about":
            nxt["screen"] = "main"

    elif action == "WHEEL_SCROLL":
        step = 1 if delta >= 0 else -1
        screen = prev.get("screen")
        if screen == "main":
            count = len(prev.get("mainMenuItems", []))
            nxt["menuIndex"] = max(0, min(count - 1, int(prev.get("menuIndex", 0)) + step))
        elif screen == "songs" and track_list:
            nxt["songsIndex"] = max(0, min(len(track_list) - 1, int(prev.get("songsIndex", 0)) + step))
        elif screen == "settings":
            count = len(prev.get("settingsItems", []))
            nxt["settingsIndex"] = max(0, min(count - 1, int(prev.get("settingsIndex", 0)) + step))
        elif screen == "nowPlaying":
            if prev.get("wheelMode") == "volume":
                vol = round(max(0.0, min(1.0, float(prev.get("volume", 0.78)) + step * 0.04)), 2)
                nxt["volume"] = vol
                effect = {"type": "set_volume", "volume": vol, "click": bool(prev.get("clickerSound", True))}
            else:
                dur = float(prev.get("duration", 0.0) or 0.0)
                if dur > 0:
                    seek_step = max(2.0, dur * 0.025)
                    cur_t = float(prev.get("currentTime", 0.0) or 0.0)
                    nxt["currentTime"] = round(max(0.0, min(dur, cur_t + step * seek_step)), 2)
                    effect = {"type": "seek_to", "time": nxt["currentTime"], "click": bool(prev.get("clickerSound", True))}

    elif action == "TRACK_ENDED":
        chosen = pick_next_track(1, auto_advance=True)
        if chosen:
            effect = {"type": "play_track", "trackId": chosen["id"], "click": False}
        else:
            effect = {"type": "stop", "click": False}

    return nxt, effect


class AddrianPodApp:
    """Full Python frontend application mounted into #root."""

    def __init__(self) -> None:
        self.os_state: dict[str, Any] = deepcopy(INITIAL_OS_STATE)
        self.tracks: list[dict[str, Any]] = []
        self.upload_open = False
        self.dock_collapsed = False
        self.auto_return = True
        self.active_backdrop = "skate"
        self.zoom_percent = 100
        self.webgl_lost = False

        # Upload drawer state
        self.audio_file: Optional[Any] = None
        self.cover_file: Optional[Any] = None
        self.cover_preview: Optional[str] = None
        self.cover_object_url: Optional[str] = None
        self.song_name = ""
        self.artist_name = ""
        self.drag_target: Optional[str] = None
        self.is_submitting = False
        self.upload_error: Optional[str] = None

        # Search state
        self.search_query = ""
        self.search_source = "all"
        self.search_results: list[dict[str, Any]] = []
        self.is_searching = False
        self.search_error: Optional[str] = None
        self.spotify_configured = True
        self.importing_id: Optional[str] = None
        self.added_ids: dict[str, bool] = {}
        self._search_timer_id: Optional[int] = None
        self._search_abort: Optional[Any] = None

        # PWA state
        self.deferred_prompt: Optional[Any] = None
        self.is_installed = bool(
            js.window.matchMedia("(display-mode: standalone)").matches
            or getattr(js.window.navigator, "standalone", False) is True
        )
        ua = str(js.window.navigator.userAgent or "").lower()
        self.is_ios = bool(re.search(r"iphone|ipad|ipod", ua))
        self.show_ios_guide = False
        self.is_online = bool(getattr(js.navigator, "onLine", True))

        # Sync / timers
        self._hint_timer_id: Optional[int] = None
        self._last_sync_ms = 0.0
        self._pending_wheel_count = 0
        self._sync_queue: list[tuple[str, int, float, float]] = []
        self._sync_worker_running = False

        self._proxies: list[Any] = []
        self._hint_hide_proxy = create_proxy(self._hide_hint)
        self._debounced_search_proxy = create_proxy(self._fire_debounced_search)
        self.audio = HighResAudioEngine()
        self.audio.on_time_update = self._on_audio_time_update
        self.audio.on_ended = lambda: self.send_wheel_action("TRACK_ENDED", 0)
        self.audio.on_error = self.show_hint

        self.scene: Optional[IPodSceneController] = None
        self._mount_shell_dom()
        self._bind_global_events()
        self._init_scene()
        asyncio.ensure_future(self._load_initial_state())

    def _keep_proxy(self, fn: Any) -> Any:
        p = create_proxy(fn)
        self._proxies.append(p)
        return p

    def _mount_shell_dom(self) -> None:
        doc = js.document
        root = doc.getElementById("root")
        root.innerHTML = f"""
        <main class="relative h-screen w-screen overflow-hidden bg-[#1B1320] select-none">
          <header class="pointer-events-none fixed top-4 left-4 z-20 flex items-center rounded-xl border border-[#EBD8E5] bg-[rgba(255,255,255,0.92)] px-3.5 py-1.5 shadow-sm">
            <h1 class="font-pixel text-sm tracking-tight text-[#831843] whitespace-nowrap shrink-0">addrianpod</h1>
          </header>

          <div id="canvas-mount" class="h-full w-full"></div>

          <div id="webgl-lost-modal" class="fixed inset-0 z-10 flex items-center justify-center p-6" style="display:none">
            <div class="max-w-sm rounded-2xl border border-[#EBD8E5] bg-white p-6 text-center shadow-sm">
              <p class="font-pixel text-sm text-[#831843]">3D Viewport Paused</p>
              <p class="mt-2 text-xs text-[#7A5C71]">WebGL context was interrupted. Reload the page to restore your 3D addrianpod.</p>
            </div>
          </div>

          <div id="wheel-hint-banner" class="pointer-events-none fixed top-16 left-1/2 z-20 -translate-x-1/2 rounded-xl border border-[#FBCFE8] bg-white px-4 py-1.5 text-xs font-medium text-[#831843] shadow-sm" style="display:none"></div>

          <!-- Top-Right Upload Corner -->
          <div class="fixed top-4 right-4 z-30 flex flex-col items-end">
            <button id="upload-toggle-btn" type="button" class="flex items-center gap-2 rounded-xl border border-[#EBD8E5] bg-white px-4 py-2 text-sm font-semibold text-[#2D1B28] shadow-sm transition-colors hover:border-[#F472B6] hover:bg-[#FFF5F9] whitespace-nowrap shrink-0 cursor-pointer">
              {svg_icon("upload", "h-4 w-4 text-[#DB2777]")}<span>Upload</span>
            </button>

            <div id="upload-drawer" class="mt-3 max-h-[calc(100vh-5.5rem)] w-[368px] max-w-[calc(100vw-2rem)] overflow-y-auto rounded-2xl border border-[#EBD8E5] bg-[rgba(255,255,255,0.96)] p-4 shadow-lg" style="display:none">
              <!-- Search Music -->
              <div class="space-y-2.5">
                <div class="flex items-baseline justify-between">
                  <h2 class="text-sm font-semibold text-[#2D1B28]">Search Music</h2>
                  <span class="text-[11px] text-[#7A5C71]">YouTube · Spotify · Catalog</span>
                </div>

                <div class="flex items-center gap-1.5">
                  <div class="relative flex-1">
                    {svg_icon("search", "pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-[#9D7A91]")}
                    <input id="search-query-input" type="text" placeholder="Search song or artist..." class="w-full rounded-xl border border-[#EBD8E5] bg-[#FAF8FB] py-1.5 pr-7 pl-8 text-xs text-[#2D1B28] outline-none focus:border-[#DB2777] focus:bg-white" />
                    <button id="search-clear-btn" type="button" aria-label="Clear search" class="absolute top-1/2 right-2 -translate-y-1/2 text-[#9D7A91] hover:text-[#2D1B28] cursor-pointer" style="display:none">
                      {svg_icon("x", "h-3.5 w-3.5")}
                    </button>
                  </div>
                  <button id="search-submit-btn" type="button" class="rounded-xl border border-[#EBD8E5] bg-white px-3 py-1.5 text-xs font-semibold text-[#831843] transition-colors hover:border-[#F472B6] hover:bg-[#FFF5F9] disabled:opacity-50 cursor-pointer shrink-0">Search</button>
                </div>

                <div id="search-tabs" class="grid grid-cols-4 gap-1 rounded-xl bg-[#F5EDF3] p-1"></div>
                <p id="search-error-box" class="rounded-lg bg-[#FFF1F2] px-2.5 py-1.5 text-[11px] font-medium text-[#BE123C]" style="display:none"></p>
                <div id="spotify-notice-box" class="rounded-xl border border-[#FBCFE8] bg-[#FFF8FB] px-3 py-2 text-[11px] text-[#7A5C71]" style="display:none">
                  <p>Direct Spotify API search requires <span class="font-semibold text-[#2D1B28]">SPOTIFY_CLIENT_ID</span> &amp; <span class="font-semibold text-[#2D1B28]">SPOTIFY_CLIENT_SECRET</span> on the server.</p>
                  <button id="spotify-fallback-btn" type="button" class="mt-1 font-semibold text-[#DB2777] hover:underline cursor-pointer">Show YouTube &amp; Streaming Catalog results instead</button>
                </div>
                <div id="search-results-list" class="max-h-52 space-y-1.5 overflow-y-auto pr-1" style="display:none"></div>
              </div>

              <div class="my-3.5 flex items-center gap-2">
                <div class="h-px flex-1 bg-[#F0E2EC]"></div>
                <span class="text-[10px] font-semibold uppercase tracking-wider text-[#9D7A91]">Or upload local file</span>
                <div class="h-px flex-1 bg-[#F0E2EC]"></div>
              </div>

              <!-- Local Upload Form -->
              <form id="upload-form" class="space-y-3">
                <div class="flex items-baseline justify-between">
                  <h3 class="text-xs font-semibold text-[#2D1B28]">Song &amp; Cover</h3>
                  <span class="text-[11px] text-[#7A5C71]">FLAC · WAV · ALAC · MP3</span>
                </div>

                <div id="audio-dropzone" class="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-[#DFC8D8] bg-[#FAF8FB] hover:border-[#F472B6] px-3 py-3 text-center transition-colors">
                  <input id="audio-file-input" type="file" accept="{ACCEPTED_AUDIO}" class="hidden" />
                  {svg_icon("music", "h-4 w-4 text-[#DB2777]")}
                  <p id="audio-drop-title" class="mt-1 max-w-full truncate text-xs font-semibold text-[#2D1B28]">Drag &amp; drop audio file</p>
                  <p id="audio-drop-sub" class="mt-0.5 text-[11px] text-[#7A5C71]">or click to browse lossless / hi-res tracks</p>
                </div>

                <div class="flex items-stretch gap-3">
                  <div id="cover-dropzone" class="relative flex h-24 w-24 shrink-0 cursor-pointer flex-col items-center justify-center overflow-hidden rounded-xl border border-dashed border-[#DFC8D8] bg-[#FAF8FB] hover:border-[#F472B6] text-center transition-colors">
                    <input id="cover-file-input" type="file" accept="{ACCEPTED_IMAGE}" class="hidden" />
                    <div id="cover-placeholder" class="flex flex-col items-center justify-center">
                      {svg_icon("image_plus", "h-5 w-5 text-[#DB2777]")}
                      <span class="mt-1 px-1 text-[10px] font-medium leading-tight text-[#7A5C71]">Drop cover art</span>
                    </div>
                    <img id="cover-preview-img" alt="Cover art preview" referrerpolicy="no-referrer" class="h-full w-full object-cover" style="display:none" />
                  </div>

                  <div class="flex min-w-0 flex-1 flex-col justify-between gap-2">
                    <div>
                      <label for="song-name-input" class="block text-[11px] font-medium text-[#7A5C71]">Song name</label>
                      <input id="song-name-input" type="text" placeholder="Track title" class="mt-0.5 w-full rounded-lg border border-[#EBD8E5] bg-white px-2.5 py-1.5 text-xs text-[#2D1B28] outline-none focus:border-[#DB2777]" />
                    </div>
                    <div>
                      <label for="artist-name-input" class="block text-[11px] font-medium text-[#7A5C71]">Artist name</label>
                      <input id="artist-name-input" type="text" placeholder="Artist" class="mt-0.5 w-full rounded-lg border border-[#EBD8E5] bg-white px-2.5 py-1.5 text-xs text-[#2D1B28] outline-none focus:border-[#DB2777]" />
                    </div>
                  </div>
                </div>

                <p id="upload-error-box" class="rounded-lg bg-[#FFF1F2] px-2.5 py-1.5 text-xs font-medium text-[#BE123C]" style="display:none"></p>

                <button id="upload-submit-btn" type="submit" disabled class="w-full rounded-xl bg-[#DB2777] py-2 text-xs font-semibold text-white transition-colors hover:bg-[#BE185D] disabled:cursor-not-allowed disabled:bg-[#F3C6DA] cursor-pointer">
                  Add to addrianpod
                </button>
              </form>

              <div id="library-section" class="mt-4 border-t border-[#F3E6EF] pt-3" style="display:none">
                <div class="mb-2 flex items-center justify-between text-[11px] font-medium text-[#7A5C71]">
                  <span>Library</span>
                  <span id="library-count-label" class="font-mono-tabular">0 tracks</span>
                </div>
                <div id="library-tracks-list" class="max-h-32 space-y-1.5 overflow-y-auto pr-1"></div>
              </div>
            </div>
          </div>

          <!-- Collapsible Bottom Control Dock -->
          <div class="fixed bottom-4 left-1/2 z-20 flex -translate-x-1/2 flex-col items-center">
            <button id="dock-collapse-btn" type="button" class="mb-1.5 flex items-center gap-1 rounded-lg border border-[#EBD8E5] bg-[rgba(255,255,255,0.92)] px-2.5 py-1 text-[11px] font-medium text-[#7A5C71] shadow-xs transition-colors hover:text-[#2D1B28] whitespace-nowrap shrink-0 cursor-pointer">
              {svg_icon("chevron_down", "h-3.5 w-3.5")}<span>Hide Controls</span>
            </button>

            <div id="dock-panel" class="flex flex-wrap items-center justify-center gap-2 rounded-2xl border border-[#EBD8E5] bg-[rgba(255,255,255,0.94)] px-3.5 py-2 shadow-sm max-w-[94vw]">
              <div id="backdrop-tabs" class="flex items-center gap-1 rounded-lg bg-[#FAF5F8] p-1"></div>

              <div class="flex items-center gap-1 rounded-lg bg-[#FAF5F8] p-1">
                <button id="zoom-out-btn" type="button" aria-label="Zoom out (-)" title="Zoom out (-)" class="flex h-6 w-6 items-center justify-center rounded-md text-[#2D1B28] transition-colors hover:bg-[#FCE7F3] cursor-pointer">
                  {svg_icon("minus", "h-3.5 w-3.5 text-[#DB2777]")}
                </button>
                <span id="zoom-percent-label" class="font-mono-tabular w-10 text-center text-[11px] font-semibold text-[#2D1B28]">100%</span>
                <button id="zoom-in-btn" type="button" aria-label="Zoom in (+)" title="Zoom in (+)" class="flex h-6 w-6 items-center justify-center rounded-md text-[#2D1B28] transition-colors hover:bg-[#FCE7F3] cursor-pointer">
                  {svg_icon("plus", "h-3.5 w-3.5 text-[#DB2777]")}
                </button>
              </div>

              <button id="recenter-btn" type="button" class="flex items-center gap-1.5 rounded-lg bg-[#FAF5F8] px-3 py-1.5 text-xs font-medium text-[#2D1B28] transition-colors hover:bg-[#FDF2F8] whitespace-nowrap shrink-0 cursor-pointer">
                {svg_icon("rotate_ccw", "h-3.5 w-3.5 text-[#DB2777]")}<span>Recenter</span>
              </button>

              <button id="autoreturn-btn" type="button" class="flex items-center gap-1.5 rounded-lg bg-[#FAF5F8] px-3 py-1.5 text-xs font-medium text-[#2D1B28] transition-colors hover:bg-[#FDF2F8] whitespace-nowrap shrink-0 cursor-pointer">
                {svg_icon("lock", "h-3.5 w-3.5 text-[#DB2777]")}<span>Snap to Center</span>
              </button>

              <span id="pwa-install-slot"></span>
            </div>
          </div>

          <!-- iOS Install Modal -->
          <div id="ios-guide-modal" class="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4" style="display:none">
            <div class="w-full max-w-sm rounded-2xl border border-[#EBD8E5] bg-white p-6 shadow-xl">
              <h3 class="text-base font-semibold text-[#2D1B28]">Install addrianpod</h3>
              <p class="mt-2 text-sm leading-relaxed text-[#7A5C71]">
                1. Tap the <strong>Share</strong> button in Safari.<br />
                2. Scroll down and tap <strong>Add to Home Screen</strong>.
              </p>
              <button id="ios-guide-close-btn" type="button" class="mt-4 w-full rounded-lg bg-[#FDF2F8] py-2 text-sm font-semibold text-[#DB2777] hover:bg-[#FCE7F3] cursor-pointer">Close</button>
            </div>
          </div>

          <!-- Offline Indicator -->
          <div id="offline-indicator" class="fixed bottom-4 left-4 z-40 flex items-center gap-2 rounded-lg border border-[#FBCFE8] bg-white px-3 py-1.5 text-xs font-medium text-[#831843] shadow-sm" style="display:none">
            {svg_icon("wifi_off", "h-3.5 w-3.5 text-[#DB2777]")}
            <span>Offline Mode · Cached library active</span>
          </div>
        </main>
        """

        self._render_search_tabs()
        self._render_backdrop_tabs()
        self._render_pwa_install()
        self._render_offline_indicator()

    def _el(self, elem_id: str) -> Any:
        return js.document.getElementById(elem_id)

    def _bind_global_events(self) -> None:
        # Upload toggle
        self._el("upload-toggle-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._toggle_upload())
        )

        # Search controls
        search_input = self._el("search-query-input")
        search_input.addEventListener("input", self._keep_proxy(self._on_search_input))
        search_input.addEventListener("keydown", self._keep_proxy(self._on_search_keydown))
        self._el("search-clear-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._clear_search())
        )
        self._el("search-submit-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: asyncio.ensure_future(self._run_search(self.search_query, self.search_source)))
        )
        self._el("spotify-fallback-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._select_search_source("all"))
        )

        self._el("search-tabs").addEventListener(
            "click", self._keep_proxy(self._on_search_tab_click)
        )
        self._el("search-results-list").addEventListener(
            "click", self._keep_proxy(self._on_search_result_click)
        )
        self._el("library-tracks-list").addEventListener(
            "click", self._keep_proxy(self._on_library_list_click)
        )
        self._el("backdrop-tabs").addEventListener(
            "click", self._keep_proxy(self._on_backdrop_tab_click)
        )
        self._el("pwa-install-slot").addEventListener(
            "click", self._keep_proxy(self._on_pwa_slot_click)
        )

        # Audio dropzone
        audio_dz = self._el("audio-dropzone")
        audio_in = self._el("audio-file-input")
        audio_dz.addEventListener("click", self._keep_proxy(lambda _e: audio_in.click()))
        audio_dz.addEventListener("dragover", self._keep_proxy(lambda e: self._on_drop_hover(e, "audio")))
        audio_dz.addEventListener("dragleave", self._keep_proxy(lambda _e: self._on_drop_leave()))
        audio_dz.addEventListener("drop", self._keep_proxy(lambda e: self._on_drop_file(e, "audio")))
        audio_in.addEventListener(
            "change",
            self._keep_proxy(lambda e: self._handle_audio_select(e.target.files.item(0) if e.target.files and e.target.files.length > 0 else None)),
        )

        # Cover dropzone
        cover_dz = self._el("cover-dropzone")
        cover_in = self._el("cover-file-input")
        cover_dz.addEventListener("click", self._keep_proxy(lambda _e: cover_in.click()))
        cover_dz.addEventListener("dragover", self._keep_proxy(lambda e: self._on_drop_hover(e, "cover")))
        cover_dz.addEventListener("dragleave", self._keep_proxy(lambda _e: self._on_drop_leave()))
        cover_dz.addEventListener("drop", self._keep_proxy(lambda e: self._on_drop_file(e, "cover")))
        cover_in.addEventListener(
            "change",
            self._keep_proxy(lambda e: self._handle_cover_select(e.target.files.item(0) if e.target.files and e.target.files.length > 0 else None)),
        )

        # Song & artist inputs + form submit
        self._el("song-name-input").addEventListener(
            "input", self._keep_proxy(lambda e: setattr(self, "song_name", str(e.target.value)))
        )
        self._el("artist-name-input").addEventListener(
            "input", self._keep_proxy(lambda e: setattr(self, "artist_name", str(e.target.value)))
        )
        self._el("upload-form").addEventListener(
            "submit", self._keep_proxy(lambda e: self._on_upload_submit(e))
        )

        # Bottom dock controls
        self._el("dock-collapse-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._toggle_dock())
        )
        self._el("zoom-out-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self.scene.zoom_out() if self.scene else None)
        )
        self._el("zoom-in-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self.scene.zoom_in() if self.scene else None)
        )
        self._el("recenter-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self.scene.recenter() if self.scene else None)
        )
        self._el("autoreturn-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._toggle_auto_return())
        )
        self._el("ios-guide-close-btn").addEventListener(
            "click", self._keep_proxy(lambda _e: self._set_ios_guide(False))
        )

        # Keyboard zoom shortcuts
        js.window.addEventListener("keydown", self._keep_proxy(self._on_keydown))

        # PWA install & online/offline listeners
        js.window.addEventListener("beforeinstallprompt", self._keep_proxy(self._on_before_install))
        js.window.addEventListener("appinstalled", self._keep_proxy(self._on_app_installed))
        js.window.addEventListener("online", self._keep_proxy(lambda _e: self._set_online(True)))
        js.window.addEventListener("offline", self._keep_proxy(lambda _e: self._set_online(False)))

    def _init_scene(self) -> None:
        mount = self._el("canvas-mount")
        if mount is None:
            return
        self.scene = IPodSceneController(
            mount,
            on_wheel_action=lambda action, delta: self.send_wheel_action(action, delta),
            on_screen_tap_hint=lambda: self.show_hint("Navigate using the 3D click wheel below"),
            on_zoom_change=self._set_zoom_percent,
            on_context_lost=self._set_webgl_lost,
            get_spectrum_bars=lambda: self.audio.get_spectrum_bars(12),
            initial_backdrop=self.active_backdrop,
        )
        self.scene.sync_state(self.os_state, self.tracks)

    async def _load_initial_state(self) -> None:
        try:
            res = await js.fetch("/api/state")
            if not res.ok:
                raise RuntimeError("State load failed")
            text = await res.text()
            data = json.loads(str(text))
            self.tracks = list(data.get("tracks", []))
            self.os_state = dict(data.get("osState", INITIAL_OS_STATE))
            self.audio.set_volume(float(self.os_state.get("volume", 0.78)))
            if self.scene:
                self.scene.sync_state(self.os_state, self.tracks)
            self._render_library_list()
            asyncio.ensure_future(cache_tracks_snapshot(self.tracks, self.os_state))
        except Exception:
            tracks, saved_state = await load_offline_snapshot()
            self.tracks = tracks
            if saved_state:
                self.os_state = saved_state
                self.audio.set_volume(float(saved_state.get("volume", 0.78)))
            if self.scene:
                self.scene.sync_state(self.os_state, self.tracks)
            self._render_library_list()

    def _hide_hint(self) -> None:
        self._el("wheel-hint-banner").style.display = "none"
        self._hint_timer_id = None

    def show_hint(self, msg: str) -> None:
        banner = self._el("wheel-hint-banner")
        banner.textContent = msg
        banner.style.display = "block"
        if self._hint_timer_id is not None:
            js.window.clearTimeout(self._hint_timer_id)
        self._hint_timer_id = int(js.window.setTimeout(self._hint_hide_proxy, 2600))

    def _set_webgl_lost(self, lost: bool) -> None:
        self.webgl_lost = lost
        self._el("webgl-lost-modal").style.display = "flex" if lost else "none"

    def _set_zoom_percent(self, pct: int) -> None:
        self.zoom_percent = pct
        self._el("zoom-percent-label").textContent = f"{pct}%"

    def _on_keydown(self, e: Any) -> None:
        target = getattr(e, "target", None)
        tag = str(getattr(target, "tagName", "") or "").upper()
        if tag in ("INPUT", "TEXTAREA"):
            return
        key = str(getattr(e, "key", ""))
        if key in ("+", "="):
            e.preventDefault()
            if self.scene:
                self.scene.zoom_in()
        elif key in ("-", "_"):
            e.preventDefault()
            if self.scene:
                self.scene.zoom_out()

    def _on_audio_time_update(self, cur_time: float, dur: float) -> None:
        self.os_state["currentTime"] = cur_time
        if dur > 0:
            self.os_state["duration"] = dur
        if self.scene:
            self.scene.sync_state(self.os_state, self.tracks)
        now = perf_now()
        if now - self._last_sync_ms > 2000:
            self._last_sync_ms = now
            asyncio.ensure_future(self._post_sync_time(cur_time, dur))

    async def _post_sync_time(self, cur_time: float, dur: float) -> None:
        try:
            await js.fetch(
                "/api/wheel",
                js_obj(
                    {
                        "method": "POST",
                        "headers": {"Content-Type": "application/json"},
                        "body": json.dumps({"action": "SYNC_TIME", "currentTime": cur_time, "duration": dur}),
                    }
                ),
            )
        except Exception:
            pass

    async def _apply_effect(
        self,
        effect: dict[str, Any],
        next_state: dict[str, Any],
        track_list: list[dict[str, Any]],
    ) -> None:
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
                tid = effect.get("trackId") or next_state.get("currentTrackId")
                tr = next((t for t in track_list if t.get("id") == tid), None)
                if tr:
                    try:
                        await self.audio.play_track(tr)
                    except Exception:
                        self.show_hint("Audio playback failed for this file")
                else:
                    await self.audio.resume()
            else:
                self.audio.pause()
        elif etype == "play_track" and effect.get("trackId"):
            tr = next((t for t in track_list if t.get("id") == effect["trackId"]), None)
            if tr:
                self.audio.set_volume(float(next_state.get("volume", 0.78)))
                try:
                    await self.audio.play_track(tr)
                except Exception:
                    self.show_hint("Unable to decode this audio file")

    def send_wheel_action(self, action: str, delta: int = 0) -> None:
        nxt, effect = reduce_wheel_optimistic(self.os_state, self.tracks, action, delta)
        self.os_state = nxt
        if self.scene:
            self.scene.sync_state(nxt, self.tracks)
        asyncio.ensure_future(self._apply_effect(effect, nxt, self.tracks))

        self._pending_wheel_count += 1
        self._sync_queue.append(
            (action, delta, float(nxt.get("currentTime", 0.0) or 0.0), float(nxt.get("duration", 0.0) or 0.0))
        )
        if not self._sync_worker_running:
            asyncio.ensure_future(self._drain_wheel_sync_queue())

    async def _drain_wheel_sync_queue(self) -> None:
        self._sync_worker_running = True
        try:
            while self._sync_queue:
                action, delta, snap_time, snap_dur = self._sync_queue.pop(0)
                try:
                    res = await js.fetch(
                        "/api/wheel",
                        js_obj(
                            {
                                "method": "POST",
                                "headers": {"Content-Type": "application/json"},
                                "body": json.dumps(
                                    {
                                        "action": action,
                                        "delta": delta,
                                        "currentTime": snap_time,
                                        "duration": snap_dur,
                                    }
                                ),
                            }
                        ),
                    )
                    if res.ok and self._pending_wheel_count == 1:
                        data = json.loads(str(await res.text()))
                        srv_state = data["osState"]
                        eff = data["effect"]
                        merged = dict(srv_state)
                        if eff.get("type") not in ("seek_to", "play_track", "stop"):
                            merged["currentTime"] = self.os_state.get("currentTime", 0.0)
                        if float(srv_state.get("duration", 0.0) or 0.0) <= 0:
                            merged["duration"] = self.os_state.get("duration", 0.0)
                        self.os_state = merged
                        if self.scene:
                            self.scene.sync_state(merged, self.tracks)
                        await cache_tracks_snapshot(self.tracks, merged)
                except Exception:
                    await cache_tracks_snapshot(self.tracks, self.os_state)
                finally:
                    self._pending_wheel_count = max(0, self._pending_wheel_count - 1)
        finally:
            self._sync_worker_running = False

    # ── Top-Right Upload & Search Drawer Handlers ────────────────────────────────────────
    def _toggle_upload(self) -> None:
        self.upload_open = not self.upload_open
        btn = self._el("upload-toggle-btn")
        drawer = self._el("upload-drawer")
        if self.upload_open:
            btn.innerHTML = f'{svg_icon("x", "h-4 w-4 text-[#DB2777]")}<span>Close</span>'
            drawer.style.display = "block"
        else:
            btn.innerHTML = f'{svg_icon("upload", "h-4 w-4 text-[#DB2777]")}<span>Upload</span>'
            drawer.style.display = "none"

    def _on_search_input(self, e: Any) -> None:
        val = str(e.target.value)
        self.search_query = val
        self._el("search-clear-btn").style.display = "block" if val else "none"
        self._schedule_debounced_search()

    def _on_search_keydown(self, e: Any) -> None:
        if str(getattr(e, "key", "")) == "Enter":
            e.preventDefault()
            asyncio.ensure_future(self._run_search(self.search_query, self.search_source))

    def _clear_search(self) -> None:
        self.search_query = ""
        self._el("search-query-input").value = ""
        self._el("search-clear-btn").style.display = "none"
        self.search_results = []
        self.search_error = None
        self._render_search_results()

    def _select_search_source(self, source: str) -> None:
        self.search_source = source
        self._render_search_tabs()
        self._schedule_debounced_search(immediate_if_ready=True)

    def _fire_debounced_search(self) -> None:
        self._search_timer_id = None
        asyncio.ensure_future(self._run_search(self.search_query.strip(), self.search_source))

    def _schedule_debounced_search(self, immediate_if_ready: bool = False) -> None:
        if self._search_timer_id is not None:
            js.window.clearTimeout(self._search_timer_id)
            self._search_timer_id = None

        trimmed = self.search_query.strip()
        if len(trimmed) < 2:
            if not trimmed:
                self.search_results = []
                self.search_error = None
                self._render_search_results()
            return

        if immediate_if_ready:
            asyncio.ensure_future(self._run_search(trimmed, self.search_source))
            return

        self._search_timer_id = int(js.window.setTimeout(self._debounced_search_proxy, 420))

    async def _run_search(self, query_text: str, source: str) -> None:
        trimmed = query_text.strip()
        if not trimmed:
            self.search_results = []
            self.search_error = None
            self.is_searching = False
            self._render_search_results()
            return

        if self._search_abort is not None:
            self._search_abort.abort()
        controller = js.AbortController.new()
        self._search_abort = controller

        self.is_searching = True
        self.search_error = None
        self._render_search_results()

        try:
            params = js.URLSearchParams.new(js_obj({"q": trimmed, "source": source}))
            res = await js.fetch(f"/api/music/search?{params.toString()}", js_obj({"signal": controller.signal}))
            data = json.loads(str(await res.text()))
            if not res.ok:
                raise RuntimeError(data.get("error") or "Search failed")
            self.search_results = list(data.get("results", []))
            self.spotify_configured = bool(data.get("spotifyConfigured", True))
        except Exception as exc:
            if "AbortError" in str(exc):
                return
            self.search_error = str(exc) or "Unable to search tracks"
        finally:
            if self._search_abort is controller:
                self.is_searching = False
            self._render_search_results()

    def _on_search_tab_click(self, e: Any) -> None:
        btn = e.target.closest("[data-search-tab]")
        if btn:
            self._select_search_source(str(btn.getAttribute("data-search-tab")))

    def _render_search_tabs(self) -> None:
        container = self._el("search-tabs")
        parts: list[str] = []
        for tid, label in SEARCH_TABS:
            active = self.search_source == tid
            cls = (
                "rounded-lg py-1 text-[11px] font-semibold transition-colors cursor-pointer "
                + ("bg-white text-[#831843] shadow-xs" if active else "text-[#7A5C71] hover:text-[#2D1B28]")
            )
            parts.append(f'<button type="button" data-search-tab="{tid}" class="{cls}">{label}</button>')
        container.innerHTML = "".join(parts)

    def _render_search_results(self) -> None:
        submit_btn = self._el("search-submit-btn")
        submit_btn.disabled = (not bool(self.search_query.strip())) or self.is_searching
        submit_btn.innerHTML = svg_icon("loader2", "h-3.5 w-3.5 animate-spin") if self.is_searching else "Search"

        err_box = self._el("search-error-box")
        if self.search_error:
            err_box.textContent = self.search_error
            err_box.style.display = "block"
        else:
            err_box.style.display = "none"

        sp_notice = self._el("spotify-notice-box")
        show_sp = (
            self.search_source == "spotify"
            and not self.spotify_configured
            and len(self.search_query.strip()) > 0
            and not self.is_searching
        )
        sp_notice.style.display = "block" if show_sp else "none"

        list_el = self._el("search-results-list")
        if not self.is_searching and not self.search_results:
            list_el.style.display = "none"
            list_el.innerHTML = ""
            return

        list_el.style.display = "block"
        if self.is_searching and not self.search_results:
            list_el.innerHTML = (
                f'<div class="flex items-center justify-center gap-2 py-5 text-xs text-[#7A5C71]">'
                f'{svg_icon("loader2", "h-4 w-4 animate-spin text-[#DB2777]")}'
                f"<span>Searching tracks...</span></div>"
            )
            return

        html_rows: list[str] = []
        for idx, item in enumerate(self.search_results):
            item_id = str(item.get("id", ""))
            is_adding = self.importing_id == item_id
            is_added = bool(self.added_ids.get(item_id))
            cover_url = str(item.get("cover_url") or "")
            song_esc = html.escape(str(item.get("song_name", "")))
            artist_esc = html.escape(str(item.get("artist_name", "")))
            src_esc = html.escape(str(item.get("source_label", "")))
            dur = float(item.get("duration_sec", 0.0) or 0.0)
            dur_html = (
                f'<span class="shrink-0 font-mono-tabular">· {format_duration(dur)}</span>'
                if dur > 0
                else ""
            )
            thumb_html = (
                f'<img src="{html.escape(cover_url)}" alt="{song_esc}" referrerpolicy="no-referrer" class="h-full w-full object-cover" />'
                if cover_url
                else svg_icon("music", "h-4 w-4 text-[#9D7A91]")
            )
            btn_cls = (
                "flex shrink-0 items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition-colors cursor-pointer "
                + ("bg-[#DCFCE7] text-[#15803D]" if is_added else "bg-[#DB2777] text-white hover:bg-[#BE185D] disabled:opacity-50")
            )
            if is_adding:
                btn_inner = f'{svg_icon("loader2", "h-3 w-3 animate-spin")}<span>Adding</span>'
            elif is_added:
                btn_inner = f'{svg_icon("check", "h-3 w-3")}<span>Added</span>'
            else:
                btn_inner = f'{svg_icon("plus", "h-3 w-3")}<span>Add</span>'

            disabled_attr = "disabled" if self.importing_id else ""
            html_rows.append(
                f'<div class="flex items-center gap-2.5 rounded-xl border border-[#F0E2EC] bg-[#FAF8FB] p-2 transition-colors hover:border-[#F472B6] hover:bg-white">'
                f'<div class="h-10 w-10 shrink-0 overflow-hidden rounded-lg bg-[#EFE4EC] flex items-center justify-center">{thumb_html}</div>'
                f'<div class="min-w-0 flex-1">'
                f'<p class="truncate text-xs font-semibold text-[#2D1B28]">{song_esc}</p>'
                f'<div class="mt-0.5 flex items-center gap-1.5 text-[10px] text-[#7A5C71]">'
                f'<span class="rounded px-1.5 py-0.5 font-semibold leading-none {source_badge_class(str(item.get("source", "")))}">{src_esc}</span>'
                f'<span class="truncate">{artist_esc}</span>{dur_html}'
                f"</div></div>"
                f'<button type="button" data-import-idx="{idx}" {disabled_attr} class="{btn_cls}">{btn_inner}</button>'
                f"</div>"
            )
        list_el.innerHTML = "".join(html_rows)

    def _on_search_result_click(self, e: Any) -> None:
        btn = e.target.closest("[data-import-idx]")
        if not btn:
            return
        idx = int(btn.getAttribute("data-import-idx"))
        if 0 <= idx < len(self.search_results):
            asyncio.ensure_future(self._handle_add_search_result(self.search_results[idx]))

    async def _handle_add_search_result(self, item: dict[str, Any]) -> None:
        if self.importing_id:
            return
        self.upload_error = None
        self.search_error = None
        self._render_upload_form_state()

        # Auto-input song name, artist name, and cover art preview immediately
        self.song_name = str(item.get("song_name", ""))
        self.artist_name = str(item.get("artist_name", ""))
        self._el("song-name-input").value = self.song_name
        self._el("artist-name-input").value = self.artist_name

        if self.cover_object_url:
            js.URL.revokeObjectURL(self.cover_object_url)
            self.cover_object_url = None
        self.cover_file = None
        self.cover_preview = str(item.get("cover_url") or "") or None
        self._render_cover_preview()

        self.importing_id = str(item.get("id", ""))
        self._render_search_results()
        try:
            res = await js.fetch(
                "/api/music/import",
                js_obj(
                    {
                        "method": "POST",
                        "headers": {"Content-Type": "application/json"},
                        "body": json.dumps(item),
                    }
                ),
            )
            data = json.loads(str(await res.text()))
            if not res.ok or not data.get("track"):
                raise RuntimeError(data.get("error") or "Failed to import selected track")

            track = data["track"]
            try:
                audio_resp = await js.fetch(str(track["audio_url"]))
                if audio_resp.ok:
                    audio_blob = await audio_resp.blob()
                    cover_blob = None
                    if track.get("cover_url"):
                        cov_resp = await js.fetch(str(track["cover_url"]))
                        if cov_resp.ok:
                            cover_blob = await cov_resp.blob()
                    await cache_track_blobs(str(track["id"]), audio_blob, cover_blob)
            except Exception:
                pass

            self.tracks = list(data.get("tracks", []))
            self.os_state = dict(data.get("osState", self.os_state))
            await cache_tracks_snapshot(self.tracks, self.os_state)
            if self.scene:
                self.scene.sync_state(self.os_state, self.tracks)
            self._render_library_list()
            self.added_ids[self.importing_id] = True
            kind_label = " (30s preview)" if data.get("audioKind") == "preview" else ""
            self.show_hint(f'Added "{track["song_name"]}"{kind_label} · Use Click Wheel to play')
        except Exception as exc:
            self.search_error = str(exc) or "Failed to import selected track"
        finally:
            self.importing_id = None
            self._render_search_results()

    def _on_drop_hover(self, e: Any, target: str) -> None:
        e.preventDefault()
        if self.drag_target != target:
            self.drag_target = target
            self._render_upload_form_state()

    def _on_drop_leave(self) -> None:
        if self.drag_target is not None:
            self.drag_target = None
            self._render_upload_form_state()

    def _on_drop_file(self, e: Any, target: str) -> None:
        e.preventDefault()
        self.drag_target = None
        files = getattr(e.dataTransfer, "files", None)
        file_obj = files.item(0) if files and files.length > 0 else None
        if target == "audio":
            self._handle_audio_select(file_obj)
        else:
            self._handle_cover_select(file_obj)

    def _handle_audio_select(self, file_obj: Any) -> None:
        if not file_obj:
            return
        self.upload_error = None
        self.audio_file = file_obj
        if not self.song_name.strip():
            raw_name = str(file_obj.name)
            base = re.sub(r"\.[^/.]+$", "", raw_name)
            base = re.sub(r"[_-]+", " ", base).strip()
            self.song_name = base
            self._el("song-name-input").value = base
        self._render_upload_form_state()

    def _handle_cover_select(self, file_obj: Any) -> None:
        if not file_obj:
            return
        ftype = str(getattr(file_obj, "type", "") or "")
        if not ftype.startswith("image/"):
            self.upload_error = "Please choose a PNG, JPG, or WebP cover image."
            self._render_upload_form_state()
            return
        self.upload_error = None
        self.cover_file = file_obj
        if self.cover_object_url:
            js.URL.revokeObjectURL(self.cover_object_url)
        obj_url = str(js.URL.createObjectURL(file_obj))
        self.cover_object_url = obj_url
        self.cover_preview = obj_url
        self._render_cover_preview()
        self._render_upload_form_state()

    def _render_cover_preview(self) -> None:
        img = self._el("cover-preview-img")
        ph = self._el("cover-placeholder")
        if self.cover_preview:
            img.src = self.cover_preview
            img.style.display = "block"
            ph.style.display = "none"
        else:
            img.src = ""
            img.style.display = "none"
            ph.style.display = "flex"

    def _render_upload_form_state(self) -> None:
        audio_dz = self._el("audio-dropzone")
        base_dz = "flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-3 py-3 text-center transition-colors "
        if self.drag_target == "audio":
            audio_dz.className = base_dz + "border-[#DB2777] bg-[#FDF2F8]"
        elif self.audio_file is not None:
            audio_dz.className = base_dz + "border-[#F472B6] bg-[#FFF8FB]"
        else:
            audio_dz.className = base_dz + "border-[#DFC8D8] bg-[#FAF8FB] hover:border-[#F472B6]"

        cover_dz = self._el("cover-dropzone")
        base_cdz = "relative flex h-24 w-24 shrink-0 cursor-pointer flex-col items-center justify-center overflow-hidden rounded-xl border border-dashed text-center transition-colors "
        if self.drag_target == "cover":
            cover_dz.className = base_cdz + "border-[#DB2777] bg-[#FDF2F8]"
        else:
            cover_dz.className = base_cdz + "border-[#DFC8D8] bg-[#FAF8FB] hover:border-[#F472B6]"

        title_el = self._el("audio-drop-title")
        sub_el = self._el("audio-drop-sub")
        if self.audio_file is not None:
            title_el.textContent = str(self.audio_file.name)
            mb = float(self.audio_file.size) / (1024 * 1024)
            sub_el.textContent = f"{mb:.2f} MB · Click to replace"
        else:
            title_el.textContent = "Drag & drop audio file"
            sub_el.textContent = "or click to browse lossless / hi-res tracks"

        err_box = self._el("upload-error-box")
        if self.upload_error:
            err_box.textContent = self.upload_error
            err_box.style.display = "block"
        else:
            err_box.style.display = "none"

        submit_btn = self._el("upload-submit-btn")
        submit_btn.disabled = self.is_submitting or (self.audio_file is None)
        submit_btn.textContent = "Importing to addrianpod..." if self.is_submitting else "Add to addrianpod"

    def _on_upload_submit(self, e: Any) -> None:
        e.preventDefault()
        asyncio.ensure_future(self._submit_upload())

    async def _submit_upload(self) -> None:
        if self.audio_file is None:
            self.upload_error = "Drop or select a song file first."
            self._render_upload_form_state()
            return

        self.is_submitting = True
        self.upload_error = None
        self._render_upload_form_state()

        try:
            probed_dur = await probe_audio_duration(self.audio_file)
            form = js.FormData.new()
            form.append("audio", self.audio_file, str(self.audio_file.name))
            if self.cover_file is not None:
                form.append("cover", self.cover_file, str(self.cover_file.name))
            song_val = self.song_name.strip() or re.sub(r"\.[^/.]+$", "", str(self.audio_file.name))
            artist_val = self.artist_name.strip() or "Unknown Artist"
            form.append("songName", song_val)
            form.append("artistName", artist_val)
            form.append("duration", str(probed_dur))

            res = await js.fetch("/api/tracks/upload", js_obj({"method": "POST", "body": form}))
            data = json.loads(str(await res.text()))
            if not res.ok or not data.get("track"):
                raise RuntimeError(data.get("error") or "Failed to upload track")

            track = data["track"]
            await cache_track_blobs(str(track["id"]), self.audio_file, self.cover_file)
            self.tracks = list(data.get("tracks", []))
            self.os_state = dict(data.get("osState", self.os_state))
            await cache_tracks_snapshot(self.tracks, self.os_state)
            if self.scene:
                self.scene.sync_state(self.os_state, self.tracks)
            self._render_library_list()

            # Reset form
            self.audio_file = None
            self.cover_file = None
            if self.cover_object_url:
                js.URL.revokeObjectURL(self.cover_object_url)
                self.cover_object_url = None
            self.cover_preview = None
            self.song_name = ""
            self.artist_name = ""
            self._el("song-name-input").value = ""
            self._el("artist-name-input").value = ""
            self._el("audio-file-input").value = ""
            self._el("cover-file-input").value = ""
            self._render_cover_preview()
            self.show_hint(f'Added "{track["song_name"]}" · Use Click Wheel to play')
        except Exception as exc:
            self.upload_error = str(exc) or "Upload failed"
        finally:
            self.is_submitting = False
            self._render_upload_form_state()

    def _render_library_list(self) -> None:
        sec = self._el("library-section")
        if not self.tracks:
            sec.style.display = "none"
            self._el("library-tracks-list").innerHTML = ""
            return
        sec.style.display = "block"
        self._el("library-count-label").textContent = f"{len(self.tracks)} tracks"

        rows: list[str] = []
        for tr in self.tracks:
            tid = html.escape(str(tr["id"]))
            sname = html.escape(str(tr["song_name"]))
            aname = html.escape(str(tr["artist_name"]))
            fmt = html.escape(str(tr["format_label"]))
            rows.append(
                f'<div class="flex items-center justify-between gap-2 rounded-lg bg-[#FAF8FB] px-2.5 py-1.5">'
                f'<div class="min-w-0 flex-1">'
                f'<p class="truncate text-xs font-medium text-[#2D1B28]">{sname}</p>'
                f'<p class="truncate text-[11px] text-[#7A5C71]">{aname} · {fmt}</p>'
                f"</div>"
                f'<button type="button" data-delete-id="{tid}" aria-label="Remove {sname}" '
                f'class="rounded-md p-1 text-[#9D7A91] transition-colors hover:bg-[#FCE7F3] hover:text-[#BE123C] cursor-pointer">'
                f'{svg_icon("trash2", "h-3.5 w-3.5")}</button></div>'
            )
        list_el = self._el("library-tracks-list")
        list_el.innerHTML = "".join(rows)

    def _on_library_list_click(self, e: Any) -> None:
        btn = e.target.closest("[data-delete-id]")
        if btn:
            tid = str(btn.getAttribute("data-delete-id"))
            asyncio.ensure_future(self._delete_track(tid))

    async def _delete_track(self, track_id: str) -> None:
        res = await js.fetch(f"/api/tracks/{track_id}", js_obj({"method": "DELETE"}))
        if not res.ok:
            return
        data = json.loads(str(await res.text()))
        if self.os_state.get("currentTrackId") == track_id:
            self.audio.stop()
        await remove_cached_track(track_id)
        self.tracks = list(data.get("tracks", []))
        self.os_state = dict(data.get("osState", self.os_state))
        await cache_tracks_snapshot(self.tracks, self.os_state)
        if self.scene:
            self.scene.sync_state(self.os_state, self.tracks)
        self._render_library_list()

    # ── Bottom Dock & PWA Controls ───────────────────────────────────────────────────────
    def _toggle_dock(self) -> None:
        self.dock_collapsed = not self.dock_collapsed
        btn = self._el("dock-collapse-btn")
        panel = self._el("dock-panel")
        if self.dock_collapsed:
            btn.innerHTML = f'{svg_icon("chevron_up", "h-3.5 w-3.5")}<span>Show Controls</span>'
            panel.style.display = "none"
        else:
            btn.innerHTML = f'{svg_icon("chevron_down", "h-3.5 w-3.5")}<span>Hide Controls</span>'
            panel.style.display = "flex"

    def _render_backdrop_tabs(self) -> None:
        container = self._el("backdrop-tabs")
        parts: list[str] = []
        for bid, label in BACKDROP_OPTIONS:
            active = self.active_backdrop == bid
            cls = (
                "rounded-md px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer "
                + ("bg-[#DB2777] text-white shadow-xs" if active else "text-[#6D4D63] hover:text-[#2D1B28]")
            )
            parts.append(f'<button type="button" data-backdrop="{bid}" class="{cls}">{label}</button>')
        container.innerHTML = "".join(parts)

    def _on_backdrop_tab_click(self, e: Any) -> None:
        btn = e.target.closest("[data-backdrop]")
        if btn:
            self._select_backdrop(str(btn.getAttribute("data-backdrop")))

    def _select_backdrop(self, backdrop_id: str) -> None:
        self.active_backdrop = backdrop_id
        if self.scene:
            self.scene.set_backdrop(backdrop_id)
        self._render_backdrop_tabs()

    def _toggle_auto_return(self) -> None:
        self.auto_return = not self.auto_return
        if self.scene:
            self.scene.set_auto_return(self.auto_return)
        btn = self._el("autoreturn-btn")
        if self.auto_return:
            btn.innerHTML = f'{svg_icon("lock", "h-3.5 w-3.5 text-[#DB2777]")}<span>Snap to Center</span>'
        else:
            btn.innerHTML = f'{svg_icon("unlock", "h-3.5 w-3.5 text-[#7C3AED]")}<span>Free 3D Inspect</span>'

    def _on_before_install(self, e: Any) -> None:
        e.preventDefault()
        self.deferred_prompt = e
        self._render_pwa_install()

    def _on_app_installed(self, _e: Any) -> None:
        self.is_installed = True
        self.deferred_prompt = None
        self._render_pwa_install()

    def _set_ios_guide(self, visible: bool) -> None:
        self.show_ios_guide = visible
        self._el("ios-guide-modal").style.display = "flex" if visible else "none"

    async def _trigger_pwa_install(self) -> None:
        if self.deferred_prompt is None:
            return
        await self.deferred_prompt.prompt()
        choice = await self.deferred_prompt.userChoice
        if str(choice.outcome) == "accepted":
            self.is_installed = True
            self.deferred_prompt = None
            self._render_pwa_install()

    def _on_pwa_slot_click(self, e: Any) -> None:
        if e.target.closest("#pwa-install-btn"):
            asyncio.ensure_future(self._trigger_pwa_install())
        elif e.target.closest("#pwa-ios-btn"):
            self._set_ios_guide(True)

    def _render_pwa_install(self) -> None:
        slot = self._el("pwa-install-slot")
        if self.is_installed:
            slot.innerHTML = ""
            return
        if self.deferred_prompt is not None:
            slot.innerHTML = (
                f'<button id="pwa-install-btn" type="button" class="flex items-center gap-1.5 rounded-lg bg-[#DB2777] px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#BE185D] whitespace-nowrap shrink-0 cursor-pointer">'
                f'{svg_icon("download", "h-3.5 w-3.5")}Install App</button>'
            )
            return
        if self.is_ios:
            slot.innerHTML = (
                f'<button id="pwa-ios-btn" type="button" class="flex items-center gap-1.5 rounded-lg border border-[#EBD8E5] bg-white px-3 py-1.5 text-xs font-medium text-[#2D1B28] transition-colors hover:bg-[#FDF2F8] whitespace-nowrap shrink-0 cursor-pointer">'
                f'{svg_icon("download", "h-3.5 w-3.5 text-[#DB2777]")}Install on iOS</button>'
            )
            return
        slot.innerHTML = ""

    def _set_online(self, online: bool) -> None:
        self.is_online = online
        self._render_offline_indicator()

    def _render_offline_indicator(self) -> None:
        self._el("offline-indicator").style.display = "none" if self.is_online else "flex"


_APP_INSTANCE: Optional[AddrianPodApp] = None


def start() -> None:
    global _APP_INSTANCE
    _APP_INSTANCE = AddrianPodApp()
