"""Compatibility name for the installed adapter's claude_activity implementation."""
import sys
from .adapters import claude_activity as _implementation

sys.modules[__name__] = _implementation
