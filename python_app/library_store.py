"""SQLite and local media storage for addrianpod."""

from __future__ import annotations

from dataclasses import dataclass, asdict
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Optional
import uuid


@dataclass
class TrackRecord:
    id: str
    song_name: str
    artist_name: str
    filename: str
    mime_type: str
    format_label: str
    sample_rate: int
    bit_depth: int
    channels: int
    duration: float
    has_cover: bool
    cover_mime: str
    file_size: int
    created_at: float

    def to_api_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["audio_url"] = f"/api/tracks/{self.id}/audio"
        payload["cover_url"] = f"/api/tracks/{self.id}/cover" if self.has_cover else None
        return payload


class LibraryStore:
    """Thread-safe SQLite + filesystem media store."""

    def __init__(self, data_dir: Optional[str] = None) -> None:
        base_dir = Path(data_dir or os.environ.get("ADDRIANPOD_DATA_DIR", "data")).resolve()
        self.base_dir = base_dir
        self.media_dir = base_dir / "media"
        self.db_path = base_dir / "addrianpod.db"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS tracks (
                        id TEXT PRIMARY KEY,
                        song_name TEXT NOT NULL,
                        artist_name TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        mime_type TEXT NOT NULL,
                        format_label TEXT NOT NULL,
                        sample_rate INTEGER NOT NULL,
                        bit_depth INTEGER NOT NULL,
                        channels INTEGER NOT NULL,
                        duration REAL NOT NULL,
                        audio_path TEXT NOT NULL,
                        cover_path TEXT,
                        cover_mime TEXT NOT NULL DEFAULT '',
                        file_size INTEGER NOT NULL,
                        created_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                defaults = {
                    "clicker_sound": "1",
                    "backlight_theme": "sakura",
                    "volume": "0.78",
                    "shuffle": "0",
                    "repeat": "all",
                }
                for k, v in defaults.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                        (k, v),
                    )
                conn.commit()
            finally:
                conn.close()

    def _row_to_track(self, row: sqlite3.Row) -> TrackRecord:
        cover_path = row["cover_path"]
        has_cover = bool(cover_path and os.path.exists(cover_path))
        return TrackRecord(
            id=row["id"],
            song_name=row["song_name"],
            artist_name=row["artist_name"],
            filename=row["filename"],
            mime_type=row["mime_type"],
            format_label=row["format_label"],
            sample_rate=int(row["sample_rate"]),
            bit_depth=int(row["bit_depth"]),
            channels=int(row["channels"]),
            duration=float(row["duration"]),
            has_cover=has_cover,
            cover_mime=row["cover_mime"] or "",
            file_size=int(row["file_size"]),
            created_at=float(row["created_at"]),
        )

    def list_tracks(self) -> list[TrackRecord]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM tracks ORDER BY created_at ASC"
                ).fetchall()
                return [self._row_to_track(r) for r in rows]
            finally:
                conn.close()

    def get_track(self, track_id: str) -> Optional[TrackRecord]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM tracks WHERE id = ?", (track_id,)
                ).fetchone()
                return self._row_to_track(row) if row else None
            finally:
                conn.close()

    def get_track_paths(self, track_id: str) -> Optional[tuple[str, str, Optional[str], str]]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT audio_path, mime_type, cover_path, cover_mime FROM tracks WHERE id = ?",
                    (track_id,),
                ).fetchone()
                if not row:
                    return None
                return (
                    row["audio_path"],
                    row["mime_type"],
                    row["cover_path"],
                    row["cover_mime"] or "image/png",
                )
            finally:
                conn.close()

    def add_track(
        self,
        *,
        song_name: str,
        artist_name: str,
        filename: str,
        mime_type: str,
        format_label: str,
        sample_rate: int,
        bit_depth: int,
        channels: int,
        duration: float,
        audio_bytes: bytes,
        cover_bytes: Optional[bytes] = None,
        cover_mime: str = "",
    ) -> TrackRecord:
        track_id = uuid.uuid4().hex[:12]
        ext = os.path.splitext(filename)[1] or ".bin"
        audio_path = str(self.media_dir / f"{track_id}_audio{ext}")
        with open(audio_path, "wb") as f:
            f.write(audio_bytes)

        cover_path: Optional[str] = None
        if cover_bytes:
            cover_ext = ".png"
            if cover_mime == "image/jpeg":
                cover_ext = ".jpg"
            elif cover_mime == "image/webp":
                cover_ext = ".webp"
            elif cover_mime == "image/gif":
                cover_ext = ".gif"
            cover_path = str(self.media_dir / f"{track_id}_cover{cover_ext}")
            with open(cover_path, "wb") as f:
                f.write(cover_bytes)

        created_at = time.time()
        file_size = len(audio_bytes)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO tracks (
                        id, song_name, artist_name, filename, mime_type, format_label,
                        sample_rate, bit_depth, channels, duration, audio_path,
                        cover_path, cover_mime, file_size, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        track_id,
                        song_name,
                        artist_name,
                        filename,
                        mime_type,
                        format_label,
                        sample_rate,
                        bit_depth,
                        channels,
                        duration,
                        audio_path,
                        cover_path,
                        cover_mime,
                        file_size,
                        created_at,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

        return TrackRecord(
            id=track_id,
            song_name=song_name,
            artist_name=artist_name,
            filename=filename,
            mime_type=mime_type,
            format_label=format_label,
            sample_rate=sample_rate,
            bit_depth=bit_depth,
            channels=channels,
            duration=duration,
            has_cover=bool(cover_path),
            cover_mime=cover_mime,
            file_size=file_size,
            created_at=created_at,
        )

    def delete_track(self, track_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT audio_path, cover_path FROM tracks WHERE id = ?",
                    (track_id,),
                ).fetchone()
                if not row:
                    return False
                conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
                conn.commit()
            finally:
                conn.close()

        for path_val in (row["audio_path"], row["cover_path"]):
            if path_val and os.path.exists(path_val):
                try:
                    os.remove(path_val)
                except OSError:
                    pass
        return True

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT key, value FROM settings").fetchall()
                raw = {r["key"]: r["value"] for r in rows}
                return {
                    "clicker_sound": raw.get("clicker_sound", "1") == "1",
                    "backlight_theme": raw.get("backlight_theme", "sakura"),
                    "volume": float(raw.get("volume", "0.78")),
                    "shuffle": raw.get("shuffle", "0") == "1",
                    "repeat": raw.get("repeat", "all"),
                }
            finally:
                conn.close()

    def update_setting(self, key: str, value: Any) -> dict[str, Any]:
        serialized = str(value)
        if isinstance(value, bool):
            serialized = "1" if value else "0"
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    (key, serialized),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_settings()
