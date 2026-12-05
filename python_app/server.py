"""Full-stack HTTP/JSON + Range-streaming + static PWA Python server for addrianpod."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from python_app.audio_inspector import detect_image_mime, inspect_audio_bytes
from python_app.build import ensure_vendor_assets
from python_app.ipod_os import IPodOS
from python_app.library_store import LibraryStore
from python_app.music_search import resolve_and_download_track, search_music


ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
PUBLIC_DIR = ROOT_DIR / "public"
CLIENT_DIR = ROOT_DIR / "python_client"

MIME_BY_EXT: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".wasm": "application/wasm",
    ".zip": "application/zip",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
}

STORE = LibraryStore()
OS_STATE = IPodOS(STORE)


def _parse_multipart(content_type: str, body: bytes) -> dict[str, list[dict[str, Any]]]:
    """Pure-Python multipart/form-data parser supporting binary audio & cover uploads."""
    match = re.search(r'boundary="?([^";]+)"?', content_type)
    if not match:
        raise ValueError("Missing multipart boundary")
    boundary = match.group(1).encode("latin-1")
    delimiter = b"--" + boundary
    parts = body.split(delimiter)
    fields: dict[str, list[dict[str, Any]]] = {}

    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        sep_idx = part.find(b"\r\n\r\n")
        if sep_idx == -1:
            continue
        raw_headers = part[:sep_idx].decode("utf-8", errors="replace")
        payload = part[sep_idx + 4 :]

        name_match = re.search(r'name="([^"]+)"', raw_headers)
        if not name_match:
            continue
        field_name = name_match.group(1)
        filename_match = re.search(r'filename="([^"]*)"', raw_headers)
        ct_match = re.search(r"(?im)^content-type:\s*([^\r\n;]+)", raw_headers)
        entry = {
            "filename": filename_match.group(1) if filename_match else None,
            "content_type": ct_match.group(1).strip() if ct_match else "",
            "data": payload,
        }
        fields.setdefault(field_name, []).append(entry)

    return fields


def _safe_resolve(base: Path, rel_path: str) -> Optional[Path]:
    clean = unquote(rel_path).lstrip("/")
    if not clean:
        return None
    candidate = (base / clean).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    if candidate.is_file():
        return candidate
    return None


class AddrianPodHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _serve_static_file(
        self,
        file_path: Path,
        cache_control: str = "public, max-age=3600",
        extra_headers: Optional[dict[str, str]] = None,
    ) -> None:
        if not file_path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        ext = file_path.suffix.lower()
        mime_type = MIME_BY_EXT.get(ext, "application/octet-stream")
        data = file_path.read_bytes()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache_control)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _serve_file_with_range(self, file_path: str, mime_type: str) -> None:
        if not os.path.exists(file_path):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
            return

        total_size = os.path.getsize(file_path)
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            spec = range_header[6:].split(",")[0].strip()
            parts = spec.split("-")
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if len(parts) > 1 and parts[1] else total_size - 1
            start = max(0, min(start, total_size - 1))
            end = max(start, min(end, total_size - 1))
            chunk_len = end - start + 1

            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", mime_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
            self.send_header("Content-Length", str(chunk_len))
            self.send_header("Cache-Control", "public, max-age=31536000")
            self.end_headers()
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        else:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(total_size))
            self.send_header("Cache-Control", "public, max-age=31536000")
            self.end_headers()
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "engine": "python"})
            return

        if path == "/api/state":
            tracks = [t.to_api_dict() for t in STORE.list_tracks()]
            self._send_json(
                HTTPStatus.OK,
                {"osState": OS_STATE.serialize_state(), "tracks": tracks},
            )
            return

        if path == "/api/tracks":
            tracks = [t.to_api_dict() for t in STORE.list_tracks()]
            self._send_json(HTTPStatus.OK, {"tracks": tracks})
            return

        if path == "/api/music/search":
            qs = parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0]
            source = (qs.get("source") or ["all"])[0]
            try:
                payload = search_music(q, source)
                self._send_json(HTTPStatus.OK, payload)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Search failed: {exc}"})
            return

        audio_match = re.fullmatch(r"/api/tracks/([a-zA-Z0-9_-]+)/audio", path)
        if audio_match:
            paths = STORE.get_track_paths(audio_match.group(1))
            if not paths:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Track not found"})
                return
            self._serve_file_with_range(paths[0], paths[1])
            return

        cover_match = re.fullmatch(r"/api/tracks/([a-zA-Z0-9_-]+)/cover", path)
        if cover_match:
            paths = STORE.get_track_paths(cover_match.group(1))
            if not paths or not paths[2]:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Cover not found"})
                return
            self._serve_file_with_range(paths[2], paths[3])
            return

        # Static Frontend, PWA & Pyodide Routes
        if path in ("/", "/index.html"):
            self._serve_static_file(ROOT_DIR / "index.html", cache_control="no-cache")
            return

        if path == "/manifest.webmanifest":
            self._serve_static_file(STATIC_DIR / "manifest.webmanifest", cache_control="no-cache")
            return

        if path == "/sw.js":
            self._serve_static_file(
                STATIC_DIR / "sw.js",
                cache_control="no-cache",
                extra_headers={"Service-Worker-Allowed": "/"},
            )
            return

        if path.startswith("/python_client/"):
            target = _safe_resolve(CLIENT_DIR, path[len("/python_client/") :])
            if target:
                self._serve_static_file(target, cache_control="no-cache")
                return

        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            target = _safe_resolve(STATIC_DIR, rel)
            if target:
                cc = (
                    "public, max-age=31536000, immutable"
                    if rel.startswith(("vendor/", "images/"))
                    else "no-cache"
                )
                self._serve_static_file(target, cache_control=cc)
                return

        if path.startswith("/src/assets/images/"):
            target = _safe_resolve(STATIC_DIR / "images", path[len("/src/assets/images/") :])
            if target:
                self._serve_static_file(target, cache_control="public, max-age=31536000, immutable")
                return

        public_target = _safe_resolve(PUBLIC_DIR, path)
        if public_target:
            self._serve_static_file(public_target, cache_control="public, max-age=86400")
            return

        # SPA fallback for top-level non-asset browser navigations
        if not path.startswith("/api/") and "." not in Path(path).name:
            self._serve_static_file(ROOT_DIR / "index.html", cache_control="no-cache")
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/wheel":
            try:
                raw = self._read_body()
                body = json.loads(raw.decode("utf-8")) if raw else {}
                action = str(body.get("action", "")).upper()
                delta = int(body.get("delta", 0))
                current_time = body.get("currentTime")
                duration = body.get("duration")
                result = OS_STATE.handle_wheel(
                    action,
                    delta=delta,
                    current_time=float(current_time) if current_time is not None else None,
                    duration=float(duration) if duration is not None else None,
                )
                self._send_json(HTTPStatus.OK, result)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/tracks/upload":
            try:
                content_type = self.headers.get("Content-Type", "")
                raw = self._read_body()
                fields = _parse_multipart(content_type, raw)

                audio_entries = fields.get("audio")
                if not audio_entries or not audio_entries[0]["data"]:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing audio file"})
                    return

                audio_entry = audio_entries[0]
                audio_bytes: bytes = audio_entry["data"]
                filename: str = audio_entry.get("filename") or "track.flac"
                fallback_mime: str = audio_entry.get("content_type") or ""

                song_name = ""
                if "songName" in fields:
                    song_name = fields["songName"][0]["data"].decode("utf-8", errors="replace").strip()
                if not song_name:
                    song_name = os.path.splitext(os.path.basename(filename))[0] or "Untitled Track"

                artist_name = ""
                if "artistName" in fields:
                    artist_name = fields["artistName"][0]["data"].decode("utf-8", errors="replace").strip()
                if not artist_name:
                    artist_name = "Unknown Artist"

                fallback_duration = 0.0
                if "duration" in fields:
                    try:
                        fallback_duration = float(fields["duration"][0]["data"].decode("utf-8"))
                    except ValueError:
                        fallback_duration = 0.0

                inspection = inspect_audio_bytes(
                    audio_bytes,
                    filename,
                    fallback_mime=fallback_mime,
                    fallback_duration=fallback_duration,
                )

                cover_bytes: Optional[bytes] = None
                cover_mime = ""
                if "cover" in fields and fields["cover"][0]["data"]:
                    cover_entry = fields["cover"][0]
                    cover_bytes = cover_entry["data"]
                    cover_mime = detect_image_mime(
                        cover_bytes,
                        cover_entry.get("content_type") or "image/png",
                    )

                record = STORE.add_track(
                    song_name=song_name,
                    artist_name=artist_name,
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
                OS_STATE.on_tracks_changed(newly_added_id=record.id)
                tracks = [t.to_api_dict() for t in STORE.list_tracks()]
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "track": record.to_api_dict(),
                        "tracks": tracks,
                        "osState": OS_STATE.serialize_state(),
                    },
                )
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Upload failed: {exc}"})
            return

        if path == "/api/music/import":
            try:
                raw = self._read_body()
                body = json.loads(raw.decode("utf-8")) if raw else {}
                resolved = resolve_and_download_track(body)
                insp = resolved["inspection"]
                record = STORE.add_track(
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
                    cover_bytes=resolved["cover_bytes"],
                    cover_mime=resolved["cover_mime"],
                )
                OS_STATE.on_tracks_changed(newly_added_id=record.id)
                tracks = [t.to_api_dict() for t in STORE.list_tracks()]
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "track": record.to_api_dict(),
                        "tracks": tracks,
                        "osState": OS_STATE.serialize_state(),
                        "audioKind": resolved["audio_kind"],
                    },
                )
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        match = re.fullmatch(r"/api/tracks/([a-zA-Z0-9_-]+)", parsed.path)
        if not match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})
            return
        track_id = match.group(1)
        deleted = STORE.delete_track(track_id)
        if not deleted:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Track not found"})
            return
        OS_STATE.on_tracks_changed()
        tracks = [t.to_api_dict() for t in STORE.list_tracks()]
        self._send_json(
            HTTPStatus.OK,
            {
                "deleted": track_id,
                "tracks": tracks,
                "osState": OS_STATE.serialize_state(),
            },
        )


def run_server() -> None:
    ensure_vendor_assets()
    port = int(os.environ.get("PORT", os.environ.get("PYTHON_PORT", "3000")))
    server = ThreadingHTTPServer(("0.0.0.0", port), AddrianPodHandler)
    print(f"addrianpod server listening on http://0.0.0.0:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
