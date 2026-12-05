"""Pure-Python asset bundler and static build script for addrianpod."""

from __future__ import annotations

import compileall
from pathlib import Path
import shutil


ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
PUBLIC_DIR = ROOT_DIR / "public"
CLIENT_DIR = ROOT_DIR / "python_client"
DIST_DIR = ROOT_DIR / "dist"


PYODIDE_FILES = [
    "pyodide.mjs",
    "pyodide.asm.js",
    "pyodide.asm.wasm",
    "pyodide-lock.json",
    "python_stdlib.zip",
]

THREE_FILES = [
    ("build/three.module.js", "build/three.module.js"),
    ("build/three.core.js", "build/three.core.js"),
    ("examples/jsm/environments/RoomEnvironment.js", "examples/jsm/environments/RoomEnvironment.js"),
    ("examples/jsm/lights/RectAreaLightUniformsLib.js", "examples/jsm/lights/RectAreaLightUniformsLib.js"),
    ("examples/jsm/lights/RectAreaLightTexturesLib.js", "examples/jsm/lights/RectAreaLightTexturesLib.js"),
]


def ensure_vendor_assets() -> None:
    """Copy vendored Pyodide and Three.js ESM files from node_modules into static/vendor."""
    pyodide_src = ROOT_DIR / "node_modules" / "pyodide"
    pyodide_dst = STATIC_DIR / "vendor" / "pyodide"
    if pyodide_src.exists():
        pyodide_dst.mkdir(parents=True, exist_ok=True)
        for name in PYODIDE_FILES:
            src = pyodide_src / name
            dst = pyodide_dst / name
            if src.exists() and (not dst.exists() or src.stat().st_size != dst.stat().st_size):
                shutil.copy2(src, dst)

    three_src = ROOT_DIR / "node_modules" / "three"
    three_dst = STATIC_DIR / "vendor" / "three"
    if three_src.exists():
        for rel_src, rel_dst in THREE_FILES:
            src = three_src / rel_src
            dst = three_dst / rel_dst
            if src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists() or src.stat().st_size != dst.stat().st_size:
                    shutil.copy2(src, dst)


def build_dist() -> None:
    """Verify Python compilation and emit production static assets into dist/."""
    ensure_vendor_assets()

    ok_backend = compileall.compile_dir(str(ROOT_DIR / "python_app"), quiet=1)
    if not ok_backend:
        raise RuntimeError("Python syntax check failed in python_app")

    if CLIENT_DIR.exists():
        ok_client = compileall.compile_dir(str(CLIENT_DIR), quiet=1)
        if not ok_client:
            raise RuntimeError("Python syntax check failed in python_client")

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    index_file = ROOT_DIR / "index.html"
    if index_file.exists():
        shutil.copy2(index_file, DIST_DIR / "index.html")

    if PUBLIC_DIR.exists():
        shutil.copytree(PUBLIC_DIR, DIST_DIR, dirs_exist_ok=True)

    if STATIC_DIR.exists():
        shutil.copytree(STATIC_DIR, DIST_DIR / "static", dirs_exist_ok=True)

    if CLIENT_DIR.exists():
        shutil.copytree(
            CLIENT_DIR,
            DIST_DIR / "python_client",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            dirs_exist_ok=True,
        )

    sw_file = STATIC_DIR / "sw.js"
    if sw_file.exists():
        shutil.copy2(sw_file, DIST_DIR / "sw.js")

    manifest_file = STATIC_DIR / "manifest.webmanifest"
    if manifest_file.exists():
        shutil.copy2(manifest_file, DIST_DIR / "manifest.webmanifest")

    print("addrianpod Python build succeeded -> dist/")


if __name__ == "__main__":
    build_dist()
