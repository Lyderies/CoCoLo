"""Compatibility name for the installed adapter's claude_host implementation."""
import sys
from .adapters import claude_host as _implementation

sys.modules[__name__] = _implementation
