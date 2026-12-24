"""Backwards-compatible entry point: ``python maker.py URL`` == ``miscoshorts URL``."""

from semente.interfaces.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
