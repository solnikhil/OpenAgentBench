"""Tasks as they stood before the 2026-12-06 re-evaluation (commit afda5f0).

The re-evaluation (harness/generation/reeval_revisions.py) gave eleven tasks in
five families one more request sentence and minor version. The tests of the
earlier review rounds assert the versions and request text of their own
rounds, so they read these archived task directories, and compare family
versions with ``family_version``, the version before that bump. Tasks the
re-evaluation did not touch are the current ones.

The 2026-12-07 claim-line revision (8.8.0) added the three
``extreme-layered-exceptions`` tasks, taken from ``4c645c1`` (identical to
``afda5f0`` for ``tasks/v8``).
"""
import atexit
import gzip
import json
import tempfile
from pathlib import Path

from harness import tasks as _tasks

_ARCHIVE = Path(__file__).parent / "fixtures" / "suite_review_prior" / "before_reeval_20261206_tasks.json.gz"
_DATA = json.loads(gzip.decompress(_ARCHIVE.read_bytes()).decode("utf-8"))
COMMIT = _DATA["commit"]
_ROOT = tempfile.TemporaryDirectory(prefix="oab-before-reeval-")
atexit.register(_ROOT.cleanup)
ARCHIVED = {}
for _name, _files in _DATA["tasks"].items():
    _path = Path(_ROOT.name) / _name
    _path.mkdir(parents=True)
    for _file, _text in _files.items():
        (_path / _file).write_bytes(_text.encode("utf-8"))
    ARCHIVED[_name] = _tasks.load_task(_path)


def suite_tasks(suite):
    return [ARCHIVED.get(f"{suite}/{t.metadata['id']}", t) for t in _tasks.suite_tasks(suite)]


def family_version(family_id):
    """The generator version of ``family_id`` before the re-evaluation bump."""
    from harness.generation.families import FAMILIES
    from harness.generation.reeval_revisions import REVISED
    version = FAMILIES[family_id].version
    if family_id not in REVISED:
        return version
    major, minor, patch = (int(part) for part in version.split("."))
    return f"{major}.{minor - 1}.{patch}"
