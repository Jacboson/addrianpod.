"""Hardware click-wheel OS state machine for addrianpod desktop."""

from __future__ import annotations

import random
import threading
from typing import Any, Optional

from app.settings import SettingsManager
from app.storage import LibraryStore, TrackRecord


BACKLIGHT_THEMES = ("sakura", "lavender", "sky")
REPEAT_MODES = ("off", "all", "one")


class IPodOS:
    """Exclusive click-wheel hardware navigation state machine."""

    def __init__(self, store: LibraryStore, settings: SettingsManager) -> None:
        self.store = store
        self.settings = settings
        self._lock = threading.RLock()

        self.screen: str = "main"  # 'main' | 'songs' | 'nowPlaying' | 'settings' | 'about'
        self.menu_index: int = 0
        self.songs_index: int = 0
        self.settings_index: int = 0
        self.current_track_id: Optional[str] = settings.get("current_track_id")
        self.is_playing: bool = False
        self.current_time: float = 0.0
        self.duration: float = 0.0
        self.wheel_mode: str = "volume"  # 'volume' | 'scrub'
        self.volume: float = max(0.0, min(1.0, float(settings.get("volume", 0.78))))
        self.clicker_sound: bool = bool(settings.get("clicker_sound", True))
        self.backlight_theme: str = str(settings.get("backlight_theme", "sakura"))
        self.shuffle: bool = bool(settings.get("shuffle", False))
        self.repeat: str = str(settings.get("repeat", "all"))

        tracks = self._tracks()
        idx = self._current_track_index(tracks)
        if idx != -1:
            self.songs_index = idx
            self.duration = tracks[idx].duration
        elif tracks:
            self.current_track_id = tracks[0].id
            self.duration = tracks[0].duration
            self.settings.set("current_track_id", self.current_track_id)

    def _tracks(self) -> list[TrackRecord]:
        return self.store.list_tracks()

    def _current_track_index(self, tracks: list[TrackRecord]) -> int:
        if not tracks or not self.current_track_id:
            return -1
        for idx, tr in enumerate(tracks):
            if tr.id == self.current_track_id:
                return idx
        return -1

    def _main_menu_items(self) -> list[str]:
        return ["Now Playing", "Songs", "Shuffle Songs", "Settings", "About"]

    def _settings_items(self) -> list[dict[str, str]]:
        return [
            {"id": "clicker", "label": "Clicker Sound", "value": "On" if self.clicker_sound else "Off"},
            {"id": "theme", "label": "LCD Glow", "value": self.backlight_theme.title()},
            {"id": "shuffle", "label": "Shuffle", "value": "On" if self.shuffle else "Off"},
            {"id": "repeat", "label": "Repeat", "value": self.repeat.title()},
        ]

    def on_tracks_changed(self, newly_added_id: Optional[str] = None) -> None:
        with self._lock:
            tracks = self._tracks()
            if not tracks:
                self.current_track_id = None
                self.is_playing = False
                self.current_time = 0.0
                self.duration = 0.0
                self.songs_index = 0
                self.settings.set("current_track_id", None)
                return
            if newly_added_id:
                self.songs_index = max(0, len(tracks) - 1)
                if self.current_track_id is None:
                    self.current_track_id = newly_added_id
                    self.duration = tracks[-1].duration
                    self.settings.set("current_track_id", newly_added_id)
            elif self._current_track_index(tracks) == -1:
                self.current_track_id = tracks[0].id
                self.is_playing = False
                self.current_time = 0.0
                self.duration = tracks[0].duration
                self.songs_index = min(self.songs_index, len(tracks) - 1)
                self.settings.set("current_track_id", self.current_track_id)

    def _select_next_track(self, direction: int, auto_advance: bool = False) -> Optional[TrackRecord]:
        tracks = self._tracks()
        if not tracks:
            self.current_track_id = None
            self.is_playing = False
            self.settings.set("current_track_id", None)
            return None

        idx = self._current_track_index(tracks)
        if auto_advance and self.repeat == "one" and idx != -1:
            self.current_time = 0.0
            self.is_playing = True
            return tracks[idx]

        if self.shuffle and len(tracks) > 1:
            candidates = [i for i in range(len(tracks)) if i != idx]
            next_idx = random.choice(candidates)
        else:
            if idx == -1:
                next_idx = 0
            else:
                next_idx = idx + direction
                if next_idx >= len(tracks):
                    if auto_advance and self.repeat == "off":
                        self.is_playing = False
                        self.current_time = 0.0
                        return None
                    next_idx = 0
                elif next_idx < 0:
                    next_idx = len(tracks) - 1

        chosen = tracks[next_idx]
        self.current_track_id = chosen.id
        self.songs_index = next_idx
        self.current_time = 0.0
        self.duration = chosen.duration
        self.is_playing = True
        self.settings.set("current_track_id", chosen.id)
        return chosen

    def handle_wheel(
        self,
        action: str,
        *,
        delta: int = 0,
        current_time: Optional[float] = None,
        duration: Optional[float] = None,
    ) -> dict[str, Any]:
        with self._lock:
            if current_time is not None:
                self.current_time = max(0.0, float(current_time))
            if duration is not None and duration > 0:
                self.duration = float(duration)

            tracks = self._tracks()
            effect: dict[str, Any] = {"type": "none", "click": self.clicker_sound}

            if action == "MENU":
                if self.screen in ("songs", "nowPlaying", "settings", "about"):
                    self.screen = "main"
                effect["type"] = "menu_back"

            elif action == "PLAY_PAUSE":
                if not tracks:
                    self.screen = "songs"
                    self.is_playing = False
                else:
                    if not self.current_track_id or self._current_track_index(tracks) == -1:
                        target = tracks[min(self.songs_index, len(tracks) - 1)]
                        self.current_track_id = target.id
                        self.duration = target.duration
                        self.current_time = 0.0
                        self.is_playing = True
                        self.settings.set("current_track_id", target.id)
                        effect = {
                            "type": "play_track",
                            "trackId": target.id,
                            "click": self.clicker_sound,
                        }
                    else:
                        self.is_playing = not self.is_playing
                        effect = {
                            "type": "toggle_play",
                            "isPlaying": self.is_playing,
                            "trackId": self.current_track_id,
                            "click": self.clicker_sound,
                        }

            elif action == "NEXT":
                if self.screen == "nowPlaying" and self.current_track_id:
                    target_time = self.current_time + 5.0
                    if self.duration > 0:
                        target_time = min(self.duration, target_time)
                    self.current_time = round(target_time, 2)
                    effect = {
                        "type": "seek_to",
                        "time": self.current_time,
                        "click": self.clicker_sound,
                    }
                else:
                    chosen = self._select_next_track(1)
                    if chosen:
                        effect = {
                            "type": "play_track",
                            "trackId": chosen.id,
                            "click": self.clicker_sound,
                        }

            elif action == "PREV":
                if self.screen == "nowPlaying" and self.current_track_id:
                    self.current_time = round(max(0.0, self.current_time - 5.0), 2)
                    effect = {
                        "type": "seek_to",
                        "time": self.current_time,
                        "click": self.clicker_sound,
                    }
                elif self.current_track_id and self.current_time > 3.0:
                    self.current_time = 0.0
                    effect = {
                        "type": "seek_to",
                        "time": 0.0,
                        "click": self.clicker_sound,
                    }
                else:
                    chosen = self._select_next_track(-1)
                    if chosen:
                        effect = {
                            "type": "play_track",
                            "trackId": chosen.id,
                            "click": self.clicker_sound,
                        }

            elif action == "SELECT":
                if self.screen == "main":
                    item = self._main_menu_items()[self.menu_index]
                    if item == "Now Playing":
                        self.screen = "nowPlaying"
                    elif item == "Songs":
                        self.screen = "songs"
                    elif item == "Shuffle Songs":
                        if tracks:
                            self.shuffle = True
                            self.settings.set("shuffle", True)
                            chosen = tracks[random.randrange(len(tracks))]
                            self.current_track_id = chosen.id
                            self.settings.set("current_track_id", chosen.id)
                            self.current_time = 0.0
                            self.duration = chosen.duration
                            self.is_playing = True
                            self.screen = "nowPlaying"
                            effect = {
                                "type": "play_track",
                                "trackId": chosen.id,
                                "click": self.clicker_sound,
                            }
                        else:
                            self.screen = "songs"
                    elif item == "Settings":
                        self.screen = "settings"
                    elif item == "About":
                        self.screen = "about"

                elif self.screen == "songs":
                    if tracks:
                        idx = max(0, min(self.songs_index, len(tracks) - 1))
                        chosen = tracks[idx]
                        self.current_track_id = chosen.id
                        self.settings.set("current_track_id", chosen.id)
                        self.current_time = 0.0
                        self.duration = chosen.duration
                        self.is_playing = True
                        self.screen = "nowPlaying"
                        effect = {
                            "type": "play_track",
                            "trackId": chosen.id,
                            "click": self.clicker_sound,
                        }

                elif self.screen == "nowPlaying":
                    self.wheel_mode = "scrub" if self.wheel_mode == "volume" else "volume"

                elif self.screen == "settings":
                    items = self._settings_items()
                    selected = items[self.settings_index]["id"]
                    if selected == "clicker":
                        self.clicker_sound = not self.clicker_sound
                        self.settings.set("clicker_sound", self.clicker_sound)
                    elif selected == "theme":
                        cur = BACKLIGHT_THEMES.index(self.backlight_theme) if self.backlight_theme in BACKLIGHT_THEMES else 0
                        self.backlight_theme = BACKLIGHT_THEMES[(cur + 1) % len(BACKLIGHT_THEMES)]
                        self.settings.set("backlight_theme", self.backlight_theme)
                    elif selected == "shuffle":
                        self.shuffle = not self.shuffle
                        self.settings.set("shuffle", self.shuffle)
                    elif selected == "repeat":
                        cur = REPEAT_MODES.index(self.repeat) if self.repeat in REPEAT_MODES else 0
                        self.repeat = REPEAT_MODES[(cur + 1) % len(REPEAT_MODES)]
                        self.settings.set("repeat", self.repeat)
                    effect["click"] = self.clicker_sound

                elif self.screen == "about":
                    self.screen = "main"

            elif action == "WHEEL_SCROLL":
                step = 1 if delta >= 0 else -1
                if self.screen == "main":
                    count = len(self._main_menu_items())
                    self.menu_index = max(0, min(count - 1, self.menu_index + step))
                elif self.screen == "songs":
                    if tracks:
                        self.songs_index = max(0, min(len(tracks) - 1, self.songs_index + step))
                elif self.screen == "settings":
                    count = len(self._settings_items())
                    self.settings_index = max(0, min(count - 1, self.settings_index + step))
                elif self.screen == "nowPlaying":
                    if self.wheel_mode == "volume":
                        self.volume = round(max(0.0, min(1.0, self.volume + step * 0.04)), 2)
                        self.settings.set("volume", self.volume)
                        effect = {
                            "type": "set_volume",
                            "volume": self.volume,
                            "click": self.clicker_sound,
                        }
                    else:
                        if self.duration > 0:
                            seek_step = max(2.0, self.duration * 0.025)
                            self.current_time = round(
                                max(0.0, min(self.duration, self.current_time + step * seek_step)),
                                2,
                            )
                            effect = {
                                "type": "seek_to",
                                "time": self.current_time,
                                "click": self.clicker_sound,
                            }

            elif action == "TRACK_ENDED":
                chosen = self._select_next_track(1, auto_advance=True)
                if chosen:
                    effect = {
                        "type": "play_track",
                        "trackId": chosen.id,
                        "click": False,
                    }
                else:
                    effect = {"type": "stop", "click": False}

            return {
                "osState": self.serialize_state(),
                "effect": effect,
            }

    def serialize_state(self) -> dict[str, Any]:
        with self._lock:
            tracks = self._tracks()
            total_bytes = sum(t.file_size for t in tracks)
            current_track = None
            idx = self._current_track_index(tracks)
            if idx != -1:
                current_track = tracks[idx].to_dict()

            return {
                "screen": self.screen,
                "menuIndex": self.menu_index,
                "songsIndex": self.songs_index,
                "settingsIndex": self.settings_index,
                "mainMenuItems": self._main_menu_items(),
                "settingsItems": self._settings_items(),
                "currentTrackId": self.current_track_id,
                "currentTrack": current_track,
                "trackCount": len(tracks),
                "totalBytes": total_bytes,
                "isPlaying": self.is_playing,
                "currentTime": self.current_time,
                "duration": self.duration,
                "wheelMode": self.wheel_mode,
                "volume": self.volume,
                "clickerSound": self.clicker_sound,
                "backlightTheme": self.backlight_theme,
                "shuffle": self.shuffle,
                "repeat": self.repeat,
            }
