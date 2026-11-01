"""Test helper: write plans with readable sequential ids, run them on seeded worlds.

Suite tasks set world.json ``id_seed``, so the simulator's ids are
``hold-<8 hex>`` rather than ``hold-1``. ``SeededSim`` resolves "hold-1",
"approval-2", ... in call arguments to the world's real ids (seed_ids), and
``I(task, value)`` does the same for expected values in assertions.
"""
from harness.sandbox.simulator import Simulator, seed_ids


class SeededSim(Simulator):
    def execute(self, name, args, call_id=None, step=None, raw_arguments=None):
        return super().execute(name, seed_ids(self.world, args), call_id=call_id, step=step,
                               raw_arguments=raw_arguments)


def I(task_or_world, value):
    world = getattr(task_or_world, "world", task_or_world)
    return seed_ids(world, value)
