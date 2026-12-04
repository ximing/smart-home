"""Bearer token check for every HTTP request."""

from __future__ import annotations

import hmac

WWW_AUTHENTICATE = 'Bearer realm="smart-home"'


def is_authorized(authorization: str | None, expected: str) -> bool:
    """True only for `Bearer <token>` when the token matches.

    Missing, empty, wrong scheme, and mismatch are all unauthorized.
    Comparison uses hmac.compare_digest on the raw token bytes.
    """
    if not isinstance(authorization, str) or not isinstance(expected, str):
        return False
    if expected == "":
        return False
    scheme, separator, provided = authorization.partition(" ")
    if scheme != "Bearer" or separator != " " or provided == "":
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
