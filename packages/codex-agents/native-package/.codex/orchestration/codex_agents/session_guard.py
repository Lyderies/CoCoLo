"""Compatibility name for the installed adapter's session_guard implementation."""
import sys
from .adapters import session_guard as _implementation

sys.modules[__name__] = _implementation
