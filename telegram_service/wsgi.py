import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from http import HTTPStatus
from http.client import HTTPException
from secrets import compare_digest
from urllib import request

MAX_CHAT_IDS = 50
MAX_TEXT_LENGTH = 4096


def _response(start_response, status, body):
    encoded = json.dumps(body).encode("utf-8")
    start_response(
        f"{status.value} {status.phrase}",
        [("Content-Type", "application/json"), ("Content-Length", str(len(encoded)))],
    )
    return [encoded]


def _parse_content_length(environ, max_bytes):
    """Return a validated, non-negative content length, or None if the header is
    malformed or exceeds the allowed size, so callers can reply 400 instead of
    letting a bad header crash the WSGI app with a 500."""
    raw = environ.get("CONTENT_LENGTH")
    if raw in (None, ""):
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value < 0 or value > max_bytes:
        return None
    return value


def _post_json(url, payload, headers, timeout=8):
    backend_request = request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with request.urlopen(backend_request, timeout=timeout) as response:  # nosec B310
        return response.read()


def _backend_url(path):
    return os.getenv("BACKEND_INTERNAL_URL", "").rstrip("/") + path


def _ledger_path():
    return os.getenv("TELEGRAM_LEDGER_PATH") or os.path.join(tempfile.gettempdir(), "telegram_delivery_ledger.sqlite3")


def _ledger_connect():
    """Open the durable delivery ledger used to guarantee at-most-once real Telegram
    sends per notification_id, independent of the outbox lease_token, which changes
    on every retry. This is what lets a retry after a failed backend service report
    skip resending a message that Telegram already accepted."""
    path = _ledger_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS telegram_delivery_v2 ("
        "delivery_key TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    return conn


def _delivery_key(command):
    return str(command.get("delivery_key") or command["notification_id"])


def _ledger_already_sent(conn, delivery_key):
    row = conn.execute(
        "SELECT 1 FROM telegram_delivery_v2 WHERE delivery_key = ? AND status = 'sent'",
        (delivery_key,),
    ).fetchone()
    return row is not None


def _ledger_mark_sent(conn, delivery_key):
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO telegram_delivery_v2 (delivery_key, status, updated_at) VALUES (?, 'sent', ?)",
            (delivery_key, now),
        )


def _report_command(command, status, error_message=""):
    service_token = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    if not service_token:
        raise ValueError("Internal service token is not configured.")
    payload = {
        "notification_id": command["notification_id"],
        "lease_token": command["lease_token"],
        "status": status,
    }
    if error_message:
        payload["error"] = error_message[:500]
    _post_json(
        _backend_url("/internal/service-reports/telegram/"),
        payload,
        {"X-Internal-Service-Token": service_token},
        timeout=5,
    )


def _parse_command(raw_body):
    command = json.loads(raw_body.decode("utf-8"))
    notification_id = command["notification_id"]
    lease_token = command["lease_token"]
    chat_ids = command["chat_ids"]
    text = command["text"]
    if not isinstance(notification_id, int) or isinstance(notification_id, bool):
        raise ValueError("notification_id must be an integer.")
    if not isinstance(lease_token, str) or not lease_token:
        raise ValueError("lease_token must be a non-empty string.")
    if not isinstance(chat_ids, list) or not chat_ids or len(chat_ids) > MAX_CHAT_IDS:
        raise ValueError("chat_ids must be a non-empty list.")
    if not all(isinstance(chat_id, int) and not isinstance(chat_id, bool) for chat_id in chat_ids):
        raise ValueError("Each chat_id must be an integer.")
    if not isinstance(text, str) or not text or len(text) > MAX_TEXT_LENGTH:
        raise ValueError("text must be a non-empty string within the length limit.")
    return command, chat_ids, text


def _handle_command(environ, start_response):
    expected_token = os.getenv("TELEGRAM_SERVICE_TOKEN", "")
    supplied_token = environ.get("HTTP_X_TELEGRAM_SERVICE_TOKEN", "")
    if not expected_token or not compare_digest(supplied_token, expected_token):
        return _response(start_response, HTTPStatus.FORBIDDEN, {"accepted": False})

    content_length = _parse_content_length(environ, 65536)
    if content_length is None:
        return _response(start_response, HTTPStatus.BAD_REQUEST, {"accepted": False})
    try:
        command, chat_ids, text = _parse_command(environ["wsgi.input"].read(content_length))
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return _response(start_response, HTTPStatus.BAD_REQUEST, {"accepted": False})

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not bot_token:
        return _response(start_response, HTTPStatus.SERVICE_UNAVAILABLE, {"accepted": False})

    ledger = _ledger_connect()
    try:
        if not _ledger_already_sent(ledger, _delivery_key(command)):
            telegram_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
            try:
                for chat_id in chat_ids:
                    message = {
                        "chat_id": chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    }
                    if command.get("reply_markup") is not None:
                        message["reply_markup"] = command["reply_markup"]
                    _post_json(telegram_url, message, {})
            except (OSError, HTTPException, UnicodeDecodeError, json.JSONDecodeError):
                try:
                    _report_command(command, "failed", "Telegram API request failed.")
                except (OSError, HTTPException, ValueError):
                    return _response(start_response, HTTPStatus.BAD_GATEWAY, {"accepted": False})
                return _response(start_response, HTTPStatus.ACCEPTED, {"accepted": True})
            _ledger_mark_sent(ledger, _delivery_key(command))
    finally:
        ledger.close()

    try:
        _report_command(command, "sent")
    except (OSError, HTTPException, ValueError):
        return _response(start_response, HTTPStatus.BAD_GATEWAY, {"accepted": False})
    return _response(start_response, HTTPStatus.ACCEPTED, {"accepted": True})


def _handle_webhook(environ, start_response):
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
    content_length = _parse_content_length(environ, max_bytes)
    if content_length is None:
        return _response(start_response, HTTPStatus.BAD_REQUEST, {"ok": False})
    body = environ["wsgi.input"].read(content_length)

    backend_url = os.getenv("BACKEND_INTERNAL_URL", "").rstrip("/") + "/internal/telegram/updates/"
    service_token = os.getenv("INTERNAL_SERVICE_TOKEN", "")
    if not service_token or backend_url == "/internal/telegram/updates/":
        return _response(start_response, HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False})
    try:
        parsed_body = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _response(start_response, HTTPStatus.BAD_REQUEST, {"ok": False})
    try:
        backend_body = _post_json(
            backend_url,
            parsed_body,
            {"X-Internal-Service-Token": service_token},
            timeout=5,
        )
    except (OSError, HTTPException):
        return _response(start_response, HTTPStatus.BAD_GATEWAY, {"ok": False})

    start_response("200 OK", [("Content-Type", "application/json"), ("Content-Length", str(len(backend_body)))])
    return [backend_body]


def application(environ, start_response):
    if environ.get("REQUEST_METHOD") == "GET" and environ.get("PATH_INFO", "").rstrip("/") == "/healthz":
        return _response(start_response, HTTPStatus.OK, {"ok": True, "checks": {"telegram_gateway": "ok"}})
    if environ.get("REQUEST_METHOD") != "POST":
        return _response(start_response, HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False})
    if environ.get("PATH_INFO", "").rstrip("/") == "/internal/commands/telegram":
        return _handle_command(environ, start_response)
    return _handle_webhook(environ, start_response)
