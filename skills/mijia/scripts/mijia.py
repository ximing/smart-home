#!/usr/bin/env python3
"""Call the home control HTTP API. Python 3 standard library only.

Reads SMART_HOME_BASE_URL and SMART_HOME_TOKEN. Does not print the token
or response headers.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

LOCAL_BASE = "http://127.0.0.1:8300"
TIMEOUT_SECONDS = 60


class ScriptError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def redact(text: str, token: str) -> str:
    if token and token in text:
        return text.replace(token, "***")
    return text


def scrub(value, token: str):
    if isinstance(value, str):
        return redact(value, token)
    if isinstance(value, list):
        return [scrub(item, token) for item in value]
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            new_key = redact(key, token) if isinstance(key, str) else key
            cleaned[new_key] = scrub(item, token)
        return cleaned
    return value


def emit(payload, token: str, exit_code: int) -> None:
    text = json.dumps(scrub(payload, token), ensure_ascii=False)
    sys.stdout.write(text + "\n")
    raise SystemExit(exit_code)


def fail(code: str, message: str, token: str = "") -> None:
    emit({"error": {"code": code, "message": message}}, token, 1)


def usage(message: str, token: str = "") -> None:
    sys.stderr.write(redact(message, token) + "\n")
    raise SystemExit(2)


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        token = os.environ.get("SMART_HOME_TOKEN") or ""
        sys.stderr.write("用法错误: " + redact(message, token.strip()) + "\n")
        raise SystemExit(2)


def normalize_base_url(raw: str | None) -> str:
    if raw is None or raw.strip() == "":
        raise ScriptError("missing_base_url", "SMART_HOME_BASE_URL 未设置")
    base = raw.strip()
    if any(char in base for char in " \t\r\n\\"):
        raise ScriptError("invalid_base_url", "SMART_HOME_BASE_URL 不合规则")
    if base == LOCAL_BASE:
        return base
    if not base.startswith("https://"):
        raise ScriptError(
            "invalid_base_url",
            "SMART_HOME_BASE_URL 不合规则。远端必须是 https，本机验收只允许 http://127.0.0.1:8300",
        )
    while base.endswith("/"):
        base = base[:-1]
    parts = urllib.parse.urlparse(base)
    host = parts.hostname
    if (
        parts.scheme != "https"
        or not host
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or "@" in base
    ):
        raise ScriptError("invalid_base_url", "SMART_HOME_BASE_URL 不合规则")
    return base


def token_in_url(base: str, token: str) -> bool:
    if len(token) < 8:
        return False
    parts = urllib.parse.urlparse(base)
    fields = (
        parts.hostname or "",
        parts.path or "",
        parts.query or "",
        parts.fragment or "",
    )
    return any(token in field for field in fields)


def load_token() -> str:
    raw = os.environ.get("SMART_HOME_TOKEN")
    if raw is None or raw.strip() == "":
        raise ScriptError("missing_token", "SMART_HOME_TOKEN 未设置")
    token = raw.strip()
    if any(char in token for char in "\r\n"):
        raise ScriptError("invalid_token", "SMART_HOME_TOKEN 不合规则")
    return token


def parse_json_arg(text: str, flag: str, token: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        usage(f"{flag} 不是 JSON", token)


def target_body(args) -> dict:
    if args.did:
        return {"did": args.did}
    return {"name": args.name}


def build_parser() -> Parser:
    parser = Parser(prog="mijia.py")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="GET /api/status")

    devices = sub.add_parser("devices", help="GET /api/devices")
    devices.add_argument("--room")
    devices.add_argument("--name")

    device = sub.add_parser("device", help="GET /api/devices/{did}")
    device.add_argument("did")

    prop_get = sub.add_parser("prop-get", help="GET /api/props")
    add_device_target(prop_get)
    prop_get.add_argument("--siid", type=int, required=True)
    prop_get.add_argument("--piid", type=int, required=True)

    prop_set = sub.add_parser("prop-set", help="PUT /api/props")
    add_device_target(prop_set)
    prop_set.add_argument("--siid", type=int, required=True)
    prop_set.add_argument("--piid", type=int, required=True)
    prop_set.add_argument("--value", required=True)

    action = sub.add_parser("action", help="POST /api/actions")
    add_device_target(action)
    action.add_argument("--siid", type=int, required=True)
    action.add_argument("--aiid", type=int, required=True)
    action.add_argument("--in", dest="action_in")

    scenes = sub.add_parser("scenes", help="GET /api/scenes")
    scenes.add_argument("--name")

    scene_run = sub.add_parser("scene-run", help="POST /api/scenes/run")
    scene_target = scene_run.add_mutually_exclusive_group(required=True)
    scene_target.add_argument("--scene-id", dest="scene_id")
    scene_target.add_argument("--name")
    return parser


def add_device_target(parser: Parser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--did")
    group.add_argument("--name")


def request_url(base: str, path: str) -> str:
    parts = urllib.parse.urlparse(base)
    prefix = (parts.path or "").rstrip("/")
    rel_path, _, query = path.partition("?")
    return urllib.parse.urlunparse(
        (parts.scheme, parts.netloc, prefix + rel_path, "", query, "")
    )


def query_path(path: str, params: dict) -> str:
    clean = {key: value for key, value in params.items() if value is not None}
    if not clean:
        return path
    return path + "?" + urllib.parse.urlencode(clean)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ScriptError("http_error", f"HTTP {code}")


def call(base: str, token: str, method: str, path: str, payload=None):
    url = request_url(base, path)
    data = None
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    }
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as response:
            status = response.getcode()
            raw = response.read()
    except ScriptError:
        raise
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
        except Exception as read_error:
            raise ScriptError("connection_failed", "无法连接服务") from read_error
    except Exception as exc:
        raise ScriptError("connection_failed", "无法连接服务") from exc
    return status, decode_body(status, raw)


def decode_body(status: int, raw: bytes):
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        if 200 <= status < 300:
            return {}
        return {"error": {"code": "http_error", "message": f"HTTP {status}"}}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if 200 <= status < 300:
            return {"error": {"code": "invalid_response", "message": "服务返回的不是 JSON"}}
        return {"error": {"code": "http_error", "message": f"HTTP {status}"}}


def run(args, base: str, token: str) -> None:
    command = args.command
    if command == "status":
        status, payload = call(base, token, "GET", "/api/status")
    elif command == "devices":
        path = query_path("/api/devices", {"room": args.room, "name": args.name})
        status, payload = call(base, token, "GET", path)
    elif command == "device":
        did = urllib.parse.quote(args.did, safe="")
        status, payload = call(base, token, "GET", "/api/devices/" + did)
    elif command == "prop-get":
        params = {"siid": args.siid, "piid": args.piid}
        params.update(target_body(args))
        path = query_path("/api/props", params)
        status, payload = call(base, token, "GET", path)
    elif command == "prop-set":
        value = parse_json_arg(args.value, "--value", token)
        body = target_body(args)
        body.update({"siid": args.siid, "piid": args.piid, "value": value})
        status, payload = call(base, token, "PUT", "/api/props", body)
    elif command == "action":
        if args.action_in is None:
            action_in = []
        else:
            action_in = parse_json_arg(args.action_in, "--in", token)
            if not isinstance(action_in, list):
                usage("--in 必须是 JSON 数组", token)
        body = target_body(args)
        body.update({"siid": args.siid, "aiid": args.aiid, "in": action_in})
        status, payload = call(base, token, "POST", "/api/actions", body)
    elif command == "scenes":
        path = query_path("/api/scenes", {"name": args.name})
        status, payload = call(base, token, "GET", path)
    elif command == "scene-run":
        if args.scene_id:
            body = {"scene_id": args.scene_id}
        else:
            body = {"name": args.name}
        status, payload = call(base, token, "POST", "/api/scenes/run", body)
    else:
        usage("未知命令", token)
        return
    exit_code = 0 if 200 <= status < 300 else 1
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and error.get("code") == "invalid_response":
            exit_code = 1
    emit(payload, token, exit_code)


def main(argv=None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    token = ""
    try:
        base = normalize_base_url(os.environ.get("SMART_HOME_BASE_URL"))
        token = load_token()
        if token_in_url(base, token):
            raise ScriptError("invalid_base_url", "SMART_HOME_BASE_URL 不合规则")
        run(args, base, token)
    except ScriptError as exc:
        fail(exc.code, exc.message, token)


if __name__ == "__main__":
    main()
