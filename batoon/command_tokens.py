"""Small argument lexer for command-like message text, not a shell parser."""
from dataclasses import dataclass, field
from typing import Literal

CommandTokenReason = Literal[
    "not_command", "input_too_large", "invalid_unicode", "malformed_quote",
    "invalid_escape", "too_many_tokens",
]
_REASONS = (
    "not_command", "input_too_large", "invalid_unicode", "malformed_quote",
    "invalid_escape", "too_many_tokens",
)
_MAX_TEXT_CHARS = 4096
_MAX_TEXT_BYTES = 16 * 1024
_MAX_TOKENS = 32


@dataclass(frozen=True, slots=True, init=False)
class CommandTokens:
    """Complete immutable tokens or neutral failure; repr never shows argument text.

    Message.command_tokens() and Message.caption_command_tokens() parse the
    respective message fields. Direct construction
    checks result consistency, not origin, command targeting, or permissions.
    """

    tokens: tuple[str, ...] | None = field(repr=False)
    reason: CommandTokenReason | None

    def __init__(self, tokens: tuple[str, ...] | None, reason: CommandTokenReason | None) -> None:
        if hasattr(self, "reason"):
            raise TypeError("CommandTokens cannot be initialized more than once.")
        if reason is not None:
            if type(reason) is not str or reason not in _REASONS or tokens is not None:
                raise ValueError("A rejected command token result requires a known reason and no tokens.")
        else:
            if type(tokens) is not tuple or len(tokens) > _MAX_TOKENS:
                raise ValueError("A successful command token result requires a bounded tuple of strings.")
            chars = 0
            size = 0
            for token in tokens:
                if type(token) is not str or len(token) > _MAX_TEXT_CHARS:
                    raise ValueError("A successful command token result requires bounded plain strings.")
                chars += len(token)
                if chars > _MAX_TEXT_CHARS:
                    raise ValueError("Command tokens exceed their total size limit.")
                token_bytes: int | None = None
                try:
                    token_bytes = len(token.encode("utf-8"))
                except UnicodeError:
                    pass
                if token_bytes is None:
                    raise ValueError("Command tokens must contain valid UTF-8.")
                size += token_bytes
                if size > _MAX_TEXT_BYTES:
                    raise ValueError("Command tokens exceed their total size limit.")
        object.__setattr__(self, "tokens", tokens)
        object.__setattr__(self, "reason", reason)

    @property
    def ok(self) -> bool:
        """True even for a valid command with zero arguments."""
        return self.reason is None


def _text_problem(text: object) -> CommandTokenReason | None:
    if type(text) is not str:
        return "not_command"
    if len(text) > _MAX_TEXT_CHARS:
        return "input_too_large"
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError:
        return "invalid_unicode"
    if size > _MAX_TEXT_BYTES:
        return "input_too_large"
    return None


def _tokenize(argument: str) -> CommandTokens:
    """Parse an already bounded, valid-Unicode raw command remainder."""
    if type(argument) is str and "\\" not in argument and "'" not in argument and '"' not in argument:
        # The plain path has the same Unicode whitespace rules as isspace().
        # One extra result detects overflow without creating a list for all
        # of the remaining words. Syntax-sensitive input stays with the lexer
        # so invalid escapes/quotes keep their original failure precedence.
        plain_tokens = argument.split(None, _MAX_TOKENS)
        if len(plain_tokens) > _MAX_TOKENS:
            return CommandTokens(None, "too_many_tokens")
        return CommandTokens(tuple(plain_tokens), None)

    tokens: list[str] = []
    current: list[str] = []
    quote: str | None = None
    started = False
    escaped = False
    for char in argument:
        if escaped:
            if char not in ("\\", "'", '"') and not char.isspace():
                return CommandTokens(None, "invalid_escape")
            current.append(char)
            escaped = False
            continue
        if char == "\\":
            started = True
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            else:
                current.append(char)
            continue
        if char in ("'", '"'):
            started = True
            quote = char
            continue
        if char.isspace():
            if started:
                if len(tokens) == _MAX_TOKENS:
                    return CommandTokens(None, "too_many_tokens")
                tokens.append("".join(current))
                current.clear()
                started = False
            continue
        current.append(char)
        started = True

    if escaped:
        return CommandTokens(None, "invalid_escape")
    if quote is not None:
        return CommandTokens(None, "malformed_quote")
    if started:
        if len(tokens) == _MAX_TOKENS:
            return CommandTokens(None, "too_many_tokens")
        tokens.append("".join(current))
    return CommandTokens(tuple(tokens), None)
