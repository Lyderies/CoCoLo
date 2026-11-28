"""Compatibility name for the installed adapter's codex_activity implementation."""
import sys
from .adapters import codex_activity as _implementation

sys.modules[__name__] = _implementation
