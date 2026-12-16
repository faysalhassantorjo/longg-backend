"""DRF throttles that degrade gracefully when the cache backend is down."""

import logging

from rest_framework.throttling import ScopedRateThrottle

logger = logging.getLogger(__name__)


class ResilientScopedRateThrottle(ScopedRateThrottle):
    """ScopedRateThrottle that allows the request if the cache backend fails.

    Matches the project's safe_cache_* philosophy: rate limiting is a
    protection layer, not a reason to take the API down with Redis.
    """

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception as exc:
            logger.warning(f"Throttle check failed ({exc}); allowing request.")
            return True
