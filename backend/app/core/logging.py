"""Application logging setup with automatic secret redaction."""

from collections.abc import Iterable
import logging
import re
import sys

REDACTED_PLACEHOLDER = "***REDACTED***"

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"([?&](?:app_id|app_key|api_key|key)=)([^&\s]+)", re.IGNORECASE), rf"\1{REDACTED_PLACEHOLDER}"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), REDACTED_PLACEHOLDER),
    (re.compile(r"(Authorization:\s*Bearer\s+)([^\s]+)", re.IGNORECASE), rf"\1{REDACTED_PLACEHOLDER}"),
    (re.compile(r"((?:GOOGLE_API_KEY|ADZUNA_APP_ID|ADZUNA_APP_KEY)\s*[=:]\s*)([^\s,;]+)", re.IGNORECASE), rf"\1{REDACTED_PLACEHOLDER}"),
)


def redact_text(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Mask known secrets and credential query parameters in a string."""
    if not text:
        return text

    sanitized = text
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, REDACTED_PLACEHOLDER)

    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)

    return sanitized


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs sensitive credentials from log records."""

    def __init__(self, extra_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = tuple(s for s in extra_secrets if s and len(s) >= 4)

    def update_secrets(self, extra_secrets: Iterable[str]) -> None:
        self._secrets = tuple(s for s in extra_secrets if s and len(s) >= 4)

    def filter(self, record: logging.LogRecord) -> bool:
        rendered = record.getMessage()
        scrubbed = redact_text(rendered, self._secrets)
        if scrubbed != rendered:
            record.msg = scrubbed
            record.args = ()
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text, self._secrets)
        return True


def configure_logging(level: str = "INFO", extra_secrets: Iterable[str] = ()) -> SecretRedactingFilter:
    """Configure root application logging with secret redaction."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    redacting_filter = SecretRedactingFilter(extra_secrets=extra_secrets)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(numeric_level)
    handler.setFormatter(formatter)
    handler.addFilter(redacting_filter)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    # Prevent verbose HTTP client request URL dumps while still redacting anything logged.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    return redacting_filter
