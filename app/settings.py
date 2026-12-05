"""Application paths, theme constants, and JSON settings persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
BACKGROUNDS_DIR = ASSETS_DIR / "backgrounds"
FONTS_DIR = ASSETS_DIR / "fonts"
ICONS_DIR = ASSETS_DIR / "icons"

MUSIC_DIR = Path(os.environ.get("ADDRIANPOD_MUSIC_DIR", str(ROOT_DIR / "music"))).resolve()
DATA_DIR = Path(os.environ.get("ADDRIANPOD_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
DB_PATH = DATA_DIR / "addrianpod.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

BACKDROP_PATHS: dict[str, Path] = {
    "skate": BACKGROUNDS_DIR / "bg_skate_graffiti.jpg",
    "band": BACKGROUNDS_DIR / "bg_band_stage.jpg",
    "lounge": BACKGROUNDS_DIR / "bg_y2k_lounge.jpg",
}

BACKDROP_LABELS: tuple[tuple[str, str], ...] = (
    ("skate", "Skatepark"),
    ("band", "Band Stage"),
    ("lounge", "Y2K Lounge"),
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "clicker_sound": True,
    "backlight_theme": "sakura",
    "volume": 0.78,
    "shuffle": False,
    "repeat": "all",
    "backdrop": "skate",
    "auto_return": True,
    "zoom_percent": 100,
    "current_track_id": None,
}


def font_path(filename: str) -> Path:
    """Return the path to a bundled TTF font inside assets/fonts."""
    return FONTS_DIR / filename


def register_bundled_fonts() -> None:
    """Make bundled TTF fonts available to Tkinter on Windows when possible."""
    if os.name != "nt":
        return
    try:
        import ctypes

        fr_private = 0x10
        gdi32 = ctypes.windll.gdi32
        for ttf in FONTS_DIR.glob("*.ttf"):
            gdi32.AddFontResourceExW(str(ttf), fr_private, 0)
    except Exception:
        pass


class SettingsManager:
    """Reads and writes addrianpod user preferences to data/settings.json."""

    def __init__(self, settings_path: Path | None = None) -> None:
        self.path = settings_path or SETTINGS_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    merged = dict(DEFAULT_SETTINGS)
                    merged.update(loaded)
                    self.data = merged
            except Exception:
                self.data = dict(DEFAULT_SETTINGS)
        else:
            self.save()
        return self.data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> dict[str, Any]:
        self.data[key] = value
        self.save()
        return self.data

    def update(self, values: dict[str, Any]) -> dict[str, Any]:
        self.data.update(values)
        self.save()
        return self.data
