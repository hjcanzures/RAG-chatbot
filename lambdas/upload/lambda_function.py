"""Presigned-URL upload Lambda: GET /upload-url (admin only, behind the authorizer).

The admin panel asks for a short-lived S3 PUT URL, then uploads the file
straight to the raw-document bucket. The S3 event on that bucket starts the
ingestion Lambda.

Query parameters:
    filename     required. Only .pdf, .docx, .txt and .md are accepted, because
                 those are the formats the ingestion Lambda can read.
    contentType  optional. Must match the extension (or be empty/octet-stream).
    size         optional, in bytes. When given it must be at most
                 MAX_UPLOAD_MB and is signed into the URL, so S3 rejects a
                 body of any other length.
"""
import json
import os
import re
import traceback
import uuid

import boto3
from botocore.config import Config

# signature_version s3v4 is required for presigned URLs to work correctly
# in most regions, including us-east-1.
s3_client = boto3.client("s3", config=Config(signature_version="s3v4"))

# Read from a Lambda environment variable rather than hardcoding, so this
# can point at the mock bucket now and a production bucket later without
# touching code.
BUCKET_NAME = os.environ["RAW_BUCKET_NAME"]
URL_EXPIRATION_SECONDS = int(os.environ.get("URL_EXPIRATION_SECONDS", "300"))
MAX_UPLOAD_MB = float(os.environ.get("MAX_UPLOAD_MB", "25"))
MAX_FILENAME_CHARS = 150

# Comma-separated list of sites allowed to call this API from a browser,
# e.g. "https://neubie.example.edu,https://admin.neubie.example.edu".
# "*" (the default) allows any site; set the real origins for production.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

ALLOWED_TYPES = {
    ".pdf": {"application/pdf"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".txt": {"text/plain"},
    ".md": {"text/markdown", "text/plain", "text/x-markdown"},
}
GENERIC_TYPES = {"", "application/octet-stream"}
DEFAULT_TYPE = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
# Characters kept in the stored file name. Everything else becomes "_", so a
# key can never contain a path, control characters or URL-breaking symbols.
_UNSAFE_CHARS = re.compile(r"[^\w.\- ()]+", re.UNICODE)


def lambda_handler(event, context):
    origin = _request_origin(event)
    params = event.get("queryStringParameters") or {}
    filename = params.get("filename") or ""
    content_type = (params.get("contentType") or "").strip().lower()

    if not filename.strip():
        return _response(400, {"error": "Missing required 'filename' query parameter"}, origin)

    safe_name = _safe_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    if ext not in ALLOWED_TYPES:
        allowed = ", ".join(sorted(ALLOWED_TYPES))
        return _response(400, {"error": f"Unsupported file type. Upload one of: {allowed}"}, origin)

    if content_type in GENERIC_TYPES:
        content_type = DEFAULT_TYPE[ext]
    elif content_type not in ALLOWED_TYPES[ext]:
        return _response(400, {"error": "contentType does not match the file extension"}, origin)

    size = None
    if params.get("size") not in (None, ""):
        try:
            size = int(params["size"])
        except (TypeError, ValueError):
            return _response(400, {"error": "size must be a whole number of bytes"}, origin)
        if size <= 0:
            return _response(400, {"error": "The file is empty"}, origin)
        if size > MAX_UPLOAD_MB * 1024 * 1024:
            return _response(400, {"error": f"The file is larger than {MAX_UPLOAD_MB:g} MB"}, origin)

    # Prefix with a UUID so two admins uploading files with the same name
    # don't silently overwrite each other's object in S3. The ingestion and
    # documents Lambdas strip this 37-character prefix for display.
    key = f"{uuid.uuid4()}-{safe_name}"

    put_params = {"Bucket": BUCKET_NAME, "Key": key, "ContentType": content_type}
    if size is not None:
        put_params["ContentLength"] = size

    try:
        presigned_url = s3_client.generate_presigned_url(
            ClientMethod="put_object",
            Params=put_params,
            ExpiresIn=URL_EXPIRATION_SECONDS,
        )
    except Exception:
        # Details go to CloudWatch only, never to the browser.
        print("PRESIGN FAILED")
        traceback.print_exc()
        return _response(500, {"error": "Failed to generate upload URL"}, origin)

    print("AUDIT " + json.dumps({"action": "upload_url", "key": key, "size": size}))
    return _response(200, {"uploadUrl": presigned_url, "key": key, "contentType": content_type}, origin)


def _safe_filename(filename):
    # Browsers may send "C:\fakepath\name.pdf"; keep only the last part.
    name = re.split(r"[\\/]", filename)[-1].strip()
    name = _UNSAFE_CHARS.sub("_", name).strip(" .")
    if len(name) > MAX_FILENAME_CHARS:
        stem, ext = os.path.splitext(name)
        name = stem[: MAX_FILENAME_CHARS - len(ext)] + ext
    return name or "document"


def _request_origin(event):
    headers = event.get("headers") or {}
    return headers.get("origin") or headers.get("Origin") or ""


def _cors_origin(origin):
    if "*" in ALLOWED_ORIGINS:
        return "*"
    return origin if origin in ALLOWED_ORIGINS else ALLOWED_ORIGINS[0] if ALLOWED_ORIGINS else ""


def _response(status_code, body_dict, origin=""):
    headers = {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": _cors_origin(origin),
        "Access-Control-Allow-Methods": "GET,OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type,X-Admin-Token",
        "Vary": "Origin",
    }
    return {"statusCode": status_code, "headers": headers, "body": json.dumps(body_dict)}
