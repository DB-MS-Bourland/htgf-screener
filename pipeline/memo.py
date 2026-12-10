"""Let ``python3 -m pipeline.memo`` run from the repository root.

The installable package lives in ``pipeline/pipeline``. From the repository
root, Python binds the name ``pipeline`` to this directory.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_INNER = Path(__file__).resolve().parent / "pipeline" / "memo.py"
_spec = importlib.util.spec_from_file_location("_screening_memo", _INNER)
if _spec is None or _spec.loader is None:
    raise ImportError(f"missing memo implementation: {_INNER}")
_mod = importlib.util.module_from_spec(_spec)
sys.modules["_screening_memo"] = _mod
_spec.loader.exec_module(_mod)

if __name__ == "__main__":
    raise SystemExit(_mod.main())
