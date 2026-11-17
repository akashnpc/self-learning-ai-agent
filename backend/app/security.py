"""Detection and redaction of sensitive data (keys, passwords, card numbers, ...).

Used to (a) refuse to save such data as long-term memory, (b) scrub it from
task text, feedback comments and log lines before anything is persisted.
"""

import logging
import re

_PATTERNS: dict[str, re.Pattern[str]] = {
    "api_key": re.compile(
        r"\b(?:gsk_|sk-|sk_live_|pk_live_|ghp_|gho_|github_pat_|xox[baprs]-|AKIA)[A-Za-z0-9_\-]{10,}"
    ),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "password": re.compile(
        r"(?i)\b(?:password|passwd|pwd|passcode|pin)\b\s*(?:is|=|:)\s*\S+"
    ),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "bearer_token": re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"),
}
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _card_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            spans.append(m.span())
    return spans


def find_sensitive(text: str) -> list[str]:
    """Return the kinds of sensitive data found in `text` (empty list if none)."""
    kinds = [name for name, pat in _PATTERNS.items() if pat.search(text)]
    if _card_spans(text):
        kinds.append("card_number")
    return kinds


def redact(text: str) -> str:
    for pat in _PATTERNS.values():
        text = pat.sub("[REDACTED]", text)
    for start, end in reversed(_card_spans(text)):
        text = text[:start] + "[REDACTED]" + text[end:]
    return text


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs sensitive values from every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # never break logging
            pass
        return True
