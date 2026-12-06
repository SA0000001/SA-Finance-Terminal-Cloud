"""Root analytics.py — deprecated shim. Use domain.analytics directly.

SA-59: Bu dosya eskiden domain/analytics.py'nin bayat (mojibake içeren) ~1070 satırlık bir
kopyasını taşıyordu. Tek doğruluk kaynağı domain/analytics.py'dir; burası yalnızca geriye
dönük uyumluluk için yeniden dışa aktarım yapar.
"""

import warnings

from domain.analytics import *  # noqa: F401,F403
from domain.analytics import build_analytics_payload

warnings.warn(
    "analytics.build_analytics_payload is deprecated; import from domain.analytics instead.",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = ["build_analytics_payload"]
