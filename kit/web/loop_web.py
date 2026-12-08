#!/usr/bin/env python3
"""names: old-file — the web server's name before Loopster 4.9, kept until 5.0 (RENAME.md § 3): prints the notice
and runs server.py with the same arguments (remote hubs and old scripts call this path)."""
import os, runpy, sys  # noqa: E401
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))
try:
    import aliases
    aliases.notice("loop_web.py", "server.py")
except Exception:  # an old kit layout without aliases.py: run the server anyway
    pass
sys.argv[0] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")
runpy.run_path(sys.argv[0], run_name="__main__")
