"""Admin authorizer for the API Gateway HTTP API (payload format 2.0, simple responses).

Protects the admin routes: /upload-url, /documents, GET /feedback and /admin/*.
The browser sends the token in the X-Admin-Token header. The expected token is
an SSM Parameter Store SecureString, so it never appears in code or in the page.

Environment:
    ADMIN_TOKEN_PARAM   name of the SecureString parameter, e.g. /neubie/prod/admin-token
    TOKEN_CACHE_SECONDS how long the token read from SSM is reused (default 300).
                        After rotating the token, old sessions stop working within
                        this time plus the API Gateway authorizer cache TTL.

Configure the authorizer with identity source $request.header.X-Admin-Token and
"enable simple responses". API Gateway answers 401 itself when the header is
missing; this function returns isAuthorized=false (403) when it is wrong.
"""
import hmac
import os
import time

import boto3

ssm = boto3.client("ssm")

ADMIN_TOKEN_PARAM = os.environ["ADMIN_TOKEN_PARAM"]
TOKEN_CACHE_SECONDS = int(os.environ.get("TOKEN_CACHE_SECONDS", "300"))
MIN_TOKEN_CHARS = 24  # refuse to run with a weak token

_cached = {"token": None, "at": 0.0}


def _expected_token():
    now = time.time()
    if _cached["token"] is None or now - _cached["at"] > TOKEN_CACHE_SECONDS:
        value = ssm.get_parameter(Name=ADMIN_TOKEN_PARAM, WithDecryption=True)["Parameter"]["Value"]
        _cached["token"], _cached["at"] = value.strip(), now
    return _cached["token"]


def _header(event, name):
    headers = event.get("headers") or {}
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def lambda_handler(event, context):
    supplied = (_header(event, "x-admin-token") or "").strip()
    if not supplied and event.get("identitySource"):
        supplied = (event["identitySource"][0] or "").strip()

    try:
        expected = _expected_token()
    except Exception:
        # Fail closed: an unreadable secret must never let a request through.
        print("AUTHORIZER: could not read the admin token from SSM")
        return {"isAuthorized": False}

    if len(expected) < MIN_TOKEN_CHARS:
        print(f"AUTHORIZER: stored admin token is shorter than {MIN_TOKEN_CHARS} characters; denying")
        return {"isAuthorized": False}

    ok = bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())
    route = (event.get("routeKey") or "").replace("\n", " ")[:80]
    print(f"AUTHORIZER: {'allow' if ok else 'deny'} {route}")
    return {"isAuthorized": ok}
