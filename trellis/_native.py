"""Private, optional scalar pricing backends."""
import os

try:
    from trellis import _crr as crr
except ImportError:
    crr = None


try:
    from trellis import _adi as adi
except ImportError:
    adi = None


def enabled():
    return os.environ.get("TRELLIS_DISABLE_NATIVE", "0") != "1"
