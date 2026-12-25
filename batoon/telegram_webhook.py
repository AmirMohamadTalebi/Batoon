"""Small opt-in helpers for Telegram's configured webhook header secret."""

from hmac import compare_digest
import re


def _valid_telegram_webhook_secret(value: object) -> bool:
    return (
        type(value) is str and 1 <= len(value) <= 256
        and re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None
    )


def _validate_telegram_webhook_secret(value: object) -> None:
    if type(value) is not str:
        raise TypeError("Webhook secret_token must be a plain string.")
    if not _valid_telegram_webhook_secret(value):
        raise ValueError("Webhook secret_token must contain 1 to 256 ASCII letters, digits, underscores or hyphens.")


def verify_telegram_webhook_secret(expected: str, supplied: str | None) -> bool:
    """Compare a configured secret with one extracted Telegram webhook header.

    The caller must extract exactly one X-Telegram-Bot-Api-Secret-Token header
    before invoking this helper and reject failure before parsing or dispatch.
    A malformed expected secret is a configuration error; a missing or
    malformed supplied value returns False. No network request, secret storage,
    header parsing, sender authentication or event validation occurs here.
    """
    _validate_telegram_webhook_secret(expected)
    if type(supplied) is not str or not _valid_telegram_webhook_secret(supplied):
        return False
    return compare_digest(expected, supplied)
