"""Permet `python3 -m plume` (équivalent de la commande `plume`)."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
