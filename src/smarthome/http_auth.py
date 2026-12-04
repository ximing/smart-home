"""Bearer token check for every HTTP request."""

from __future__ import annotations

import hmac

WWW_AUTHENTICATE = 'Bearer realm="smart-home"'


def bearer_value(authorization: str | None) -> str | None:
    """Token from `Bearer <token>`. Missing or empty scheme parts are None."""
    if not isinstance(authorization, str):
        return None
    scheme, separator, provided = authorization.partition(" ")
    if scheme != "Bearer" or separator != " " or provided == "":
        return None
    return provided


def is_authorized(authorization: str | None, expected: str) -> bool:
    """True only for `Bearer <token>` when the token matches.

    Missing, empty, wrong scheme, and mismatch are all unauthorized.
    Comparison uses hmac.compare_digest on the raw token bytes.
    """
    if not isinstance(expected, str) or expected == "":
        return False
    provided = bearer_value(authorization)
    if provided is None:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
