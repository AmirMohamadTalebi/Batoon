"""Two explicit Persian letter equivalences for already validated text."""


def _fold_persian_letters(text: str) -> str:
    """Map only Arabic yeh/kaf to Persian yeh/kaf, with no other changes."""
    return text.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")
