from __future__ import annotations

from email_validator import EmailNotValidError, validate_email as validate_address


def normalize_email(value: object) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip()
    if not candidate:
        return None
    try:
        return validate_address(candidate, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None
