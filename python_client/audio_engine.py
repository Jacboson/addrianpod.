"""High-resolution Web Audio API playback engine & piezo clicker synth in Python (Pyodide)."""

from __future__ import annotations

import asyncio
import math
from typing import Any, Callable, Optional
import js
from pyodide.ffi import create_proxy

from python_client.offline_cache import cache_track_blobs, get_cached_media


class HighResAudioEngine:
    def __init__(self) -> None:
        self.audio_el = js.Audio.new()
        self.audio_el.crossOrigin = "anonymous"
        self.audio_el.preload = "auto"

        self.ctx: Optional[Any] = None
        self.source_node: Optional[Any] = None
        self.gain_node: Optional[Any] = None
        self.analyser: Optional[Any] = None
        self.freq_bins = js.Uint8Array.new(64)
        self.active_object_url: Optional[str] = None
        self.current_track_id: Optional[str] = None
        self.desired_volume = 0.78

        self.on_time_update: Optional[Callable[[float, float], None]] = None
        self.on_ended: Optional[Callable[[], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

        self._proxies: list[tuple[str, Any]] = []
        self._bind_events()

    def _bind_events(self) -> None:
        def on_tu(_e: Any) -> None:
            if self.on_time_update:
                cur = float(self.audio_el.currentTime or 0.0)
                raw_dur = self.audio_el.duration
                dur = float(raw_dur) if raw_dur is not None and math.isfinite(float(raw_dur)) else 0.0
                self.on_time_update(cur, dur)

        def on_end(_e: Any) -> None:
            if self.on_ended:
                self.on_ended()

        def on_err(_e: Any) -> None:
            if self.on_error:
                self.on_error("Unable to decode this audio format in this browser.")

        for ev, fn in (("timeupdate", on_tu), ("ended", on_end), ("error", on_err)):
            p = create_proxy(fn)
            self._proxies.append((ev, p))
            self.audio_el.addEventListener(ev, p)

    def _ensure_audio_context(self) -> Any:
        if self.ctx is None:
            audio_ctx_cls = getattr(js.window, "AudioContext", None) or getattr(js.window, "webkitAudioContext")
            self.ctx = audio_ctx_cls.new()
            self.gain_node = self.ctx.createGain()
            self.gain_node.gain.value = self.desired_volume
            self.analyser = self.ctx.createAnalyser()
            self.analyser.fftSize = 128
            self.analyser.smoothingTimeConstant = 0.78
            self.freq_bins = js.Uint8Array.new(int(self.analyser.frequencyBinCount))

            self.source_node = self.ctx.createMediaElementSource(self.audio_el)
            self.source_node.connect(self.analyser)
            self.analyser.connect(self.gain_node)
            self.gain_node.connect(self.ctx.destination)

        if self.ctx.state == "suspended":
            self.ctx.resume()
        return self.ctx

    def set_volume(self, volume: float) -> None:
        self.desired_volume = max(0.0, min(1.0, float(volume)))
        if self.gain_node is not None and self.ctx is not None:
            self.gain_node.gain.setTargetAtTime(self.desired_volume, self.ctx.currentTime, 0.015)
        else:
            self.audio_el.volume = self.desired_volume

    def seek_to(self, seconds: float) -> None:
        raw_dur = self.audio_el.duration
        if raw_dur is not None and math.isfinite(float(raw_dur)) and float(raw_dur) > 0:
            dur = float(raw_dur)
            self.audio_el.currentTime = max(0.0, min(dur, float(seconds)))

    async def play_track(self, track: dict[str, Any]) -> None:
        self._ensure_audio_context()
        track_id = str(track["id"])

        if self.current_track_id != track_id:
            if self.active_object_url:
                js.URL.revokeObjectURL(self.active_object_url)
                self.active_object_url = None

            cached = await get_cached_media(track_id)
            if cached is not None and getattr(cached, "audioBlob", None):
                self.active_object_url = js.URL.createObjectURL(cached.audioBlob)
                self.audio_el.src = self.active_object_url
            else:
                self.audio_el.src = str(track["audio_url"])
                asyncio.ensure_future(self._warm_cache_from_server(track))

            self.current_track_id = track_id
            self.audio_el.currentTime = 0

        await self.audio_el.play()

    async def _warm_cache_from_server(self, track: dict[str, Any]) -> None:
        try:
            audio_res = await js.fetch(str(track["audio_url"]))
            if not audio_res.ok:
                return
            audio_blob = await audio_res.blob()
            cover_blob = None
            cover_url = track.get("cover_url")
            if cover_url:
                cov_res = await js.fetch(str(cover_url))
                if cov_res.ok:
                    cover_blob = await cov_res.blob()
            await cache_track_blobs(str(track["id"]), audio_blob, cover_blob)
        except Exception:
            pass

    def pause(self) -> None:
        self.audio_el.pause()

    async def resume(self) -> None:
        self._ensure_audio_context()
        if self.audio_el.src:
            await self.audio_el.play()

    def stop(self) -> None:
        self.audio_el.pause()
        self.audio_el.currentTime = 0

    def get_spectrum_bars(self, bar_count: int = 12) -> list[float]:
        bars = [0.08] * bar_count
        if self.analyser is None or bool(self.audio_el.paused):
            return bars
        self.analyser.getByteFrequencyData(self.freq_bins)
        usable = min(int(self.freq_bins.length), 44)
        step = max(1, usable // bar_count)
        for i in range(bar_count):
            total = 0.0
            for j in range(step):
                idx = min(usable - 1, i * step + j)
                total += float(self.freq_bins[idx] or 0)
            bars[i] = max(0.08, min(1.0, total / (step * 235.0)))
        return bars

    def play_clicker_tick(self) -> None:
        try:
            ctx = self._ensure_audio_context()
            now = float(ctx.currentTime)
            osc = ctx.createOscillator()
            click_gain = ctx.createGain()
            osc.type = "triangle"
            osc.frequency.setValueAtTime(1900, now)
            osc.frequency.exponentialRampToValueAtTime(520, now + 0.014)

            click_gain.gain.setValueAtTime(0.085, now)
            click_gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.016)

            osc.connect(click_gain)
            click_gain.connect(ctx.destination)
            osc.start(now)
            osc.stop(now + 0.018)
        except Exception:
            pass

    def dispose(self) -> None:
        self.audio_el.pause()
        for ev, p in self._proxies:
            self.audio_el.removeEventListener(ev, p)
            p.destroy()
        self._proxies.clear()
        if self.active_object_url:
            js.URL.revokeObjectURL(self.active_object_url)
            self.active_object_url = None
        if self.ctx is not None:
            self.ctx.close()
            self.ctx = None


async def probe_audio_duration(file_obj: Any) -> float:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[float] = loop.create_future()
    url = js.URL.createObjectURL(file_obj)
    temp = js.document.createElement("audio")
    temp.preload = "metadata"

    def finish(val: float) -> None:
        if fut.done():
            return
        temp.onloadedmetadata = None
        temp.onerror = None
        p_meta.destroy()
        p_err.destroy()
        p_to.destroy()
        js.URL.revokeObjectURL(url)
        valid = float(val) if math.isfinite(float(val)) and float(val) > 0 else 0.0
        fut.set_result(valid)

    p_meta = create_proxy(lambda _e: finish(float(temp.duration or 0.0)))
    p_err = create_proxy(lambda _e: finish(0.0))
    p_to = create_proxy(lambda: finish(0.0))

    temp.onloadedmetadata = p_meta
    temp.onerror = p_err
    js.setTimeout(p_to, 2500)
    temp.src = url
    return await fut
