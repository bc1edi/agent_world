"""Version metadata for agent_world."""
from pathlib import Path

__version__ = "0.1.0"
PROTOCOL_VERSION = 2

_VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
if _VERSION_FILE.exists():
    _text = _VERSION_FILE.read_text(encoding="utf-8").strip()
    if _text:
        __version__ = _text
