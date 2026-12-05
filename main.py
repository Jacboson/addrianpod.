"""Desktop entry point for addrianpod (Pure Python + Tkinter)."""

from __future__ import annotations

import os
import signal
import tkinter as tk

from app.interface import AddrianPodWindow


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    app = AddrianPodWindow(root)

    def _graceful_exit(_signum: int, _frame: object) -> None:
        try:
            root.after(0, app.close)
        except Exception:
            pass

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _graceful_exit)
            except Exception:
                pass

    root.mainloop()


if __name__ == "__main__":
    main()
