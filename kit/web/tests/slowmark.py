"""The `slow` marker for unit tests (sleeps or servers over about 2 s).

`unittest discover` runs slow tests as usual; `run.py` skips them unless it runs with --all or --slow (it sets
LOOPSTER_TESTS_SKIP_SLOW=1). Not a test module: the name does not start with `test_`.
"""
import os
import unittest


def slow(obj):
    """Mark a test method or class as slow."""
    return unittest.skipIf(os.environ.get("LOOPSTER_TESTS_SKIP_SLOW") == "1", "slow (run.py --all or --slow)")(obj)
