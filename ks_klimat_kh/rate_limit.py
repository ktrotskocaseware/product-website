import math
import time
from dataclasses import dataclass
from ipaddress import ip_address

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render


@dataclass(frozen=True)
class RateLimitResult:
    limited: bool
    retry_after: int = 0


def get_client_ip(request):
    """Return the client's IP address, or None when it is not known.

    Each proxy appends the address it received the request from, so only the
    rightmost TRUSTED_PROXY_COUNT entries of X-Forwarded-For are ours. Anything
    further left was sent by the client and can be forged."""
    candidate = request.META.get("REMOTE_ADDR", "")
    if settings.USE_X_FORWARDED_FOR and settings.TRUST_PROXY_HEADERS:
        forwarded = [item.strip() for item in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
        if len(forwarded) >= settings.TRUSTED_PROXY_COUNT:
            candidate = forwarded[-settings.TRUSTED_PROXY_COUNT] or candidate
    try:
        return str(ip_address(candidate))
    except ValueError:
        return None


def _rate_key(request, action):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"rl:{action}:user:{user.pk}"
    return f"rl:{action}:ip:{get_client_ip(request) or 'unknown'}"


def check_rate_limit(request, action):
    if not getattr(settings, "RATE_LIMITING_ENABLED", True):
        return RateLimitResult(False)
    limits = getattr(settings, "RATE_LIMITS", {})
    config = limits.get(action)
    if not config:
        return RateLimitResult(False)
    limit = int(config.get("limit", 0))
    window = int(config.get("window", 0))
    if limit <= 0 or window <= 0:
        return RateLimitResult(False)

    key = _rate_key(request, action)
    reset_key = f"{key}:reset"
    now = time.time()
    if cache.add(key, 1, window):
        cache.set(reset_key, now + window, window)
        return RateLimitResult(False)
    try:
        current = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        cache.set(reset_key, now + window, window)
        return RateLimitResult(False)

    if current > limit:
        reset_at = cache.get(reset_key) or (now + window)
        return RateLimitResult(True, max(1, math.ceil(reset_at - now)))
    return RateLimitResult(False)


def is_rate_limited(request, action):
    return check_rate_limit(request, action).limited


def rate_limited_response(request, result):
    response = render(request, "errors/429.html", {"retry_after": result.retry_after}, status=429)
    response["Retry-After"] = str(result.retry_after)
    return response
