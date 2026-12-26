"""Protection against one form being submitted twice (double click, reload)."""

import hashlib
import json
from uuid import UUID

from django.core.cache import cache

TOKEN_FIELD = "submission_token"  # nosec B105
TOKEN_TTL_SECONDS = 3600


class SubmissionGuard:
    """Accepts the same data from one rendered form only once. Corrected data
    is a new order, even if the browser's Back button restored the old form. A
    request without a valid token is allowed, so it never costs an order."""

    def __init__(self, request, action):
        try:
            token = UUID(request.POST.get(TOKEN_FIELD, ""))
        except ValueError:
            self.key = None
        else:
            fields = {name: request.POST.getlist(name) for name in sorted(request.POST)}
            fields.pop("csrfmiddlewaretoken", None)
            digest = hashlib.sha256(json.dumps([request.path, fields]).encode()).hexdigest()
            self.key = f"submission:{action}:{token}:{digest}"

    def acquire(self):
        return self.key is None or cache.add(self.key, 1, TOKEN_TTL_SECONDS)

    def release(self):
        if self.key is not None:
            cache.delete(self.key)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        # The order was rolled back: the customer must be able to retry.
        if exc_type is not None:
            self.release()
        return False
