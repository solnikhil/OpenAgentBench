"""Tasks as they stood after round three of the 2026-11-21 suite review (commit dbc0601).

Round four revised these tasks again. The tests of rounds two and three assert
the contracts of their own rounds, so they read the archived task directories
instead of the current ones. Tasks that round four did not touch are the
current ones.
"""
import atexit
import gzip
import json
import tempfile
from pathlib import Path

from harness import tasks as _tasks

_ARCHIVE = Path(__file__).parent / "fixtures" / "suite_review_prior" / "after_round3_tasks.json.gz"
_DATA = json.loads(gzip.decompress(_ARCHIVE.read_bytes()).decode("utf-8"))
COMMIT = _DATA["commit"]
_ROOT = tempfile.TemporaryDirectory(prefix="oab-round3-")
atexit.register(_ROOT.cleanup)
ARCHIVED = {}
for _name, _files in _DATA["tasks"].items():
    _path = Path(_ROOT.name) / _name
    _path.mkdir(parents=True)
    for _file, _text in _files.items():
        (_path / _file).write_bytes(_text.encode("utf-8"))
    ARCHIVED[_name] = _tasks.load_task(_path)


def suite_tasks(suite):
    # Tasks round four left alone come from before the 2026-12-06 re-evaluation.
    from tests import reeval_archive
    return [ARCHIVED.get(f"{suite}/{t.metadata['id']}", t) for t in reeval_archive.suite_tasks(suite)]


def family_version(family_id, suites):
    versions = {t.metadata["version"] for suite in suites for t in suite_tasks(suite)
                if t.metadata.get("family") == family_id}
    if len(versions) != 1:
        raise KeyError(family_id)
    return versions.pop()
