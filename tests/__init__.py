"""Test package initializer.

Redirects ``PEBBLE_HOME`` to a temporary directory and installs the PEP 578
``.pebble`` audit guard before any backend module is imported via ``tests.*``.
"""
import os
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

os.environ.setdefault("PEBBLE_TESTING", "1")

from agent_core.runtime_paths import ensure_test_data_home  # noqa: E402

ensure_test_data_home()
