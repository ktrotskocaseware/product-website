import json
import os
from http import HTTPStatus
from secrets import compare_digest
from urllib import error, request


def _response(start_response, status, body):
    encoded = json.dumps(body).encode("utf-8")
    start_response(
        f"{status.value} {status.phrase}",
        [("Content-Type", "application/json"), ("Content-Length", str(len(encoded)))],
    )
    return [encoded]


def application(environ, start_response):
    if environ.get("REQUEST_METHOD") != "POST":
        return _response(start_response, HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False})

    path_parts = environ.get("PATH_INFO", "").strip("/").split("/")
    if len(path_parts) != 3 or path_parts[:2] != ["telegram", "webhook"]:
        return _response(start_response, HTTPStatus.NOT_FOUND, {"ok": False})

    webhook_secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    header_secret = environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN", "")
    if not webhook_secret or not (
        compare_digest(path_parts[2], webhook_secret) and compare_digest(header_secret, webhook_secret)
    ):
        return _response(start_response, HTTPStatus.FORBIDDEN, {"ok": False})

    max_bytes = int(os.getenv("TELEGRAM_WEBHOOK_MAX_BYTES", "65536"))
    content_length = int(environ.get("CONTENT_LENGTH") or 0)
    if content_length > max_bytes:
        return _response(start_response, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False})
    body = environ["wsgi.input"].read(content_length)

    backend_url = os.getenv("BACKEND_INTERNAL_URL", "").rstrip("/") + "/internal/telegram/updates/"
    service_token = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    if not backend_url or not service_token:
        return _response(start_response, HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False})
    backend_request = request.Request(
        backend_url,
        data=body,
        headers={"Content-Type": "application/json", "X-Internal-Service-Token": service_token},
        method="POST",
    )
    try:
        with request.urlopen(backend_request, timeout=5) as backend_response:  # nosec B310
            backend_body = backend_response.read()
    except (error.HTTPError, error.URLError, TimeoutError):
        return _response(start_response, HTTPStatus.BAD_GATEWAY, {"ok": False})

    start_response("200 OK", [("Content-Type", "application/json"), ("Content-Length", str(len(backend_body)))])
    return [backend_body]
