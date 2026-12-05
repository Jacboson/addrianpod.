"""Desktop entry point for addrianpod (Pure Python + Tkinter)."""

from __future__ import annotations

import atexit
import os
import signal
import sys
import tkinter as tk
from typing import Optional

from app.interface import AddrianPodWindow
from app.preview_display import HeadlessPreviewBridge


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    preview_bridge: Optional[HeadlessPreviewBridge] = None
    app: Optional[AddrianPodWindow] = None
    root: Optional[tk.Tk] = None
    stop_requested = False

    def _graceful_exit(_signum: int, _frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True
        if root is not None and app is not None:
            try:
                root.after(0, app.close)
                return
            except Exception:
                pass
        if preview_bridge is not None:
            preview_bridge.stop()
        raise SystemExit(0)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _graceful_exit)
            except Exception:
                pass

    want_preview = "--preview" in sys.argv or (
        os.name != "nt" and not os.environ.get("DISPLAY")
    )
    if want_preview and HeadlessPreviewBridge.is_available():
        web_port = int(os.environ.get("PORT", "3000"))
        preview_bridge = HeadlessPreviewBridge(width=1220, height=800, web_port=web_port)
        preview_bridge.start()
        atexit.register(preview_bridge.stop)

    if stop_requested:
        if preview_bridge is not None:
            preview_bridge.stop()
        return

    root = tk.Tk()
    app = AddrianPodWindow(root)
    if preview_bridge is not None:
        preview_bridge.attach_audio_engine(app.audio)
        root.geometry("1220x800+0+0")

    try:
        if not stop_requested:
            root.mainloop()
    finally:
        if preview_bridge is not None:
            preview_bridge.stop()


if __name__ == "__main__":
    main()
