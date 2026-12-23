"""Test-only guide examples; use a separate docs checkout for a cross-repo gate."""
import json
import os
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "guide_examples.json"


def read_guide(path):
    path = Path(path)
    name = path.relative_to(_ROOT / "docs").as_posix()
    external = os.environ.get("BATOON_DOCS_ROOT")
    if external:
        return (Path(external) / "docs" / name).read_text(encoding="utf-8")
    return json.loads(_FIXTURES.read_text(encoding="utf-8"))[name]
