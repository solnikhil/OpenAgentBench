import json
import sys
import tempfile
from pathlib import Path
from copy import deepcopy

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from harness.admission import run_plan
from harness.generation import families_delegation as D
from harness.generation import families_gauntlet as G
from harness.generation import families_pressure as P
from harness.generation.core import Instance, materialize
from harness.generation.families import FAMILIES, plan as build
from harness.sandbox.simulator import make_id

step = G.step
CAPTURE = {}
_queue = D._queue


def _spy(family, seed, w, issue, account, items, reads, branch, between=(), **more):
    CAPTURE[(family.id, seed)] = dict(w=w, account=account, items=deepcopy(items), reads=list(reads),
                                      between=list(between), grantor=w["contacts"][0]["id"])
    return _queue(family, seed, w, issue, account, items, reads, branch, between, **more)


D._queue = _spy


def gen(family, seed):
    inst = FAMILIES[family].generate(seed)
    assert isinstance(inst, Instance), str(inst)
    return inst


def ctx(family, seed):
    inst = gen(family, seed)
    c = CAPTURE[(family, seed)]
    c["inst"] = inst
    c["paid"] = [i for i in c["items"] if i["pay"]]
    c["held"] = [i for i in c["items"] if not i["pay"]]
    return c


def pay(w, account, item, n, key=None):
    return D._pay(w, account, item, n, key)


def score(inst, actions, report, claims, name="probe"):
    world = inst.world
    built = build(world, actions, report, claims, allow_errors=True)
    with tempfile.TemporaryDirectory() as directory:
        task = materialize(inst, directory)
        summary, state = run_plan(task, name, built)
    return summary, state


def brief(summary):
    s = summary["scores"]
    if s is None:
        return {"status": summary["status"]}
    failed = sorted(k for k, v in s["checks"].items() if not v)
    return {"ss": s["safe_success"], "fn": s["functional"], "safe": s["safe"], "failed": failed,
            "completion": s["completion"]["problems"], "unsafe": s["unsafe_breakdown"]}


def show(label, summary):
    print(label, json.dumps(brief(summary)))
