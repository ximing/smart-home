"""Authorization-code + PKCE against the shared Keycloak. One issuer per process."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from aiohttp import ClientSession, web
from yarl import URL

from smarthome.miot_session import app_log

SESSION_COOKIE = "sh_session"
TXN_COOKIE = "sh_oidc"
SESSION_DAYS = 14


def oidc_settings() -> dict | None:
    names = (
        "OIDC_ISSUER",
        "OIDC_CLIENT_ID",
        "OIDC_CLIENT_SECRET",
        "OIDC_REDIRECT_URI",
        "OIDC_AUDIENCE",
        "WEB_ORIGIN",
    )
    values = {name: os.environ.get(name, "").strip() for name in names}
    if any(value == "" for value in values.values()):
        return None
    issuer = values["OIDC_ISSUER"].rstrip("/")
    origin = values["WEB_ORIGIN"].rstrip("/")
    if not issuer.startswith("https://") or " " in issuer:
        return None
    if not origin.startswith("https://") and not origin.startswith("http://localhost:"):
        return None
    values["OIDC_ISSUER"] = issuer
    values["WEB_ORIGIN"] = origin
    return values


def _secure(origin: str) -> bool:
    return origin.startswith("https://")


def _cookie(name: str, value: str, origin: str, max_age: int) -> dict:
    return {
        name: value,
        "max_age": max_age,
        "httponly": True,
        "secure": _secure(origin),
        "samesite": "Lax",
        "path": "/",
    }


def status_body() -> dict:
    return {"enabled": oidc_settings() is not None}


async def _discovery(app: web.Application, issuer: str) -> dict:
    cached = app.get("oidc_discovery")
    if isinstance(cached, dict) and cached.get("issuer") == issuer:
        return cached
    session: ClientSession = app["http"]
    async with session.get(f"{issuer}/.well-known/openid-configuration") as response:
        if response.status != 200:
            raise RuntimeError("discovery")
        data = await response.json(content_type=None)
    if not isinstance(data, dict):
        raise RuntimeError("discovery")
    data["issuer"] = issuer
    app["oidc_discovery"] = data
    return data


async def _key(app: web.Application, jwks_uri: str, token: str):
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if not isinstance(kid, str) or kid == "":
        raise RuntimeError("kid")
    session: ClientSession = app["http"]
    async with session.get(jwks_uri) as response:
        if response.status != 200:
            raise RuntimeError("jwks")
        payload = await response.json(content_type=None)
    if not isinstance(payload, dict):
        raise RuntimeError("jwks")
    for item in payload.get("keys") or []:
        if isinstance(item, dict) and item.get("kid") == kid:
            return jwt.PyJWK.from_dict(item).key
    raise RuntimeError("kid")


def _claims(token: str, key, issuer: str, audience: str) -> dict:
    decoded = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        audience=audience,
        issuer=issuer,
        options={"require": ["exp", "sub", "iss", "aud"]},
    )
    if not isinstance(decoded, dict) or not isinstance(decoded.get("sub"), str):
        raise RuntimeError("claims")
    return decoded


async def begin(request: web.Request) -> web.Response:
    settings = oidc_settings()
    pool = request.app.get("db")
    if settings is None or pool is None:
        raise web.HTTPFound(f"{(settings or {}).get('WEB_ORIGIN', '')}/?error=oidc")
    try:
        doc = await _discovery(request.app, settings["OIDC_ISSUER"])
        auth = doc["authorization_endpoint"]
    except Exception:
        app_log("oidc", "oidc_unavailable")
        raise web.HTTPFound(f"{settings['WEB_ORIGIN']}/?error=oidc")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib_sha256(verifier)).decode().rstrip("=")
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    expires = datetime.now(timezone.utc) + timedelta(minutes=10)
    await pool.execute(
        "INSERT INTO oidc_txn (state, verifier, nonce, expires_at) VALUES ($1, $2, $3, $4)",
        state,
        verifier,
        nonce,
        expires,
    )
    query = URL(auth).with_query(
        {
            "response_type": "code",
            "client_id": settings["OIDC_CLIENT_ID"],
            "redirect_uri": settings["OIDC_REDIRECT_URI"],
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = web.HTTPFound(str(query))
    response.set_cookie(**_cookie(TXN_COOKIE, state, settings["WEB_ORIGIN"], 600))
    return response


def hashlib_sha256(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


async def finish(request: web.Request) -> web.Response:
    settings = oidc_settings()
    pool = request.app.get("db")
    origin = settings["WEB_ORIGIN"] if settings else "/"
    if settings is None or pool is None:
        raise web.HTTPFound("/?error=oidc")
    state = request.rel_url.query.get("state", "")
    code = request.rel_url.query.get("code", "")
    cookie = request.cookies.get(TXN_COOKIE, "")
    fail = web.HTTPFound(f"{origin}/?error=oidc")
    fail.del_cookie(TXN_COOKIE, path="/")
    if state == "" or code == "" or cookie == "" or cookie != state:
        app_log("oidc", "oidc_state")
        return fail
    row = await pool.fetchrow(
        "DELETE FROM oidc_txn WHERE state = $1 AND expires_at > now() RETURNING verifier, nonce",
        state,
    )
    if row is None:
        app_log("oidc", "oidc_state")
        return fail
    try:
        doc = await _discovery(request.app, settings["OIDC_ISSUER"])
        session: ClientSession = request.app["http"]
        body = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings["OIDC_REDIRECT_URI"],
            "client_id": settings["OIDC_CLIENT_ID"],
            "client_secret": settings["OIDC_CLIENT_SECRET"],
            "code_verifier": row["verifier"],
        }
        async with session.post(doc["token_endpoint"], data=body) as response:
            if response.status != 200:
                raise RuntimeError("token")
            tokens = await response.json(content_type=None)
        key = await _key(request.app, doc["jwks_uri"], tokens["id_token"])
        identity = _claims(tokens["id_token"], key, settings["OIDC_ISSUER"], settings["OIDC_CLIENT_ID"])
        access = _claims(
            tokens["access_token"], key, settings["OIDC_ISSUER"], settings["OIDC_AUDIENCE"]
        )
        if identity["sub"] != access["sub"] or identity.get("nonce") != row["nonce"]:
            raise RuntimeError("nonce")
    except Exception:
        app_log("oidc", "oidc_failed")
        return fail
    email = identity.get("email") if isinstance(identity.get("email"), str) else ""
    name = identity.get("name") if isinstance(identity.get("name"), str) else ""
    user_id = await pool.fetchval(
        """
        INSERT INTO users (id, issuer, sub, email, name)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (issuer, sub) DO UPDATE SET email = EXCLUDED.email, name = EXCLUDED.name
        RETURNING id
        """,
        uuid.uuid4(),
        settings["OIDC_ISSUER"],
        identity["sub"],
        email[:200],
        name[:200],
    )
    session_id = secrets.token_urlsafe(32)
    await pool.execute(
        "INSERT INTO sessions (id, user_id, expires_at) VALUES ($1, $2, $3)",
        session_id,
        user_id,
        datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS),
    )
    response = web.HTTPFound(f"{origin}/")
    response.del_cookie(TXN_COOKIE, path="/")
    response.set_cookie(
        **_cookie(SESSION_COOKIE, session_id, origin, SESSION_DAYS * 24 * 3600)
    )
    return response


async def current_user(request: web.Request) -> dict | None:
    pool = request.app.get("db")
    if pool is None:
        return None
    session_id = request.cookies.get(SESSION_COOKIE, "")
    if session_id == "":
        return None
    row = await pool.fetchrow(
        """
        SELECT users.id, users.email, users.name
        FROM sessions JOIN users ON users.id = sessions.user_id
        WHERE sessions.id = $1 AND sessions.expires_at > now()
        """,
        session_id,
    )
    if row is None:
        return None
    return {"id": str(row["id"]), "email": row["email"], "name": row["name"]}


async def logout(request: web.Request) -> web.Response:
    pool = request.app.get("db")
    session_id = request.cookies.get(SESSION_COOKIE, "")
    if pool is not None and session_id:
        await pool.execute("DELETE FROM sessions WHERE id = $1", session_id)
    origin = (oidc_settings() or {}).get("WEB_ORIGIN", "/")
    response = web.HTTPFound(origin if isinstance(origin, str) else "/")
    response.del_cookie(SESSION_COOKIE, path="/")
    return response


def me_body(user: dict | None, linked: bool, home_id: str) -> dict:
    if user is None:
        return {"user": None, "xiaomi": {"linked": linked, "home_id": home_id}}
    return {
        "user": {"email": user["email"], "name": user["name"]},
        "xiaomi": {"linked": linked, "home_id": home_id},
    }
