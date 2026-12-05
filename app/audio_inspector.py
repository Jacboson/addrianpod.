"""Binary audio header and cover-art inspector for high-resolution audio formats."""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from typing import Optional


@dataclass
class AudioInspection:
    format_label: str
    mime_type: str
    sample_rate: int
    bit_depth: int
    channels: int
    duration: float


EXTENSION_MIME_MAP: dict[str, tuple[str, str]] = {
    ".flac": ("FLAC", "audio/flac"),
    ".wav": ("WAV", "audio/wav"),
    ".wave": ("WAV", "audio/wav"),
    ".aiff": ("AIFF", "audio/aiff"),
    ".aif": ("AIFF", "audio/aiff"),
    ".aifc": ("AIFF", "audio/aiff"),
    ".m4a": ("M4A", "audio/mp4"),
    ".alac": ("ALAC", "audio/mp4"),
    ".aac": ("AAC", "audio/aac"),
    ".ogg": ("OGG", "audio/ogg"),
    ".oga": ("OGG", "audio/ogg"),
    ".opus": ("OPUS", "audio/opus"),
    ".mp3": ("MP3", "audio/mpeg"),
    ".webm": ("WEBM", "audio/webm"),
}


def subprocess_hidden_kwargs() -> dict[str, object]:
    """Prevent console windows from flashing when spawning ffmpeg/ffprobe on Windows."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def find_ffmpeg_exe() -> Optional[str]:
    """Locate ffmpeg from system PATH or the bundled imageio-ffmpeg Python wheel."""
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass
    return None


def _parse_ieee80(data: bytes) -> float:
    """Decode an 80-bit IEEE 754 extended float (used in AIFF COMM chunks)."""
    if len(data) < 10:
        return 44100.0
    expon, hi_mant, lo_mant = struct.unpack(">HII", data[:10])
    if expon == 0 and hi_mant == 0 and lo_mant == 0:
        return 0.0
    sign = -1.0 if (expon & 0x8000) else 1.0
    expon &= 0x7FFF
    expon -= 16383
    mantissa = hi_mant * (2.0 ** (expon - 31)) + lo_mant * (2.0 ** (expon - 63))
    return sign * mantissa


def _inspect_flac(data: bytes) -> Optional[AudioInspection]:
    if len(data) < 42 or data[:4] != b"fLaC":
        return None
    block_type = data[4] & 0x7F
    if block_type != 0:
        return None
    streaminfo = data[8:42]
    if len(streaminfo) < 34:
        return None
    packed = int.from_bytes(streaminfo[10:18], "big")
    sample_rate = (packed >> 44) & 0xFFFFF
    channels = ((packed >> 41) & 0x7) + 1
    bit_depth = ((packed >> 36) & 0x1F) + 1
    total_samples = packed & 0xFFFFFFFFF
    duration = (total_samples / sample_rate) if sample_rate > 0 and total_samples > 0 else 0.0
    return AudioInspection(
        format_label="FLAC",
        mime_type="audio/flac",
        sample_rate=sample_rate or 44100,
        bit_depth=bit_depth or 16,
        channels=channels or 2,
        duration=round(duration, 3),
    )


def _inspect_wav(data: bytes) -> Optional[AudioInspection]:
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            bit_depth = wf.getsampwidth() * 8
            frames = wf.getnframes()
            duration = (frames / sample_rate) if sample_rate > 0 else 0.0
            return AudioInspection(
                format_label="WAV",
                mime_type="audio/wav",
                sample_rate=sample_rate or 44100,
                bit_depth=bit_depth or 16,
                channels=channels or 2,
                duration=round(duration, 3),
            )
    except Exception:
        pos = 12
        sample_rate = 44100
        bit_depth = 16
        channels = 2
        byte_rate = 0
        data_size = 0
        while pos + 8 <= len(data):
            chunk_id = data[pos : pos + 4]
            chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
            chunk_data = data[pos + 8 : pos + 8 + chunk_size]
            if chunk_id == b"fmt " and len(chunk_data) >= 16:
                channels = struct.unpack("<H", chunk_data[2:4])[0]
                sample_rate = struct.unpack("<I", chunk_data[4:8])[0]
                byte_rate = struct.unpack("<I", chunk_data[8:12])[0]
                bit_depth = struct.unpack("<H", chunk_data[14:16])[0]
            elif chunk_id == b"data":
                data_size = chunk_size
            pos += 8 + chunk_size + (chunk_size & 1)
        duration = (data_size / byte_rate) if byte_rate > 0 and data_size > 0 else 0.0
        return AudioInspection(
            format_label="WAV",
            mime_type="audio/wav",
            sample_rate=sample_rate or 44100,
            bit_depth=bit_depth or 16,
            channels=channels or 2,
            duration=round(duration, 3),
        )


def _inspect_aiff(data: bytes) -> Optional[AudioInspection]:
    if len(data) < 20 or data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
        return None
    pos = 12
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        chunk_data = data[pos + 8 : pos + 8 + chunk_size]
        if chunk_id == b"COMM" and len(chunk_data) >= 18:
            channels = struct.unpack(">H", chunk_data[0:2])[0]
            num_frames = struct.unpack(">I", chunk_data[2:6])[0]
            bit_depth = struct.unpack(">H", chunk_data[6:8])[0]
            sr = int(round(_parse_ieee80(chunk_data[8:18])))
            if not math.isfinite(sr) or sr <= 0:
                sr = 44100
            duration = (num_frames / sr) if sr > 0 else 0.0
            return AudioInspection(
                format_label="AIFF",
                mime_type="audio/aiff",
                sample_rate=sr,
                bit_depth=bit_depth or 16,
                channels=channels or 2,
                duration=round(duration, 3),
            )
        pos += 8 + chunk_size + (chunk_size & 1)
    return None


def _inspect_ogg(data: bytes) -> Optional[AudioInspection]:
    if len(data) < 40 or data[:4] != b"OggS":
        return None
    idx_vorbis = data.find(b"\x01vorbis")
    if idx_vorbis != -1 and idx_vorbis + 16 <= len(data):
        channels = data[idx_vorbis + 11]
        sample_rate = struct.unpack("<I", data[idx_vorbis + 12 : idx_vorbis + 16])[0]
        return AudioInspection(
            format_label="OGG",
            mime_type="audio/ogg",
            sample_rate=sample_rate or 44100,
            bit_depth=16,
            channels=channels or 2,
            duration=0.0,
        )
    idx_opus = data.find(b"OpusHead")
    if idx_opus != -1 and idx_opus + 16 <= len(data):
        channels = data[idx_opus + 9]
        return AudioInspection(
            format_label="OPUS",
            mime_type="audio/opus",
            sample_rate=48000,
            bit_depth=24,
            channels=channels or 2,
            duration=0.0,
        )
    return None


def _inspect_mp3(data: bytes) -> Optional[AudioInspection]:
    offset = 0
    if len(data) >= 10 and data[:3] == b"ID3":
        size_bytes = data[6:10]
        tag_size = (
            ((size_bytes[0] & 0x7F) << 21)
            | ((size_bytes[1] & 0x7F) << 14)
            | ((size_bytes[2] & 0x7F) << 7)
            | (size_bytes[3] & 0x7F)
        )
        offset = 10 + tag_size
    sr_table = {
        3: [44100, 48000, 32000],
        2: [22050, 24000, 16000],
        0: [11025, 12000, 8000],
    }
    search_limit = min(len(data) - 4, offset + 16384)
    for i in range(max(0, offset), max(0, search_limit)):
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            version_bits = (data[i + 1] >> 3) & 0x03
            sr_bits = (data[i + 2] >> 2) & 0x03
            channel_mode = (data[i + 3] >> 6) & 0x03
            if version_bits in sr_table and sr_bits < 3:
                sr = sr_table[version_bits][sr_bits]
                channels = 1 if channel_mode == 3 else 2
                return AudioInspection(
                    format_label="MP3",
                    mime_type="audio/mpeg",
                    sample_rate=sr,
                    bit_depth=16,
                    channels=channels,
                    duration=0.0,
                )
    return None


def _inspect_mp4_alac(data: bytes) -> Optional[AudioInspection]:
    if len(data) < 16 or data[4:8] != b"ftyp":
        return None
    is_alac = b"alac" in data[:65536]
    sample_rate = 44100
    bit_depth = 24 if is_alac else 16
    alac_idx = data.find(b"alac")
    if alac_idx != -1 and alac_idx + 28 <= len(data):
        for probe in range(alac_idx + 4, min(len(data) - 12, alac_idx + 64)):
            maybe_sr = struct.unpack(">I", data[probe : probe + 4])[0]
            if maybe_sr in (44100, 48000, 88200, 96000, 176400, 192000):
                sample_rate = maybe_sr
                break
    return AudioInspection(
        format_label="ALAC" if is_alac else "M4A",
        mime_type="audio/mp4",
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        channels=2,
        duration=0.0,
    )


def probe_with_ffprobe(audio_bytes: bytes, ext: str) -> tuple[float, int, int]:
    """Read exact duration, sample rate, and channels via ffprobe or ffmpeg fallback."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, f"probe{ext}")
        with open(path, "wb") as f:
            f.write(audio_bytes)
        ffprobe_exe = shutil.which("ffprobe")
        if ffprobe_exe:
            try:
                res = subprocess.run(
                    [
                        ffprobe_exe,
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
                    **subprocess_hidden_kwargs(),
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

        ffmpeg_exe = find_ffmpeg_exe()
        if ffmpeg_exe:
            try:
                res = subprocess.run(
                    [ffmpeg_exe, "-hide_banner", "-i", path],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    **subprocess_hidden_kwargs(),
                )
                txt = res.stderr or ""
                dur = 0.0
                sr = 44100
                ch = 2
                dm = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
                if dm:
                    dur = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))
                sm = re.search(r"Audio:.*?(\d+)\s*Hz,\s*(mono|stereo|\d+\s*channels)", txt, re.I)
                if sm:
                    sr = int(sm.group(1))
                    ch_txt = sm.group(2).lower()
                    if ch_txt == "mono":
                        ch = 1
                    elif ch_txt == "stereo":
                        ch = 2
                if dur > 0:
                    return round(dur, 3), sr, ch
            except Exception:
                pass
    return 0.0, 44100, 2


def inspect_audio_bytes(
    data: bytes,
    filename: str,
    fallback_mime: str = "",
    fallback_duration: float = 0.0,
) -> AudioInspection:
    """Inspect binary audio payload to extract format, sample rate, bit depth, and duration."""
    inspected = (
        _inspect_flac(data)
        or _inspect_wav(data)
        or _inspect_aiff(data)
        or _inspect_ogg(data)
        or _inspect_mp4_alac(data)
        or _inspect_mp3(data)
    )

    ext = os.path.splitext(filename.lower())[1] or ".bin"
    if inspected is not None:
        if inspected.duration <= 0.0:
            if fallback_duration > 0.0:
                inspected.duration = round(fallback_duration, 3)
            else:
                dur, sr, ch = probe_with_ffprobe(data, ext)
                if dur > 0:
                    inspected.duration = dur
                if sr > 0 and inspected.sample_rate <= 0:
                    inspected.sample_rate = sr
                if ch > 0:
                    inspected.channels = ch
        return inspected

    fmt, mime = EXTENSION_MIME_MAP.get(ext, ("AUDIO", fallback_mime or "application/octet-stream"))
    dur, sr, ch = probe_with_ffprobe(data, ext)
    return AudioInspection(
        format_label=fmt,
        mime_type=mime,
        sample_rate=sr or 44100,
        bit_depth=16,
        channels=ch or 2,
        duration=round(max(0.0, dur if dur > 0 else fallback_duration), 3),
    )


def detect_image_mime(data: bytes, fallback_mime: str = "image/png") -> str:
    """Detect image MIME type from file magic bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return fallback_mime or "image/png"
