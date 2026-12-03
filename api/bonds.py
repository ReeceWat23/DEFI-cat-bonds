"""
Shim: the bond store client lives in ui/api/_bonds.py, the only copy, because
that is the directory Vercel deploys (project root = ui/). Scripts and tests
here keep doing `import bonds`; this loads the real module under that name.
"""
import importlib.util
import os
import sys

_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui", "api", "_bonds.py")
_spec = importlib.util.spec_from_file_location("bonds", _path)
_module = importlib.util.module_from_spec(_spec)
sys.modules[__name__] = _module   # `import bonds` now returns the real module
_spec.loader.exec_module(_module)
