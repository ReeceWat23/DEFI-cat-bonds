"""
Local dev server for the bond API. The app itself is ui/api/index.py (also the
Vercel function, routes under /api, with the on-chain check). This file only
runs it, so there is one set of routes:

    python3 api/server.py        # same as: python3 ui/api/index.py  -> :5001
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui", "api"))
from index import app  # noqa: E402,F401

if __name__ == "__main__":
    app.run(port=5001, debug=True)
