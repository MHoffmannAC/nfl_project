import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The repo's `streamlit/` folder (the app's pages) is a package too. Pytest puts the
# repo root first on sys.path, so import the real Streamlit library once without it;
# later imports reuse the cached module.
_path = sys.path[:]
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != ROOT]
import streamlit  # noqa: E402, F401

sys.path[:] = _path

# Same import path as streamlit_app.py, so tests can import `sources.<module>`
sys.path.append(str(ROOT / "streamlit"))
