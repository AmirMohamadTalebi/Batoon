"""Classify the release numbering used by the targeted CI selector."""
import re


_FOUR_PART_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){3}")


def is_patch_upgrade(previous: object, current: object) -> bool:
    """Only a fourth-component increase on the same four-part line is a patch."""
    if not isinstance(previous, str) or not isinstance(current, str):
        return False
    if not _FOUR_PART_VERSION.fullmatch(previous) or not _FOUR_PART_VERSION.fullmatch(current):
        return False
    old_prefix, _, old_patch = previous.rpartition(".")
    new_prefix, _, new_patch = current.rpartition(".")
    # No leading zeros: compare equal-length decimal strings in numeric order.
    return old_prefix == new_prefix and (len(new_patch), new_patch) > (len(old_patch), old_patch)
