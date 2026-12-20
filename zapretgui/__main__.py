"""Entry point. Self-elevates to administrator (UAC) when needed."""
from __future__ import annotations

import os
import sys


def main() -> int:
    # add project root to path
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    if root not in sys.path:
        sys.path.insert(0, root)

    from . import winutil

    zapret_dir = None
    args = [a for a in sys.argv[1:]]
    if args and not args[0].startswith("-"):
        zapret_dir = args[0]

    # self-elevate on Windows if not admin (service management requires it)
    if winutil.is_windows() and not winutil.is_admin() and os.environ.get("ZAPRETGUI_NO_ELEVATE") != "1":
        # re-exec elevated via UAC.  For a frozen exe use the exe itself; for
        # source / portable embedded-Python runs launch ZapretGUI.pyw with
        # pythonw ("-m zapretgui" is unreliable with embedded Python _pth).
        import ctypes

        if getattr(sys, "frozen", False):
            pyw = sys.executable
            params = f'"{zapret_dir}"' if zapret_dir else ""
            cwd = os.path.dirname(os.path.abspath(sys.executable))
        else:
            pyw = winutil._pythonw()
            entry = os.path.join(root, "ZapretGUI.pyw")
            if os.path.isfile(entry):
                params = f'"{entry}"'
            else:
                params = "-m zapretgui"
            if zapret_dir:
                params += f' "{zapret_dir}"'
            cwd = root
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", pyw, params, cwd, 1)
            if int(rc) > 32:
                return 0
        except Exception:
            pass
        # fall through and run unelevated (admin-only actions will report errors)

    from .gui import run

    return run(zapret_dir)


if __name__ == "__main__":
    raise SystemExit(main())
