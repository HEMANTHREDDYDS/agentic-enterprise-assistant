"""Structured logging for MCP tools.

Logs go to stderr as one JSON object per line. stdout is
reserved for the MCP stdio protocol.
"""

import hashlib
import json
import logging
import sys
from datetime import datetime, timezone


def configure_logging(level: str = "INFO") -> logging.Logger:

    logger = logging.getLogger("enterprise_mcp")

    if not logger.handlers:

        handler = logging.StreamHandler(sys.stderr)

        handler.setFormatter(logging.Formatter("%(message)s"))

        logger.addHandler(handler)

        logger.propagate = False

    logger.setLevel(level.upper())

    return logger


def fingerprint(value: str) -> dict:
    """Describe a query or payload without logging it."""

    return {

        "sha256": hashlib.sha256(
            value.encode("utf-8")
        ).hexdigest()[:12],

        "length": len(value)

    }


def log_event(logger: logging.Logger, **fields):

    fields = {

        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        **fields

    }

    level = (
        logging.WARNING
        if fields.get("status") == "error"
        else logging.INFO
    )

    logger.log(
        level,
        json.dumps(fields, default=str)
    )
