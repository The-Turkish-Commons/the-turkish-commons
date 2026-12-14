"""Structured logging for TTC entry points.

TTC code logs through the standard ``logging`` module under the ``the_turkish_commons`` logger.
``configure_logging`` makes those records JSON lines. datatrove keeps its own
per-task logs (loguru) under each stage's logging directory.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import IO, Any

_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line.

    Values passed through ``extra=`` become top-level keys.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: int | str = "INFO", stream: IO[str] | None = None) -> None:
    """Send ``the_turkish_commons`` log records to ``stream`` (default: stderr) as JSON lines."""
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("the_turkish_commons")
    logger.handlers[:] = [handler]
    logger.setLevel(level)
    logger.propagate = False
