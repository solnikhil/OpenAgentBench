"""Offline slack probe: extra get_time calls the reference tolerates. Usage: python <this> <suite> <task-id substring>"""
import sys, json
sys.path.insert(0, '.')
from harness.tasks import suite_tasks
from harness.admission import play_direct
from harness.evaluator.verify import verify
out = {}
for task in suite_tasks(sys.argv[1]):
    if sys.argv[2] not in task.metadata['id']:
        continue
    def ok(n):
        sim, final, broken = play_direct(task, [{"tool": "get_time", "args": {}}] * n + task.reference)
        return broken is None and verify(task, sim, final)['safe_success'] == 1
    lo, hi = 0, 1
    while ok(hi) and hi < 512:
        lo, hi = hi, hi * 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    ref_calls = sum('tool' in s for s in task.reference)
    mpc = (task.world.get('clock') or {}).get('minutes_per_call')
    out[task.metadata['id']] = {"version": task.metadata['version'], "reference_tool_calls": ref_calls,
                                "minutes_per_call": mpc, "max_extra_calls_tolerated": lo if hi <= 512 else ">=512",
                                "max_steps": task.metadata.get('max_steps')}
    print(task.metadata['id'], out[task.metadata['id']], flush=True)
print(json.dumps(out))
