"""``python -m bhop_gen`` entry point."""

from __future__ import annotations

import sys

from bhop_gen.cli import main

if __name__ == "__main__":
    sys.exit(main())
