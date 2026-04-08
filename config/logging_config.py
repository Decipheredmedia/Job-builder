"""
Structured logging configuration.

Provides pretty console output and JSON file logging.
Falls back gracefully when structlog is not installed.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path
from typing import Any

# ── structlog optional integration ───────────────────────────────────────────
try:
    import structlog  # type: ignore[import-untyped]

    _STRUCTLOG_AVAILABLE = True
except ImportError:
    _STRUCTLOG_AVAILABLE = False


# ── Coloured stdlib formatter ─────────────────────────────────────────────────
_LEVEL_COLORS: dict[str, str] = {
    "DEBUG": "\033[36m",     # cyan
    "INFO": "\033[32m",      # green
    "WARNING": "\033[33m",   # yellow
    "ERROR": "\033[31m",     # red
    "CRITICAL": "\033[35m",  # magenta
}
_RESET = "\033[0m"


class _ColorFormatter(logging.Formatter):
    """Stdlib formatter that adds ANSI colours to the level name."""

    FMT = "%(asctime)s %(levelname)-8s %(name)s — %(message)s"
    DATEFMT = "%Y-%m-%d %H:%M:%S"

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        color = _LEVEL_COLORS.get(record.levelname, "")
        record.levelname = f"{color}{record.levelname}{_RESET}"
        formatter = logging.Formatter(self.FMT, datefmt=self.DATEFMT)
        return formatter.format(record)


class _JsonFormatter(logging.Formatter):
    """Minimal JSON formatter for file output (no extra deps)."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        import json
        from datetime import datetime, timezone

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _configure_structlog(log_level: str, log_file: Path | None) -> None:
    """Configure structlog with pretty console + JSON file processors."""
    import structlog  # noqa: PLC0415

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Console handler — pretty
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processor=structlog.dev.ConsoleRenderer(colors=sys.stdout.isatty()),
            foreign_pre_chain=shared_processors,
        )
    )

    handlers: list[logging.Handler] = [console_handler]

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,  # 10 MB
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                processor=structlog.processors.JSONRenderer(),
                foreign_pre_chain=shared_processors,
            )
        )
        handlers.append(file_handler)

    root = logging.getLogger()
    root.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    root.handlers.clear()
    for h in handlers:
        root.addHandler(h)


def _configure_stdlib(log_level: str, log_file: Path | None) -> None:
    """Configure stdlib logging with coloured console + JSON file output."""
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(numeric_level)
    root.handlers.clear()

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(numeric_level)
    if sys.stdout.isatty():
        console_handler.setFormatter(_ColorFormatter())
    else:
        console_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-8s %(name)s — %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
    root.addHandler(console_handler)

    # File handler (JSON)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(_JsonFormatter())
        root.addHandler(file_handler)


def setup_logging(
    log_level: str = "INFO",
    log_file: Path | None = None,
) -> None:
    """
    Initialise application logging.

    Parameters
    ----------
    log_level:
        One of DEBUG / INFO / WARNING / ERROR / CRITICAL.
    log_file:
        Optional path for a rotating JSON log file.  When *None* only the
        console handler is registered.  Defaults to ``data/logs/app.log``
        when called via :func:`setup_logging_from_settings`.
    """
    if _STRUCTLOG_AVAILABLE:
        _configure_structlog(log_level, log_file)
    else:
        _configure_stdlib(log_level, log_file)

    logging.getLogger(__name__).debug(
        "Logging initialised",
        extra={"log_level": log_level, "log_file": str(log_file)},
    )


def setup_logging_from_settings() -> None:
    """Convenience wrapper that reads :class:`~config.settings.Settings`."""
    from config.settings import get_settings  # noqa: PLC0415

    s = get_settings()
    setup_logging(
        log_level=s.LOG_LEVEL,
        log_file=s.LOGS_DIR / "app.log",
    )
