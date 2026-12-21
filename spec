#!/usr/bin/env python3
"""Convenience wrapper for scripts/spec_cli.py."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

import spec_cli  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(spec_cli.main())
