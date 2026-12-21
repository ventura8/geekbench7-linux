"""Opt-out, bounded Better Stack delivery using only Python's standard library.

Only fixed event names and wrapper stack locations leave this process. Never
serialize argv, exception messages, locals, paths, environment or benchmark data.
"""

from __future__ import annotations

import json
import os
import platform
import re
import threading
import time
import urllib.request
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .commands import WRAPPER_COMMANDS
from .errors import Geekbench7LinuxError, UnsupportedEnv, UsageError
from .version import get_version

_PREFIX = "GB_TELEMETRY_"
# Public, ingestion-only DSN, suitable for distributed clients. Never a management token.
_DEFAULT_DSN = "https://daPGHAwY9Eea5W2uogZzXr7h@s3006562.eu-central-1a.betterstackdata.com/3006562"
_OFF = frozenset(("0", "false", "off", "no"))
_COMMANDS = frozenset((*WRAPPER_COMMANDS, "benchmark", "verification"))
_EVENTS = frozenset(("command_completed", "command_failed", "benchmark_handoff", "verification"))
_HOST = re.compile(r"s\d+\.[a-z0-9-]+\.betterstackdata\.com", re.ASCII)
_BUDGET = 0.75


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("telemetry redirects are not allowed")


def _endpoint(value: str, *, dsn: bool = False) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not _HOST.fullmatch(parsed.hostname or ""):
        raise ValueError("expected a Better Stack HTTPS ingestion host")
    if parsed.port not in (None, 443) or parsed.query or parsed.fragment or parsed.password:
        raise ValueError("invalid ingestion URL")
    if dsn:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", parsed.username or ""):
            raise ValueError("missing ingestion key")
        if not re.fullmatch(r"/\d+", parsed.path, re.ASCII):
            raise ValueError("invalid application ID")
        return f"https://{parsed.hostname}/api{parsed.path}/envelope/"
    if parsed.username or parsed.path not in ("", "/"):
        raise ValueError("invalid log endpoint")
    return f"https://{parsed.hostname}/"


def _token() -> str:
    filename = os.environ.get(_PREFIX + "TOKEN_FILE", "")
    if filename:
        with open(filename, encoding="utf-8") as stream:
            value = stream.read(1025).strip()
    else:
        value = os.environ.get(_PREFIX + "TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value):
        raise ValueError("invalid source token")
    return value


def enabled_channels() -> list[str]:
    """Return default-on channels unless the user opts out, before any I/O."""
    if os.environ.get("GB_TELEMETRY", "1").strip().lower() in _OFF:
        return []
    if os.environ.get("DO_NOT_TRACK", "").strip().lower() not in _OFF | {""}:
        return []
    return [
        name for name in ("errors", "analytics")
        if os.environ.get(_PREFIX + name.upper(), "1").strip().lower() not in _OFF
    ]


def status() -> dict[str, bool]:
    """Show configuration validity without revealing credentials or sending data."""
    result = {"errors_enabled": False, "analytics_enabled": False}
    for key, check in (("errors", _error_config), ("analytics", _log_config)):
        try:
            result[key + "_enabled"] = check() is not None
        except Exception:
            pass
    return result


def _error_config() -> tuple[str, str] | None:
    if "errors" not in enabled_channels():
        return None
    dsn = os.environ.get(_PREFIX + "DSN", _DEFAULT_DSN)
    return _endpoint(dsn, dsn=True), dsn


def _log_config() -> tuple[str, str, str] | None:
    if "analytics" not in enabled_channels():
        return None
    if any(_PREFIX + key in os.environ for key in ("ENDPOINT", "TOKEN", "TOKEN_FILE")):
        endpoint = _endpoint(os.environ.get(_PREFIX + "ENDPOINT", ""))
        return "http", endpoint, _token()
    dsn = os.environ.get(_PREFIX + "DSN", _DEFAULT_DSN)
    return "sentry", _endpoint(dsn, dsn=True), dsn


def _frames(exc: Exception) -> list[dict]:
    frames = []
    tb = exc.__traceback__
    package = Path(__file__).parent.resolve()
    while tb is not None:
        code = tb.tb_frame.f_code
        try:
            filename = Path(code.co_filename).resolve().relative_to(package).as_posix()
        except ValueError:
            filename = "external"
        if filename != "external":
            frames.append(
                {
                    "filename": "geekbench7_linux/" + filename,
                    "function": code.co_name,
                    "lineno": tb.tb_lineno,
                    "in_app": True,
                }
            )
        tb = tb.tb_next
    return frames[-32:]


def _exception(exc: Exception) -> dict:
    # Class names can also contain arbitrary text in third-party code.
    name = type(exc).__name__
    if not re.fullmatch(r"[A-Za-z_]\w{0,79}", name, re.ASCII):
        name = "Exception"
    return {
        "type": name,
        "value": "Wrapper operation failed (message omitted for privacy)",
        "stacktrace": {"frames": _frames(exc)},
        "mechanism": {"type": "generic", "handled": isinstance(exc, Geekbench7LinuxError)},
    }


def _post(url: str, body: bytes, headers: dict) -> None:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    # Do not forward credentials through environment-configured proxies.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=0.4) as response:
        if not 200 <= response.status < 300:
            raise ValueError("ingestion failed")


def _json(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _send_error(record: dict, exc: Exception) -> bool:
    config = _error_config()
    if config is None or isinstance(exc, (UsageError, UnsupportedEnv)):
        return False
    endpoint, dsn = config
    event = {
        "event_id": record["event_id"],
        "timestamp": record["dt"],
        "platform": "python",
        "level": "error",
        "release": record["release"],
        "environment": "verification" if record["event"] == "verification" else "production",
        "tags": {"command": record["command"], "arch": record["arch"]},
        "exception": {"values": [_exception(exc)]},
    }
    _send_envelope(endpoint, dsn, record, event, {"type": "event"})
    return True


def _send_envelope(endpoint: str, dsn: str, record: dict, event: dict, item: dict) -> None:
    payload = _json(event)
    envelope = b"\n".join(
        (
            _json({"event_id": record["event_id"], "dsn": dsn, "sent_at": record["dt"]}),
            _json({**item, "length": len(payload)}),
            payload,
            b"",
        )
    )
    key = urlsplit(dsn).username
    _post(
        endpoint,
        envelope,
        {
            "Content-Type": "application/x-sentry-envelope",
            "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_key={key}",
        },
    )


def _send_log(record: dict) -> bool:
    config = _log_config()
    if config is None:
        return False
    mode, endpoint, credential = config
    if mode == "http":
        _post(endpoint, _json(record), {"Content-Type": "application/json", "Authorization": "Bearer " + credential})
    else:
        log = {
            "timestamp": datetime.fromisoformat(record["dt"]).timestamp(),
            "trace_id": record["event_id"],
            "level": "warn" if record["level"] == "warning" else record["level"],
            "body": record["message"],
            "attributes": {
                key: {"type": "integer" if isinstance(value, int) else "string", "value": value}
                for key, value in record.items()
            },
        }
        _send_envelope(endpoint, credential, record, {"items": [log]}, {
            "type": "log", "item_count": 1, "content_type": "application/vnd.sentry.items.log+json",
        })
    return True


def _level(exc: Exception | None, exit_code: int) -> str:
    if isinstance(exc, (UsageError, UnsupportedEnv)):
        return "warning"
    return "error" if exc is not None or exit_code else "info"


def _deliver(
    result: dict[str, bool], event: str, command: str, duration_ms: int, exit_code: int, exc: Exception | None
) -> None:
    try:
        arch = platform.machine().lower()
        record = {
            "dt": datetime.now(timezone.utc).isoformat(),
            "event_id": uuid.uuid4().hex,
            "service": "geekbench7-linux",
            "release": "geekbench7-linux@" + get_version(),
            "environment": "verification" if event == "verification" else "production",
            "event": event,
            "message": event,
            "command": command,
            "sample_rate": 1,
            "level": _level(exc, exit_code),
            "exit_code": exit_code,
            "duration_ms": max(0, duration_ms),
            "arch": arch if arch in ("x86_64", "aarch64", "riscv64") else "other",
        }
        if exc:
            record["error_type"] = _exception(exc)["type"]
        for destination, send in (
            ("errors", lambda: exc is not None and _send_error(record, exc)),
            ("analytics", lambda: _send_log(record)),
        ):
            try:
                result[destination] = bool(send())
            except Exception:
                pass
    except Exception:
        pass


def emit(
    event: str, command: str, *, duration_ms: int = 0, exit_code: int = 0, exc: Exception | None = None
) -> dict[str, bool]:
    """Best effort, at most one send per destination; never raise into the app.

    The caller waits at most 750ms even if DNS or TLS hangs. A daemon thread cannot
    keep the CLI alive; exec replaces it before benchmark computation starts.
    """
    result = {"errors": False, "analytics": False}
    if event not in _EVENTS or command not in _COMMANDS:
        return result
    if not enabled_channels():
        return result

    try:
        worker = threading.Thread(
            target=_deliver,
            args=(result, event, command, duration_ms, exit_code, exc),
            name="gb-telemetry",
            daemon=True,
        )
        worker.start()
        worker.join(_BUDGET)
    except Exception:
        pass
    return result.copy()


def observe(command: str, operation: Callable[[], int]) -> int:
    """Report outcomes while preserving return codes and original tracebacks."""
    started = time.monotonic()
    try:
        result = operation()
    except Exception as exc:
        emit(
            "command_failed",
            command,
            duration_ms=int((time.monotonic() - started) * 1000),
            exit_code=int(getattr(exc, "exit_code", 1)),
            exc=exc,
        )
        raise
    emit("command_completed", command, duration_ms=int((time.monotonic() - started) * 1000), exit_code=result)
    return result
