"""Pure local formatting for ordinary literal Telegram MarkdownV2 text."""
from .text_metrics import measure_text


# Telegram Bot API MarkdownV2 ordinary text punctuation, plus literal backslash.
_ORDINARY_ESCAPE_TABLE = str.maketrans({char: "\\" + char for char in "\\_*[]()~`>#+-=|{}.!"})


def escape_telegram_markdown_v2(text: str) -> str:
    """Escape an ordinary literal Telegram MarkdownV2 text fragment.

    Use this for plain text inserted within a developer-written MarkdownV2
    message, outside code/preformatted spans and inline-link destinations.
    Escape exactly the documented punctuation and backslash, preserving
    every other character, including Persian, emoji and whitespace.

    This is not a markup parser, is not idempotent, and is not intended for
    already formatted Markdown, code or URL contexts. Accept the same bounded
    valid plain text as measure_text() (65536 code points, 256 KiB UTF-8).
    The escaped output can be longer; no provider length limit, actual
    rendering, content safety, send operation or network access is implied.
    This provider-specific helper does not apply Bale's formatting rules.
    """
    measure_text(text)
    return text.translate(_ORDINARY_ESCAPE_TABLE)
