"""TrustSeller V2 backend: a local HTTP adapter around the unmodified V1 seller.

Standard library only. Nothing here prices, accepts or walks away: every seller decision comes from ``src/seller.py``
and every deal and violation comes from the official referee (``ps2-selling-to-machines/harness.py``)."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True      # the official kit directory must stay free of __pycache__
