"""IndexedDB offline track, cover, and OS-snapshot cache written in Python (Pyodide)."""

from __future__ import annotations

import asyncio
from typing import Any, Optional
import js
from pyodide.ffi import create_proxy

from python_client.interop import js_arr, js_obj


DB_NAME = "addrianpod-offline-db"
DB_VERSION = 1
TRACKS_STORE = "tracks"
MEDIA_STORE = "media"
META_STORE = "meta"


def _open_db() -> asyncio.Future[Any]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[Any] = loop.create_future()
    req = js.indexedDB.open(DB_NAME, DB_VERSION)

    def on_upgrade(_e: Any) -> None:
        db = req.result
        if not db.objectStoreNames.contains(TRACKS_STORE):
            db.createObjectStore(TRACKS_STORE, js_obj({"keyPath": "id"}))
        if not db.objectStoreNames.contains(MEDIA_STORE):
            db.createObjectStore(MEDIA_STORE, js_obj({"keyPath": "id"}))
        if not db.objectStoreNames.contains(META_STORE):
            db.createObjectStore(META_STORE, js_obj({"keyPath": "key"}))

    def on_success(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_result(req.result)

    def on_error(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_exception(RuntimeError(str(req.error or "IndexedDB open error")))

    p_upg = create_proxy(on_upgrade)
    p_suc = create_proxy(on_success)
    p_err = create_proxy(on_error)

    def cleanup() -> None:
        req.onupgradeneeded = None
        req.onsuccess = None
        req.onerror = None
        p_upg.destroy()
        p_suc.destroy()
        p_err.destroy()

    req.onupgradeneeded = p_upg
    req.onsuccess = p_suc
    req.onerror = p_err
    return fut


def _await_tx(tx: Any) -> asyncio.Future[None]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[None] = loop.create_future()

    def on_done(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_result(None)

    def on_err(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_exception(RuntimeError(str(tx.error or "IndexedDB tx error")))

    p_done = create_proxy(on_done)
    p_err = create_proxy(on_err)

    def cleanup() -> None:
        tx.oncomplete = None
        tx.onerror = None
        p_done.destroy()
        p_err.destroy()

    tx.oncomplete = p_done
    tx.onerror = p_err
    return fut


def _await_req(req: Any) -> asyncio.Future[Any]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[Any] = loop.create_future()

    def on_suc(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_result(req.result)

    def on_err(_e: Any) -> None:
        cleanup()
        if not fut.done():
            fut.set_exception(RuntimeError(str(req.error or "IndexedDB request error")))

    p_suc = create_proxy(on_suc)
    p_err = create_proxy(on_err)

    def cleanup() -> None:
        req.onsuccess = None
        req.onerror = None
        p_suc.destroy()
        p_err.destroy()

    req.onsuccess = p_suc
    req.onerror = p_err
    return fut


async def cache_tracks_snapshot(tracks: list[dict[str, Any]], os_state: dict[str, Any]) -> None:
    try:
        db = await _open_db()
        tx = db.transaction(js_arr([TRACKS_STORE, META_STORE]), "readwrite")
        track_store = tx.objectStore(TRACKS_STORE)
        track_store.clear()
        for track in tracks:
            track_store.put(js_obj(track))
        tx.objectStore(META_STORE).put(js_obj({"key": "osState", "value": os_state}))
        await _await_tx(tx)
        db.close()
    except Exception:
        pass


async def cache_track_blobs(track_id: str, audio_blob: Any, cover_blob: Any) -> None:
    try:
        db = await _open_db()
        tx = db.transaction(MEDIA_STORE, "readwrite")
        tx.objectStore(MEDIA_STORE).put(
            js_obj({"id": track_id, "audioBlob": audio_blob, "coverBlob": cover_blob})
        )
        await _await_tx(tx)
        db.close()
    except Exception:
        pass


async def remove_cached_track(track_id: str) -> None:
    try:
        db = await _open_db()
        tx = db.transaction(js_arr([TRACKS_STORE, MEDIA_STORE]), "readwrite")
        tx.objectStore(TRACKS_STORE).delete(track_id)
        tx.objectStore(MEDIA_STORE).delete(track_id)
        await _await_tx(tx)
        db.close()
    except Exception:
        pass


async def get_cached_media(track_id: str) -> Optional[Any]:
    try:
        db = await _open_db()
        tx = db.transaction(MEDIA_STORE, "readonly")
        req = tx.objectStore(MEDIA_STORE).get(track_id)
        res = await _await_req(req)
        db.close()
        return res if res else None
    except Exception:
        return None


async def load_offline_snapshot() -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    try:
        db = await _open_db()
        tx = db.transaction(js_arr([TRACKS_STORE, META_STORE]), "readonly")
        tracks_req = tx.objectStore(TRACKS_STORE).getAll()
        state_req = tx.objectStore(META_STORE).get("osState")
        await _await_tx(tx)
        raw_tracks = tracks_req.result.to_py() if tracks_req.result else []
        raw_tracks.sort(key=lambda t: float(t.get("created_at", 0) or 0))
        state_entry = state_req.result.to_py() if state_req.result else None
        os_state = state_entry.get("value") if isinstance(state_entry, dict) else None
        db.close()
        return raw_tracks, os_state
    except Exception:
        return [], None
