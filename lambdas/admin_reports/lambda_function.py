"""Admin report routes for the admin panel's System & Logs page.

    GET /admin/failed-ingestions      documents the ingestion Lambda failed on or skipped
    GET /admin/unanswered-questions   questions Neubie could not answer (fallback or blocked)
    GET /admin/audit-logs             document uploads processed and documents deleted

All three read the CloudWatch logs the other Lambdas already write, so no new
database is needed. Put the routes behind the same admin authorizer as
/documents. Optional query parameter on every route: ?days=N (default REPORT_DAYS).
"""
import json
import os
import re
import time
import traceback

import boto3

logs = boto3.client("logs")

INGESTION_LOG_GROUP = os.environ.get("INGESTION_LOG_GROUP", "")
QUERY_LOG_GROUP = os.environ.get("QUERY_LOG_GROUP", "")
DOCUMENTS_LOG_GROUP = os.environ.get("DOCUMENTS_LOG_GROUP", "")
REPORT_DAYS = int(os.environ.get("REPORT_DAYS", "30"))
MAX_DAYS = 90
MAX_ITEMS = int(os.environ.get("MAX_ITEMS", "200"))

CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type,X-Admin-Token",
}


# Comma-separated browser origins allowed to call this API, e.g.
# "https://neubie.example.edu,https://admin.neubie.example.edu". "*" (the
# default) allows any site; set the real origins for production. When the API
# Gateway itself has a CORS configuration, it takes precedence over these headers.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]


def _apply_cors(response, event):
    """Set Access-Control-Allow-Origin for this request's Origin."""
    headers = (event or {}).get("headers") or {}
    origin = headers.get("origin") or headers.get("Origin") or ""
    if "*" in ALLOWED_ORIGINS:
        allowed = "*"
    elif origin in ALLOWED_ORIGINS:
        allowed = origin
    else:
        allowed = ALLOWED_ORIGINS[0] if ALLOWED_ORIGINS else ""
    response.setdefault("headers", {})
    response["headers"] = dict(response["headers"], **{
        "Access-Control-Allow-Origin": allowed, "Vary": "Origin"})
    return response

# Lines written by lambdas/ingestion/lambda_function.py
FAILED_RE = re.compile(r"^FAILED processing (?P<key>.+)$")
SKIPPED_RE = re.compile(r"^No text extracted from (?P<key>.+), skipping\.$")
PROCESSING_RE = re.compile(r"^Processing s3://[^/]+/(?P<key>.+)$")
# Lines written by the query and documents Lambdas: a prefix, then JSON.
UNANSWERED_PREFIX = "UNANSWERED "
AUDIT_PREFIX = "AUDIT "


def lambda_handler(event, context):
    try:
        response = _route(event)
    except Exception:
        print("UNHANDLED ERROR")
        traceback.print_exc()
        response = _response(500, {"error": "Something went wrong"})
    return _apply_cors(response, event)


def _route(event):
    method = (event.get("requestContext", {}).get("http", {}).get("method")
              or event.get("httpMethod", "GET"))
    if method == "OPTIONS":
        return _response(204, None)
    if method != "GET":
        return _response(405, {"error": f"Unsupported method: {method}"})

    path = event.get("rawPath") or event.get("path") or ""
    route = path.rstrip("/").rsplit("/", 1)[-1]
    handler = ROUTES.get(route)
    if not handler:
        return _response(404, {"error": "Unknown report"})

    days = _days(event)
    try:
        return _response(200, handler(days))
    except Exception as e:  # report the failure without leaking details
        print(f"REPORT FAILED: {route}: {type(e).__name__}: {e}")
        return _response(502, {"error": "Could not read the logs for this report"})


def _days(event):
    raw = (event.get("queryStringParameters") or {}).get("days")
    try:
        return max(1, min(MAX_DAYS, int(raw)))
    except (TypeError, ValueError):
        return REPORT_DAYS


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
def failed_ingestions(days):
    _require(INGESTION_LOG_GROUP, "INGESTION_LOG_GROUP")
    items = []
    for e in _events(INGESTION_LOG_GROUP, '?"FAILED processing" ?"No text extracted from"', days):
        msg = e["message"]
        m = FAILED_RE.match(msg)
        if m:
            items.append(_doc_item(e, m["key"], "error", "Processing failed; see the ingestion log at this time."))
            continue
        m = SKIPPED_RE.match(msg)
        if m:
            items.append(_doc_item(e, m["key"], "skipped", "No text could be extracted (for example a scanned PDF)."))
    return _report(items, days)


def unanswered_questions(days):
    _require(QUERY_LOG_GROUP, "QUERY_LOG_GROUP")
    items, by_reason = [], {}
    for e in _events(QUERY_LOG_GROUP, f'"{UNANSWERED_PREFIX.strip()}"', days):
        data = _prefixed_json(e["message"], UNANSWERED_PREFIX)
        if data is None:
            continue
        reason = str(data.get("reason", "unknown"))
        by_reason[reason] = by_reason.get(reason, 0) + 1
        item = {"time": _iso(e["timestamp"]), "reason": reason,
                "question": data.get("question")}
        for field in ("policies", "blockedBy"):
            if data.get(field):
                item[field] = data[field]
        items.append(item)
    report = _report(items, days)
    report["byReason"] = by_reason
    return report


def audit_logs(days):
    _require(INGESTION_LOG_GROUP, "INGESTION_LOG_GROUP")
    items = []
    for e in _events(INGESTION_LOG_GROUP, '"Processing s3://"', days):
        m = PROCESSING_RE.match(e["message"])
        if m:
            items.append({"time": _iso(e["timestamp"]), "action": "upload",
                          "document": _display_name(m["key"]), "key": m["key"]})
    if DOCUMENTS_LOG_GROUP:
        for e in _events(DOCUMENTS_LOG_GROUP, f'"{AUDIT_PREFIX.strip()}"', days):
            data = _prefixed_json(e["message"], AUDIT_PREFIX)
            if data is None:
                continue
            key = str(data.get("key", ""))
            item = {"time": _iso(e["timestamp"]), "action": str(data.get("action", "unknown")),
                    "document": _display_name(key), "key": key}
            if "vectorsDeleted" in data:
                item["vectorsDeleted"] = data["vectorsDeleted"]
            items.append(item)
    return _report(items, days)


ROUTES = {
    "failed-ingestions": failed_ingestions,
    "unanswered-questions": unanswered_questions,
    "audit-logs": audit_logs,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _events(log_group, pattern, days):
    """Matching log events from the last `days` days, at most MAX_ITEMS * 2."""
    start = int((time.time() - days * 86400) * 1000)
    kwargs = {"logGroupName": log_group, "filterPattern": pattern,
              "startTime": start, "limit": 1000}
    found = []
    while True:
        page = logs.filter_log_events(**kwargs)
        for e in page.get("events", []):
            found.append({"timestamp": e["timestamp"],
                          "message": e.get("message", "").strip()})
        token = page.get("nextToken")
        if not token or len(found) >= MAX_ITEMS * 2:
            return found
        kwargs["nextToken"] = token


def _report(items, days):
    items.sort(key=lambda i: i["time"], reverse=True)
    return {"days": days, "count": len(items), "items": items[:MAX_ITEMS],
            "truncated": len(items) > MAX_ITEMS}


def _doc_item(e, key, status, detail):
    return {"time": _iso(e["timestamp"]), "document": _display_name(key),
            "key": key, "status": status, "detail": detail}


def _prefixed_json(message, prefix):
    if not message.startswith(prefix):
        return None
    try:
        data = json.loads(message[len(prefix):])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _require(value, name):
    if not value:
        raise RuntimeError(f"{name} is not set")


def _iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def _display_name(key):
    """Uploaded keys start with a 36-character UUID and a dash."""
    if len(key) > 37 and key[36] == "-":
        return key[37:]
    return key


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": "" if body is None else json.dumps(body, default=str),
    }
