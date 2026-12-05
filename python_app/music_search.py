"""Live YouTube, Spotify, and streaming catalog search + audio/cover import for addrianpod."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, asdict
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from typing import Any, Optional
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from python_app.audio_inspector import detect_image_mime, inspect_audio_bytes


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_SC_LOCK = threading.Lock()
_SC_CLIENT_ID: Optional[str] = None
_SC_CLIENT_ID_TS: float = 0.0

_SP_LOCK = threading.Lock()
_SP_TOKEN: Optional[str] = None
_SP_TOKEN_EXPIRES_AT: float = 0.0

PENALTY_KEYWORDS = {
    "slowed",
    "reverb",
    "nightcore",
    "sped",
    "8d",
    "karaoke",
    "instrumental",
    "mashup",
    "cover",
    "tribute",
    "tutorial",
    "reaction",
    "remix",
    "edit",
    "flip",
    "live",
    "acoustic",
}


@dataclass
class SearchTrackResult:
    id: str
    source: str  # 'youtube' | 'spotify' | 'soundcloud' | 'apple' | 'deezer'
    source_label: str
    song_name: str
    artist_name: str
    album_name: str
    duration_sec: float
    cover_url: str
    external_url: str
    preview_url: Optional[str] = None
    soundcloud_track_id: Optional[int] = None
    soundcloud_transcoding_url: Optional[str] = None
    soundcloud_protocol: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _http_get_bytes(url: str, headers: Optional[dict[str, str]] = None, timeout: float = 10.0) -> bytes:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = Request(url, headers=req_headers)
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    headers: Optional[dict[str, str]] = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
    }
    if headers:
        req_headers.update(headers)
    req = Request(url, data=json.dumps(payload).encode("utf-8"), headers=req_headers, method="POST")
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _parse_duration_str(text: str) -> float:
    parts = text.strip().split(":")
    if not parts or not all(p.isdigit() for p in parts):
        return 0.0
    total = 0
    for p in parts:
        total = total * 60 + int(p)
    return float(total)


def _normalize_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return {t for t in cleaned.split() if len(t) > 1}


def _upgrade_yt_thumb(url: str) -> str:
    if not url:
        return ""
    upgraded = re.sub(r"=w\d+-h\d+", "=w544-h544", url)
    if upgraded == url and "hqdefault.jpg" in url:
        upgraded = url.replace("hqdefault.jpg", "sddefault.jpg")
    return upgraded


def _find_ytm_renderers(obj: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        if "musicResponsiveListItemRenderer" in obj:
            out.append(obj["musicResponsiveListItemRenderer"])
        for v in obj.values():
            _find_ytm_renderers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _find_ytm_renderers(v, out)


def _search_youtube(query: str, limit: int = 10) -> list[SearchTrackResult]:
    results: list[SearchTrackResult] = []
    seen_ids: set[str] = set()

    for params in ("EgWKAQIIAWoMEAMQBBAJEAoQBRAV", None):
        if len(results) >= limit:
            break
        payload: dict[str, Any] = {
            "query": query,
            "context": {
                "client": {
                    "clientName": "WEB_REMIX",
                    "clientVersion": "1.20240724.01.00",
                    "hl": "en",
                    "gl": "US",
                }
            },
        }
        if params:
            payload["params"] = params
        try:
            data = _http_post_json(
                "https://music.youtube.com/youtubei/v1/search?prettyPrint=false",
                payload,
                timeout=8.0,
            )
        except Exception:
            continue

        renderers: list[dict[str, Any]] = []
        _find_ytm_renderers(data, renderers)

        for item in renderers:
            vid = item.get("playlistItemData", {}).get("videoId")
            if not vid or vid in seen_ids:
                continue

            cols = item.get("flexColumns", [])
            if not cols:
                continue

            title_runs = cols[0].get("musicResponsiveListItemFlexColumnRenderer", {}).get("text", {}).get("runs", [])
            song_name = "".join(r.get("text", "") for r in title_runs).strip()
            if not song_name:
                continue

            artist_name = "YouTube Artist"
            album_name = ""
            duration_sec = 0.0

            if len(cols) > 1:
                meta_runs = cols[1].get("musicResponsiveListItemFlexColumnRenderer", {}).get("text", {}).get("runs", [])
                meta_str = "".join(r.get("text", "") for r in meta_runs).strip()
                segments = [s.strip() for s in meta_str.split("•") if s.strip()]
                cleaned_segs: list[str] = []
                for seg in segments:
                    if re.fullmatch(r"\d+:\d{2}(:\d{2})?", seg):
                        duration_sec = _parse_duration_str(seg)
                    elif re.search(r"\b(plays|views)\b", seg, re.I):
                        continue
                    elif seg.lower() in ("song", "video", "single", "ep"):
                        continue
                    else:
                        cleaned_segs.append(seg)
                if cleaned_segs:
                    artist_name = cleaned_segs[0]
                if len(cleaned_segs) > 1:
                    album_name = cleaned_segs[1]

            thumbs = (
                item.get("thumbnail", {})
                .get("musicThumbnailRenderer", {})
                .get("thumbnail", {})
                .get("thumbnails", [])
            )
            cover_url = _upgrade_yt_thumb(thumbs[-1].get("url", "")) if thumbs else ""

            seen_ids.add(vid)
            results.append(
                SearchTrackResult(
                    id=f"yt:{vid}",
                    source="youtube",
                    source_label="YouTube",
                    song_name=song_name,
                    artist_name=artist_name,
                    album_name=album_name,
                    duration_sec=duration_sec,
                    cover_url=cover_url,
                    external_url=f"https://music.youtube.com/watch?v={vid}",
                )
            )
            if len(results) >= limit:
                break

    return results


def is_spotify_configured() -> bool:
    return bool(
        os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
        and os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    )


def _get_spotify_token() -> Optional[str]:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return None

    with _SP_LOCK:
        global _SP_TOKEN, _SP_TOKEN_EXPIRES_AT
        if _SP_TOKEN and time.time() < _SP_TOKEN_EXPIRES_AT - 30:
            return _SP_TOKEN

        creds = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        req = Request(
            "https://accounts.spotify.com/api/token",
            data=b"grant_type=client_credentials",
            headers={
                "Authorization": f"Basic {creds}",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        with urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _SP_TOKEN = data.get("access_token")
        _SP_TOKEN_EXPIRES_AT = time.time() + float(data.get("expires_in", 3600))
        return _SP_TOKEN


def _search_spotify(query: str, limit: int = 10) -> list[SearchTrackResult]:
    token = _get_spotify_token()
    if not token:
        return []
    params = urlencode({"q": query, "type": "track", "limit": str(limit)})
    url = f"https://api.spotify.com/v1/search?{params}"
    try:
        raw = _http_get_bytes(url, headers={"Authorization": f"Bearer {token}"}, timeout=8.0)
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return []

    results: list[SearchTrackResult] = []
    for tr in data.get("tracks", {}).get("items", []):
        tid = tr.get("id")
        name = (tr.get("name") or "").strip()
        if not tid or not name:
            continue
        artists = ", ".join(a.get("name", "") for a in tr.get("artists", []) if a.get("name")) or "Unknown Artist"
        album = tr.get("album", {})
        images = album.get("images", [])
        cover_url = images[0].get("url", "") if images else ""
        results.append(
            SearchTrackResult(
                id=f"sp:{tid}",
                source="spotify",
                source_label="Spotify",
                song_name=name,
                artist_name=artists,
                album_name=album.get("name", ""),
                duration_sec=round(float(tr.get("duration_ms", 0)) / 1000.0, 2),
                cover_url=cover_url,
                external_url=tr.get("external_urls", {}).get("spotify", f"https://open.spotify.com/track/{tid}"),
                preview_url=tr.get("preview_url"),
            )
        )
    return results


def _get_soundcloud_client_id(force_refresh: bool = False) -> Optional[str]:
    with _SC_LOCK:
        global _SC_CLIENT_ID, _SC_CLIENT_ID_TS
        if not force_refresh and _SC_CLIENT_ID and (time.time() - _SC_CLIENT_ID_TS) < 3600:
            return _SC_CLIENT_ID

        try:
            html = _http_get_bytes(
                "https://soundcloud.com/search/sounds?q=music",
                timeout=8.0,
            ).decode("utf-8", errors="ignore")
            scripts = re.findall(r'https://a-v2\.sndcdn\.com/assets/[^"\'<> ]+\.js', html)
            for script_url in reversed(scripts[-6:]):
                js = _http_get_bytes(script_url, timeout=8.0).decode("utf-8", errors="ignore")
                match = re.search(r'client_id:"([a-zA-Z0-9]{32})"', js)
                if match:
                    _SC_CLIENT_ID = match.group(1)
                    _SC_CLIENT_ID_TS = time.time()
                    return _SC_CLIENT_ID
        except Exception:
            return _SC_CLIENT_ID
    return None


def _pick_soundcloud_transcoding(item: dict[str, Any]) -> Optional[dict[str, Any]]:
    transcodings = item.get("media", {}).get("transcodings", [])
    if not transcodings:
        return None
    # Prefer progressive MP3, then AAC 160k HLS, then MP3 HLS, then anything HLS
    ranked = sorted(
        transcodings,
        key=lambda t: (
            1 if t.get("format", {}).get("protocol") == "progressive" else 0,
            1 if t.get("preset") == "aac_160k" else 0,
            1 if "mp4" in t.get("format", {}).get("mime_type", "") or "mpeg" in t.get("format", {}).get("mime_type", "") else 0,
        ),
        reverse=True,
    )
    return ranked[0] if ranked else None


def _search_soundcloud_raw(query: str, limit: int = 10) -> list[dict[str, Any]]:
    cid = _get_soundcloud_client_id()
    if not cid:
        return []
    url = f"https://api-v2.soundcloud.com/search/tracks?{urlencode({'q': query, 'client_id': cid, 'limit': str(limit)})}"
    try:
        raw = _http_get_bytes(url, timeout=8.0)
        return json.loads(raw.decode("utf-8", errors="replace")).get("collection", [])
    except Exception:
        cid = _get_soundcloud_client_id(force_refresh=True)
        if not cid:
            return []
        try:
            url = f"https://api-v2.soundcloud.com/search/tracks?{urlencode({'q': query, 'client_id': cid, 'limit': str(limit)})}"
            raw = _http_get_bytes(url, timeout=8.0)
            return json.loads(raw.decode("utf-8", errors="replace")).get("collection", [])
        except Exception:
            return []


def _search_soundcloud(query: str, limit: int = 8) -> list[SearchTrackResult]:
    items = _search_soundcloud_raw(query, limit=limit * 2)
    results: list[SearchTrackResult] = []
    for it in items:
        if it.get("policy") != "ALLOW":
            continue
        dur_ms = float(it.get("duration", 0) or 0)
        if dur_ms < 20000:
            continue
        trans = _pick_soundcloud_transcoding(it)
        if not trans:
            continue
        title = (it.get("title") or "").strip()
        if not title:
            continue
        artist = (it.get("user", {}).get("username") or "SoundCloud Artist").strip()
        art = it.get("artwork_url") or it.get("user", {}).get("avatar_url") or ""
        if art:
            art = art.replace("-large.", "-t500x500.")
        results.append(
            SearchTrackResult(
                id=f"sc:{it.get('id')}",
                source="soundcloud",
                source_label="SoundCloud",
                song_name=title,
                artist_name=artist,
                album_name="",
                duration_sec=round(dur_ms / 1000.0, 2),
                cover_url=art,
                external_url=it.get("permalink_url") or "https://soundcloud.com",
                soundcloud_track_id=it.get("id"),
                soundcloud_transcoding_url=trans.get("url"),
                soundcloud_protocol=trans.get("format", {}).get("protocol"),
            )
        )
        if len(results) >= limit:
            break
    return results


def _search_itunes(query: str, limit: int = 8) -> list[SearchTrackResult]:
    url = f"https://itunes.apple.com/search?{urlencode({'term': query, 'entity': 'song', 'limit': str(limit)})}"
    try:
        data = json.loads(_http_get_bytes(url, timeout=7.0).decode("utf-8", errors="replace"))
    except Exception:
        return []
    results: list[SearchTrackResult] = []
    for r in data.get("results", []):
        tid = r.get("trackId")
        title = (r.get("trackName") or "").strip()
        preview = r.get("previewUrl")
        if not tid or not title or not preview:
            continue
        art = (r.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
        results.append(
            SearchTrackResult(
                id=f"ap:{tid}",
                source="apple",
                source_label="Apple Music",
                song_name=title,
                artist_name=(r.get("artistName") or "Unknown Artist").strip(),
                album_name=(r.get("collectionName") or "").strip(),
                duration_sec=round(float(r.get("trackTimeMillis", 0) or 0) / 1000.0, 2),
                cover_url=art,
                external_url=r.get("trackViewUrl") or "https://music.apple.com",
                preview_url=preview,
            )
        )
    return results


def _search_deezer(query: str, limit: int = 8) -> list[SearchTrackResult]:
    url = f"https://api.deezer.com/search?{urlencode({'q': query, 'limit': str(limit)})}"
    try:
        data = json.loads(_http_get_bytes(url, timeout=7.0).decode("utf-8", errors="replace"))
    except Exception:
        return []
    results: list[SearchTrackResult] = []
    for r in data.get("data", []):
        tid = r.get("id")
        title = (r.get("title") or "").strip()
        preview = r.get("preview")
        if not tid or not title or not preview:
            continue
        album = r.get("album", {})
        art = album.get("cover_xl") or album.get("cover_big") or album.get("cover_medium") or ""
        results.append(
            SearchTrackResult(
                id=f"dz:{tid}",
                source="deezer",
                source_label="Deezer",
                song_name=title,
                artist_name=(r.get("artist", {}).get("name") or "Unknown Artist").strip(),
                album_name=(album.get("title") or "").strip(),
                duration_sec=float(r.get("duration", 0) or 0),
                cover_url=art,
                external_url=r.get("link") or "https://www.deezer.com",
                preview_url=preview,
            )
        )
    return results


def search_music(query: str, source: str = "all") -> dict[str, Any]:
    cleaned = query.strip()
    spotify_ok = is_spotify_configured()
    if not cleaned:
        return {"results": [], "spotifyConfigured": spotify_ok}

    src = source.lower().strip()
    if src == "youtube":
        items = _search_youtube(cleaned, limit=14)
        return {"results": [i.to_dict() for i in items], "spotifyConfigured": spotify_ok}

    if src == "spotify":
        items = _search_spotify(cleaned, limit=14) if spotify_ok else []
        return {"results": [i.to_dict() for i in items], "spotifyConfigured": spotify_ok}

    if src == "catalog":
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_it = pool.submit(_search_itunes, cleaned, 6)
            f_dz = pool.submit(_search_deezer, cleaned, 6)
            f_sc = pool.submit(_search_soundcloud, cleaned, 6)
            it_res, dz_res, sc_res = f_it.result(), f_dz.result(), f_sc.result()
        combined = _interleave([it_res, sc_res, dz_res])
        return {"results": [i.to_dict() for i in combined], "spotifyConfigured": spotify_ok}

    # Default 'all': YouTube + Spotify (when configured) + Catalog (Apple Music, SoundCloud, Deezer)
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_yt = pool.submit(_search_youtube, cleaned, 8)
        f_sp = pool.submit(_search_spotify, cleaned, 8) if spotify_ok else None
        f_it = pool.submit(_search_itunes, cleaned, 5)
        f_sc = pool.submit(_search_soundcloud, cleaned, 5)
        f_dz = pool.submit(_search_deezer, cleaned, 5)

        yt_res = f_yt.result()
        sp_res = f_sp.result() if f_sp else []
        it_res = f_it.result()
        sc_res = f_sc.result()
        dz_res = f_dz.result()

    lists = [yt_res, sp_res, it_res, sc_res, dz_res] if sp_res else [yt_res, it_res, sc_res, dz_res]
    combined = _interleave(lists)
    return {"results": [i.to_dict() for i in combined], "spotifyConfigured": spotify_ok}


def _interleave(groups: list[list[SearchTrackResult]]) -> list[SearchTrackResult]:
    out: list[SearchTrackResult] = []
    max_len = max((len(g) for g in groups), default=0)
    for idx in range(max_len):
        for g in groups:
            if idx < len(g):
                out.append(g[idx])
    return out


def _download_soundcloud_transcoding(transcoding_url: str) -> tuple[bytes, str]:
    cid = _get_soundcloud_client_id()
    if not cid:
        raise RuntimeError("SoundCloud client unavailable")

    sep = "&" if "?" in transcoding_url else "?"
    resolve_url = f"{transcoding_url}{sep}client_id={cid}"
    try:
        info = json.loads(_http_get_bytes(resolve_url, timeout=8.0).decode("utf-8"))
    except Exception:
        cid = _get_soundcloud_client_id(force_refresh=True)
        if not cid:
            raise
        resolve_url = f"{transcoding_url}{sep}client_id={cid}"
        info = json.loads(_http_get_bytes(resolve_url, timeout=8.0).decode("utf-8"))

    stream_url = info.get("url")
    if not stream_url:
        raise RuntimeError("Missing SoundCloud stream URL")

    if "/progressive" in transcoding_url:
        audio_bytes = _http_get_bytes(stream_url, timeout=25.0)
        return audio_bytes, "track.mp3"

    # HLS m3u8 -> cleanly remux to M4A or MP3 via ffmpeg
    with tempfile.TemporaryDirectory() as tmp:
        out_m4a = os.path.join(tmp, "track.m4a")
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", stream_url, "-vn", "-c:a", "copy", out_m4a],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if res.returncode == 0 and os.path.exists(out_m4a) and os.path.getsize(out_m4a) > 8192:
            with open(out_m4a, "rb") as f:
                return f.read(), "track.m4a"

        out_mp3 = os.path.join(tmp, "track.mp3")
        res2 = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", stream_url, "-vn", "-c:a", "libmp3lame", "-b:a", "192k", out_mp3],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if res2.returncode == 0 and os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 8192:
            with open(out_mp3, "rb") as f:
                return f.read(), "track.mp3"

    raise RuntimeError("Failed to remux SoundCloud HLS stream")


def _score_candidate(
    target_song: str,
    target_artist: str,
    target_duration: float,
    cand_title: str,
    cand_user: str,
    cand_duration: float,
) -> float:
    req_tokens = _normalize_tokens(f"{target_song} {target_artist}")
    song_tokens = _normalize_tokens(target_song)
    cand_text = f"{cand_title} {cand_user}".lower()
    cand_tokens = _normalize_tokens(cand_text)

    if not song_tokens or not cand_tokens:
        return 0.0

    song_overlap = len(song_tokens & cand_tokens) / max(1, len(song_tokens))
    all_overlap = len(req_tokens & cand_tokens) / max(1, len(req_tokens))
    score = song_overlap * 0.65 + all_overlap * 0.35

    # Penalize remixes / slowed / nightcore unless explicitly requested
    for kw in PENALTY_KEYWORDS:
        if kw in cand_tokens and kw not in req_tokens:
            score -= 0.28

    if target_duration > 30 and cand_duration > 30:
        diff_ratio = abs(cand_duration - target_duration) / target_duration
        if diff_ratio <= 0.12:
            score += 0.20
        elif diff_ratio > 0.5:
            score -= 0.25

    return score


def _find_best_soundcloud_audio(
    song_name: str,
    artist_name: str,
    target_duration: float,
) -> Optional[tuple[bytes, str, float]]:
    query = f"{artist_name} {song_name}".strip()
    items = _search_soundcloud_raw(query, limit=10)
    best_item = None
    best_score = 0.0

    for it in items:
        if it.get("policy") != "ALLOW":
            continue
        dur_sec = float(it.get("duration", 0) or 0) / 1000.0
        if dur_sec < 45.0 or dur_sec > 720.0:
            continue
        trans = _pick_soundcloud_transcoding(it)
        if not trans:
            continue
        sc_score = _score_candidate(
            song_name,
            artist_name,
            target_duration,
            it.get("title") or "",
            it.get("user", {}).get("username") or "",
            dur_sec,
        )
        if sc_score > best_score:
            best_score = sc_score
            best_item = (it, trans, dur_sec)

    if best_item and best_score >= 0.58:
        it, trans, dur_sec = best_item
        try:
            audio_bytes, fname = _download_soundcloud_transcoding(trans["url"])
            return audio_bytes, fname, dur_sec
        except Exception:
            return None
    return None


def _find_audius_audio(
    song_name: str,
    artist_name: str,
    target_duration: float,
) -> Optional[tuple[bytes, str, float]]:
    query = f"{artist_name} {song_name}".strip()
    url = f"https://discoveryprovider.audius.co/v1/tracks/search?{urlencode({'query': query, 'app_name': 'addrianpod'})}"
    try:
        data = json.loads(_http_get_bytes(url, timeout=7.0).decode("utf-8", errors="replace"))
    except Exception:
        return None

    best_id: Optional[str] = None
    best_dur = 0.0
    best_score = 0.0
    for tr in data.get("data", [])[:8]:
        tid = tr.get("id")
        dur_sec = float(tr.get("duration", 0) or 0)
        if not tid or dur_sec < 30.0:
            continue
        sc = _score_candidate(
            song_name,
            artist_name,
            target_duration,
            tr.get("title") or "",
            tr.get("user", {}).get("name") or "",
            dur_sec,
        )
        if sc > best_score:
            best_score = sc
            best_id = tid
            best_dur = dur_sec

    if best_id and best_score >= 0.62:
        try:
            stream_url = f"https://discoveryprovider.audius.co/v1/tracks/{quote(best_id)}/stream?app_name=addrianpod"
            audio_bytes = _http_get_bytes(stream_url, timeout=20.0)
            if len(audio_bytes) > 16384:
                return audio_bytes, "track.mp3", best_dur
        except Exception:
            return None
    return None


def _probe_audio_metadata(audio_bytes: bytes, ext: str) -> tuple[float, int, int]:
    """Use ffprobe to read exact duration, sample_rate, and channels for M4A/MP3."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"probe{ext}")
        with open(path, "wb") as f:
            f.write(audio_bytes)
        try:
            res = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    path,
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if res.returncode == 0:
                info = json.loads(res.stdout)
                dur = float(info.get("format", {}).get("duration", 0) or 0)
                sr = 44100
                ch = 2
                for st in info.get("streams", []):
                    if st.get("codec_type") == "audio":
                        sr = int(st.get("sample_rate") or 44100)
                        ch = int(st.get("channels") or 2)
                        if dur <= 0 and st.get("duration"):
                            dur = float(st["duration"])
                        break
                return round(dur, 3), sr, ch
        except Exception:
            pass
    return 0.0, 44100, 2


def resolve_and_download_track(item: dict[str, Any]) -> dict[str, Any]:
    """Resolve and download audio + cover art for a selected search track."""
    song_name = str(item.get("song_name") or item.get("songName") or "Untitled Track").strip()
    artist_name = str(item.get("artist_name") or item.get("artistName") or "Unknown Artist").strip()
    cover_url = str(item.get("cover_url") or item.get("coverUrl") or "").strip()
    source = str(item.get("source") or "").lower().strip()
    target_duration = float(item.get("duration_sec") or item.get("duration") or 0.0)
    preview_url = item.get("preview_url") or item.get("previewUrl")
    sc_transcoding_url = item.get("soundcloud_transcoding_url") or item.get("soundcloudTranscodingUrl")

    # 1. Fetch Cover Art if provided
    cover_bytes: Optional[bytes] = None
    cover_mime = ""
    if cover_url:
        try:
            raw_img = _http_get_bytes(cover_url, timeout=8.0)
            if len(raw_img) > 512:
                cover_bytes = raw_img
                cover_mime = detect_image_mime(raw_img, "image/jpeg")
        except Exception:
            cover_bytes = None

    # 2. Resolve playable audio bytes
    audio_bytes: Optional[bytes] = None
    filename = "track.m4a"
    fallback_mime = "audio/mp4"
    audio_kind = "full"

    if sc_transcoding_url:
        audio_bytes, filename = _download_soundcloud_transcoding(str(sc_transcoding_url))
        fallback_mime = "audio/mpeg" if filename.endswith(".mp3") else "audio/mp4"
        audio_kind = "full"
    else:
        # Try matching full-length playable track via SoundCloud -> Audius first
        sc_match = _find_best_soundcloud_audio(song_name, artist_name, target_duration)
        if sc_match:
            audio_bytes, filename, _ = sc_match
            fallback_mime = "audio/mpeg" if filename.endswith(".mp3") else "audio/mp4"
            audio_kind = "full"
        else:
            aud_match = _find_audius_audio(song_name, artist_name, target_duration)
            if aud_match:
                audio_bytes, filename, _ = aud_match
                fallback_mime = "audio/mpeg"
                audio_kind = "full"

    # 3. Fallback to official studio preview (Spotify / Apple Music / Deezer) if no clean full track
    if audio_bytes is None:
        resolved_preview = preview_url
        if not resolved_preview:
            it_candidates = _search_itunes(f"{artist_name} {song_name}", limit=3)
            if it_candidates:
                resolved_preview = it_candidates[0].preview_url
                if not cover_bytes and it_candidates[0].cover_url:
                    try:
                        cover_bytes = _http_get_bytes(it_candidates[0].cover_url, timeout=6.0)
                        cover_mime = detect_image_mime(cover_bytes, "image/jpeg")
                    except Exception:
                        pass
            if not resolved_preview:
                dz_candidates = _search_deezer(f"{artist_name} {song_name}", limit=3)
                if dz_candidates:
                    resolved_preview = dz_candidates[0].preview_url
                    if not cover_bytes and dz_candidates[0].cover_url:
                        try:
                            cover_bytes = _http_get_bytes(dz_candidates[0].cover_url, timeout=6.0)
                            cover_mime = detect_image_mime(cover_bytes, "image/jpeg")
                        except Exception:
                            pass

        if resolved_preview:
            audio_bytes = _http_get_bytes(str(resolved_preview), timeout=15.0)
            is_mp3 = ".mp3" in str(resolved_preview).lower() or source == "deezer"
            filename = "track.mp3" if is_mp3 else "track.m4a"
            fallback_mime = "audio/mpeg" if is_mp3 else "audio/mp4"
            audio_kind = "preview"

    if not audio_bytes or len(audio_bytes) < 4096:
        raise RuntimeError(f"Could not find a playable audio stream for '{song_name}'")

    ext = os.path.splitext(filename)[1] or ".m4a"
    probed_dur, probed_sr, probed_ch = _probe_audio_metadata(audio_bytes, ext)

    inspection = inspect_audio_bytes(
        audio_bytes,
        filename,
        fallback_mime=fallback_mime,
        fallback_duration=probed_dur if probed_dur > 0 else target_duration,
    )
    if probed_dur > 0:
        inspection.duration = probed_dur
    if probed_sr > 0 and inspection.sample_rate <= 0:
        inspection.sample_rate = probed_sr
    if probed_ch > 0:
        inspection.channels = probed_ch

    safe_base = re.sub(r"[^a-zA-Z0-9._-]+", "_", f"{artist_name}_{song_name}").strip("_")[:64] or "track"
    final_filename = f"{safe_base}{ext}"

    return {
        "song_name": song_name,
        "artist_name": artist_name,
        "filename": final_filename,
        "inspection": inspection,
        "audio_bytes": audio_bytes,
        "cover_bytes": cover_bytes,
        "cover_mime": cover_mime,
        "audio_kind": audio_kind,
    }
