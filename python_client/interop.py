"""Pyodide FFI helpers for seamless Three.js, DOM, Web Audio, and IndexedDB calls."""

from __future__ import annotations

from typing import Any
import js
from pyodide.ffi import create_proxy, to_js


def js_obj(mapping: dict[str, Any]) -> Any:
    """Convert a Python dict to a plain JavaScript Object (not Map)."""
    return to_js(mapping, dict_converter=js.Object.fromEntries)


def js_arr(items: list[Any]) -> Any:
    """Convert a Python list to a JavaScript Array."""
    return to_js(items)


def three() -> Any:
    return js.THREE


def three_addons() -> Any:
    return js.THREE_ADDONS


def perf_now() -> float:
    return float(js.performance.now())
