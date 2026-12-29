from __future__ import annotations

import sys

if sys.version_info < (3, 13):
    raise RuntimeError("Python 3.13 or newer is required.")

from open_workshop_access.app import app
