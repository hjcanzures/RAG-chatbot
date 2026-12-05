"""Feedback Lambda.

    POST /feedback   public: the chat widget saves a thumbs-up/down rating.
    GET  /feedback   admin only (route must sit behind the admin authorizer):
                     returns {"feedback": [...], "count", "truncated"} for the
                     admin panel's Feedback tab, newest first.
"""
import base64
import json
import logging
import os
import re
import time
from datetime import datetime, timezone

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLE_NAME = os.environ["FEEDBACK_TABLE_NAME"]
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "180"))
table = boto3.resource("dynamodb").Table(TABLE_NAME)

# Keep in sync with the widget / query Lambda limits.
MAX_QUERY_CHARS = 500
MAX_ANSWER_CHARS = 4000
MAX_SOURCES = 10
MAX_SOURCE_NAME_CHARS = 80
MAX_BODY_BYTES = 32 * 1024
# GET /feedback returns at most this many records (newest first).
MAX_LIST_ITEMS = int(os.environ.get("MAX_LIST_ITEMS", "2000"))

# Comma-separated browser origins allowed to call this API; "*" allows any.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
RESPONSE_ID_RE = re.compile(r"^\d{10,16}-\d{1,6}$")
VALID_RATINGS = {"up", "down"}


def lambda_handler(event, context):
    origin = _request_origin(event)
    method = (event.get("requestContext", {}).get("http", {}).get("method")
              or event.get("httpMethod") or "POST").upper()
    if method == "GET":
        return _list_feedback(origin)
    if method != "POST":
        return _response(405, {"error": "Method not allowed"}, origin)
    return _save_feedback(event, origin)


def _save_feedback(event, origin):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8", errors="replace")

    if len(body.encode("utf-8")) > MAX_BODY_BYTES:
        return _response(413, {"error": "Request too large"}, origin)

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return _response(400, {"error": "Body must be valid JSON"}, origin)

    error = _validate(payload)
    if error:
        return _response(400, {"error": error}, origin)

    # Server-side timestamps only; never trust the client's clock.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    expires_at = int(time.time()) + RETENTION_DAYS * 86400

    try:
        table.update_item(
            Key={"sessionId": payload["sessionId"], "responseId": payload["responseId"]},
            UpdateExpression=(
                "SET #rating = :rating, #query = :query, #answer = :answer, "
                "#sources = :sources, #updatedAt = :now, #expiresAt = :expires, "
                "#createdAt = if_not_exists(#createdAt, :now)"
            ),
            ExpressionAttributeNames={
                "#rating": "rating", "#query": "query", "#answer": "answer",
                "#sources": "sources", "#updatedAt": "updatedAt",
                "#expiresAt": "expiresAt", "#createdAt": "createdAt",
            },
            ExpressionAttributeValues={
                ":rating": payload["rating"],
                ":query": payload["query"].strip(),
                ":answer": payload["answer"].strip(),
                ":sources": payload.get("sources", []),
                ":now": now,
                ":expires": expires_at,
            },
        )
    except Exception:
        logger.exception("Failed to write feedback")
        return _response(500, {"error": "Could not save feedback"}, origin)

    return _response(200, {"ok": True}, origin)


def _list_feedback(origin):
    """Read every stored rating, newest first, capped at MAX_LIST_ITEMS.
    A scan is fine at this scale (records expire after RETENTION_DAYS)."""
    items, truncated, kwargs = [], False, {}
    try:
        while True:
            page = table.scan(**kwargs)
            items.extend(page.get("Items", []))
            last = page.get("LastEvaluatedKey")
            if len(items) >= MAX_LIST_ITEMS * 2 or not last:
                truncated = bool(last)
                break
            kwargs["ExclusiveStartKey"] = last
    except Exception:
        logger.exception("Failed to read feedback")
        return _response(500, {"error": "Could not load feedback"}, origin)

    items.sort(key=lambda i: str(i.get("updatedAt") or i.get("createdAt") or ""), reverse=True)
    if len(items) > MAX_LIST_ITEMS:
        items, truncated = items[:MAX_LIST_ITEMS], True
    records = [{
        "sessionId": i.get("sessionId"),
        "responseId": i.get("responseId"),
        "rating": i.get("rating"),
        "query": i.get("query", ""),
        "answer": i.get("answer", ""),
        "sources": list(i.get("sources") or []),
        "createdAt": i.get("createdAt"),
        "updatedAt": i.get("updatedAt"),
    } for i in items]
    return _response(200, {"feedback": records, "count": len(records), "truncated": truncated}, origin)


def _validate(p):
    if not isinstance(p, dict):
        return "Body must be a JSON object"
    if not isinstance(p.get("sessionId"), str) or not UUID_RE.match(p["sessionId"]):
        return "Invalid sessionId"
    if not isinstance(p.get("responseId"), str) or not RESPONSE_ID_RE.match(p["responseId"]):
        return "Invalid responseId"
    if p.get("rating") not in VALID_RATINGS:
        return "rating must be 'up' or 'down'"
    q, a = p.get("query"), p.get("answer")
    if not isinstance(q, str) or not q.strip() or len(q) > MAX_QUERY_CHARS:
        return "Invalid query"
    if not isinstance(a, str) or not a.strip() or len(a) > MAX_ANSWER_CHARS:
        return "Invalid answer"
    s = p.get("sources", [])
    if (not isinstance(s, list) or len(s) > MAX_SOURCES
            or not all(isinstance(x, str) and len(x) <= MAX_SOURCE_NAME_CHARS for x in s)):
        return "Invalid sources"
    return None


def _request_origin(event):
    headers = event.get("headers") or {}
    return headers.get("origin") or headers.get("Origin") or ""


def _cors_origin(origin):
    if "*" in ALLOWED_ORIGINS:
        return "*"
    return origin if origin in ALLOWED_ORIGINS else (ALLOWED_ORIGINS[0] if ALLOWED_ORIGINS else "")


def _response(status_code, body, origin=""):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": _cors_origin(origin),
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type,X-Admin-Token",
            "Vary": "Origin",
        },
        "body": json.dumps(body, default=str),
    }