"""Native Python audio playback engine using pygame, piezo clicker synth, and spectrum FFT."""

from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Optional
import wave

import pygame

from app.audio_inspector import subprocess_hidden_kwargs
from app.settings import DATA_DIR
from app.storage import TrackRecord

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None


class DesktopAudioEngine:
    """Plays local music files via pygame.mixer.music with clicker ticks and live spectrum bars."""

    def __init__(self, cache_dir: Optional[Path] = None) -> None:
        self.cache_dir = Path(cache_dir or (DATA_DIR / "audio_cache")).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        self.on_time_update: Optional[Callable[[float, float], None]] = None
        self.on_ended: Optional[Callable[[], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

        self._lock = threading.RLock()
        self._mixer_ready = False
        self._click_sound: Optional[pygame.mixer.Sound] = None

        self.desired_volume = 0.78
        self.current_track_id: Optional[str] = None
        self._loaded_path: Optional[str] = None
        self._duration_sec = 0.0
        self._play_offset_sec = 0.0
        self._is_playing = False
        self._is_paused = False
        self._ended_emitted = False

        # PCM waveform cache for accurate 12-band FFT visualization
        self._pcm_samples: Any = None
        self._pcm_rate = 22050
        self._smooth_bars = [0.08] * 12

        self._init_mixer()

    def _init_mixer(self) -> None:
        if self._mixer_ready:
            return
        os.environ.setdefault("SDL_NO_SIGNAL_HANDLERS", "1")
        for driver in (None, "dummy"):
            try:
                if driver:
                    os.environ["SDL_AUDIODRIVER"] = driver
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
                pygame.mixer.music.set_volume(self.desired_volume)
                self._click_sound = self._build_clicker_sound()
                self._mixer_ready = True
                return
            except Exception:
                try:
                    pygame.mixer.quit()
                except Exception:
                    pass

    def _build_clicker_sound(self) -> Optional[pygame.mixer.Sound]:
        """Synthesize the crisp Y2K piezo clicker tick (1900Hz -> 520Hz triangle wave)."""
        try:
            sample_rate = 44100
            count = int(sample_rate * 0.018)
            buf = bytearray()
            phase = 0.0
            for i in range(count):
                t = i / sample_rate
                freq = 1900.0 * ((520.0 / 1900.0) ** min(1.0, t / 0.014))
                phase += 2.0 * math.pi * freq / sample_rate
                tri = 2.0 * abs(2.0 * ((phase / (2.0 * math.pi)) % 1.0) - 1.0) - 1.0
                env = 0.14 * ((0.001 / 0.14) ** min(1.0, t / 0.016))
                val = max(-32767, min(32767, int(tri * env * 32767)))
                buf.extend(struct.pack("<hh", val, val))
            return pygame.mixer.Sound(buffer=bytes(buf))
        except Exception:
            return None

    def play_clicker_tick(self) -> None:
        if self._click_sound is not None:
            try:
                self._click_sound.play()
            except Exception:
                pass

    def set_volume(self, volume: float) -> None:
        self.desired_volume = max(0.0, min(1.0, float(volume)))
        if self._mixer_ready:
            try:
                pygame.mixer.music.set_volume(self.desired_volume)
            except Exception:
                pass

    def _prepare_playable_file(self, track: TrackRecord) -> str:
        src = Path(track.audio_path)
        if not src.is_file():
            raise FileNotFoundError(f"Audio file missing: {src}")

        ext = src.suffix.lower()
        # Native SDL_mixer formats work directly; M4A/ALAC/AAC/AIFF/OPUS/WEBM benefit from WAV caching via ffmpeg
        native_ok = ext in (".wav", ".ogg", ".flac", ".mp3")
        cached_wav = self.cache_dir / f"{track.id}.wav"

        if not native_ok:
            if cached_wav.is_file() and cached_wav.stat().st_size > 1024:
                return str(cached_wav)
            if shutil.which("ffmpeg"):
                tmp_wav = self.cache_dir / f"{track.id}.tmp.wav"
                res = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-i",
                        str(src),
                        "-ar",
                        "44100",
                        "-ac",
                        "2",
                        "-f",
                        "wav",
                        str(tmp_wav),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=45,
                    **subprocess_hidden_kwargs(),
                )
                if res.returncode == 0 and tmp_wav.is_file():
                    tmp_wav.replace(cached_wav)
                    return str(cached_wav)
                if tmp_wav.exists():
                    tmp_wav.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg is needed to decode {ext.upper()} files on this system.")

        return str(src)

    def _load_spectrum_waveform(self, track: TrackRecord, playable_path: str) -> None:
        """Decode low-rate mono PCM in background for real-time 12-band FFT bars."""
        self._pcm_samples = None
        if np is None:
            return

        def worker() -> None:
            try:
                wav_path = playable_path
                temp_file: Optional[str] = None
                if not wav_path.lower().endswith(".wav"):
                    if not shutil.which("ffmpeg"):
                        return
                    fd, temp_file = tempfile.mkstemp(suffix=".wav")
                    os.close(fd)
                    res = subprocess.run(
                        [
                            "ffmpeg",
                            "-y",
                            "-loglevel",
                            "error",
                            "-i",
                            playable_path,
                            "-ac",
                            "1",
                            "-ar",
                            "22050",
                            "-f",
                            "wav",
                            temp_file,
                        ],
                        capture_output=True,
                        timeout=25,
                        **subprocess_hidden_kwargs(),
                    )
                    if res.returncode != 0:
                        os.unlink(temp_file)
                        return
                    wav_path = temp_file

                with wave.open(wav_path, "rb") as wf:
                    sr = wf.getframerate()
                    ch = wf.getnchannels()
                    sw = wf.getsampwidth()
                    raw = wf.readframes(wf.getnframes())

                if temp_file and os.path.exists(temp_file):
                    os.unlink(temp_file)

                if sw == 2:
                    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                elif sw == 1:
                    arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                else:
                    return
                if ch > 1:
                    arr = arr.reshape(-1, ch).mean(axis=1)

                with self._lock:
                    if self.current_track_id == track.id:
                        self._pcm_samples = arr
                        self._pcm_rate = sr
                        if self._duration_sec <= 0 and sr > 0:
                            self._duration_sec = len(arr) / float(sr)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def play_track(self, track: TrackRecord) -> None:
        self._init_mixer()
        if not self._mixer_ready:
            raise RuntimeError("Audio mixer unavailable")

        playable_path = self._prepare_playable_file(track)
        with self._lock:
            self.current_track_id = track.id
            self._loaded_path = playable_path
            self._duration_sec = float(track.duration or 0.0)
            self._play_offset_sec = 0.0
            self._ended_emitted = False

            pygame.mixer.music.load(playable_path)
            pygame.mixer.music.set_volume(self.desired_volume)
            pygame.mixer.music.play(loops=0, start=0.0)
            self._is_playing = True
            self._is_paused = False

        self._load_spectrum_waveform(track, playable_path)

    def pause(self) -> None:
        with self._lock:
            if self._mixer_ready and self._is_playing:
                self._play_offset_sec = self.get_current_time()
                pygame.mixer.music.pause()
                self._is_playing = False
                self._is_paused = True

    def resume(self) -> None:
        with self._lock:
            if self._mixer_ready:
                if self._is_paused:
                    pygame.mixer.music.unpause()
                    self._is_playing = True
                    self._is_paused = False
                elif self._loaded_path:
                    pygame.mixer.music.play(loops=0, start=max(0.0, self._play_offset_sec))
                    self._is_playing = True
                    self._is_paused = False

    def stop(self) -> None:
        with self._lock:
            if self._mixer_ready:
                pygame.mixer.music.stop()
            self._is_playing = False
            self._is_paused = False
            self._play_offset_sec = 0.0
            self._ended_emitted = False

    def seek_to(self, seconds: float) -> None:
        with self._lock:
            if not self._mixer_ready or not self._loaded_path:
                return
            target = max(0.0, float(seconds))
            if self._duration_sec > 0:
                target = min(self._duration_sec, target)
            self._play_offset_sec = target
            self._ended_emitted = False
            try:
                pygame.mixer.music.play(loops=0, start=target)
                if not self._is_playing:
                    pygame.mixer.music.pause()
                    self._is_paused = True
                else:
                    self._is_paused = False
            except Exception:
                # Some MP3/OGG encoders reject arbitrary start offset; fall back to set_pos
                try:
                    pygame.mixer.music.play()
                    pygame.mixer.music.set_pos(target)
                    if not self._is_playing:
                        pygame.mixer.music.pause()
                except Exception:
                    pass

    def get_current_time(self) -> float:
        with self._lock:
            if not self._mixer_ready:
                return self._play_offset_sec
            if not self._is_playing:
                return self._play_offset_sec
            pos_ms = pygame.mixer.music.get_pos()
            if pos_ms < 0:
                return self._play_offset_sec
            cur = self._play_offset_sec + (pos_ms / 1000.0)
            if self._duration_sec > 0:
                cur = min(self._duration_sec, cur)
            return cur

    def poll(self) -> None:
        """Called periodically from the UI loop to emit time updates and track-end events."""
        cur = 0.0
        dur = 0.0
        emit_tu = False
        emit_end = False

        with self._lock:
            if not self._mixer_ready or not self._is_playing:
                return
            busy = pygame.mixer.music.get_busy()
            cur = self.get_current_time()
            dur = self._duration_sec
            if busy:
                emit_tu = True
            elif not self._ended_emitted:
                self._is_playing = False
                self._ended_emitted = True
                emit_end = True

        if emit_tu and self.on_time_update:
            self.on_time_update(cur, dur)
        if emit_end and self.on_ended:
            self.on_ended()

    def get_spectrum_bars(self, bar_count: int = 12) -> list[float]:
        with self._lock:
            if not self._is_playing:
                self._smooth_bars = [max(0.08, b * 0.82) for b in self._smooth_bars]
                return list(self._smooth_bars)

            cur = self.get_current_time()
            samples = self._pcm_samples
            sr = self._pcm_rate

        if np is not None and samples is not None and sr > 0:
            center = int(cur * sr)
            win = 512
            if 0 <= center and center + win < len(samples):
                chunk = samples[center : center + win] * np.hanning(win)
                spec = np.abs(np.fft.rfft(chunk))
                usable = min(len(spec), 64)
                step = max(1, usable // bar_count)
                bars: list[float] = []
                for i in range(bar_count):
                    seg = spec[i * step : (i + 1) * step]
                    mag = float(np.mean(seg)) if len(seg) else 0.0
                    norm = max(0.08, min(1.0, mag / 32.0))
                    self._smooth_bars[i] = self._smooth_bars[i] * 0.45 + norm * 0.55
                    bars.append(self._smooth_bars[i])
                return bars

        # Harmonic fallback when PCM spectrum is still decoding
        t = time.perf_counter()
        bars = []
        for i in range(bar_count):
            val = 0.28 + 0.38 * abs(math.sin(t * (3.6 + i * 0.45) + i * 0.7))
            self._smooth_bars[i] = self._smooth_bars[i] * 0.5 + val * 0.5
            bars.append(self._smooth_bars[i])
        return bars

    def clear_track_cache(self, track_id: str) -> None:
        cached = self.cache_dir / f"{track_id}.wav"
        if cached.exists():
            try:
                cached.unlink()
            except OSError:
                pass

    def dispose(self) -> None:
        self.stop()
        if self._mixer_ready:
            try:
                pygame.mixer.quit()
            except Exception:
                pass
            self._mixer_ready = False
