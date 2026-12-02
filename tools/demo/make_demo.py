#!/usr/bin/env python3
"""Thin wrapper: the demo generator lives in kit/demo/make_demo.py (installed into <kit home>/demo/, used by
`loop-kit demo`). Same arguments, e.g. `python3 -B tools/demo/make_demo.py --out /tmp/loop-demo`."""
import os
import runpy
import sys

sys.argv[0] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "kit", "demo", "make_demo.py")
runpy.run_path(sys.argv[0], run_name="__main__")
