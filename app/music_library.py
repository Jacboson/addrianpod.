"""High-level music library service for importing local files and discovered tracks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from app.audio_inspector import detect_image_mime, inspect_audio_bytes
from app.storage import LibraryStore, TrackRecord


class MusicLibrary:
    """Manages reading, importing, and removing tracks in AddrianPod."""

    def __init__(self, store: LibraryStore) -> None:
        self.store = store

    def list_tracks(self) -> list[TrackRecord]:
        return self.store.list_tracks()

    def get_track(self, track_id: str) -> Optional[TrackRecord]:
        return self.store.get_track(track_id)

    def import_local_file(
        self,
        *,
        audio_path: str | Path,
        cover_path: Optional[str | Path] = None,
        song_name: str = "",
        artist_name: str = "",
    ) -> TrackRecord:
        src_audio = Path(audio_path)
        if not src_audio.is_file():
            raise FileNotFoundError(f"Audio file not found: {src_audio}")

        audio_bytes = src_audio.read_bytes()
        filename = src_audio.name
        clean_song = song_name.strip() or src_audio.stem.replace("_", " ").replace("-", " ").strip() or "Untitled Track"
        clean_artist = artist_name.strip() or "Unknown Artist"

        inspection = inspect_audio_bytes(audio_bytes, filename)

        cover_bytes: Optional[bytes] = None
        cover_mime = ""
        if cover_path:
            src_cover = Path(cover_path)
            if src_cover.is_file():
                cover_bytes = src_cover.read_bytes()
                cover_mime = detect_image_mime(cover_bytes)

        return self.store.add_track(
            song_name=clean_song,
            artist_name=clean_artist,
            filename=filename,
            mime_type=inspection.mime_type,
            format_label=inspection.format_label,
            sample_rate=inspection.sample_rate,
            bit_depth=inspection.bit_depth,
            channels=inspection.channels,
            duration=inspection.duration,
            audio_bytes=audio_bytes,
            cover_bytes=cover_bytes,
            cover_mime=cover_mime,
        )

    def import_resolved_track(self, resolved: dict[str, Any]) -> TrackRecord:
        insp = resolved["inspection"]
        return self.store.add_track(
            song_name=resolved["song_name"],
            artist_name=resolved["artist_name"],
            filename=resolved["filename"],
            mime_type=insp.mime_type,
            format_label=insp.format_label,
            sample_rate=insp.sample_rate,
            bit_depth=insp.bit_depth,
            channels=insp.channels,
            duration=insp.duration,
            audio_bytes=resolved["audio_bytes"],
            cover_bytes=resolved.get("cover_bytes"),
            cover_mime=resolved.get("cover_mime", ""),
        )

    def delete_track(self, track_id: str) -> bool:
        return self.store.delete_track(track_id)
