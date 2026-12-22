"""Classify the release numbering used by the targeted CI selector."""
import re


_FOUR_PART_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){3}")


def allows_path_selection(previous: object, current: object) -> bool:
    """Cadence numbers do not classify risk. Invalid, backward or Beta transitions are full."""
    if not isinstance(previous, str) or not isinstance(current, str):
        return False
    if not _FOUR_PART_VERSION.fullmatch(previous) or not _FOUR_PART_VERSION.fullmatch(current):
        return False
    # Also cover the four-part spelling of the Beta milestone; a three-part spelling
    # already fails the strict routine format above. No version is bumped here.
    if current == "1.0.0.0" and current != previous:
        return False

    def key(version: str) -> tuple[tuple[int, str], ...]:
        return tuple((len(component), component) for component in version.split("."))

    return key(current) >= key(previous)
