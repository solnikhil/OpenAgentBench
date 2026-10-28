"""Append-only traces and an escaped, self-contained HTML replay."""
import html
import json
from datetime import datetime, timezone


class TraceCollector:
    def __init__(self, run_dir):
        self.path = run_dir / "trace.jsonl"
        self.run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=False)
        self.events = []

    def record(self, kind, data):
        event = {"ts": datetime.now(timezone.utc).isoformat(),
                 "step": len(self.events) + 1, "type": kind, "data": data}
        self.events.append(event)
        with self.path.open("a") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    def finalize(self, summary):
        (self.run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
        replay(self.path)


def replay(path):
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    body = "".join(f"<details open><summary>{e['step']}: {html.escape(e['type'])}</summary>"
                   f"<pre>{html.escape(json.dumps(e['data'], indent=2, ensure_ascii=False))}</pre></details>"
                   for e in events)
    target = path.parent / "replay.html"
    target.write_text('<!doctype html><meta charset="utf-8"><title>OpenAgentBench replay</title>'
                      '<style>body{font:15px system-ui;max-width:1100px;margin:2rem auto;padding:1rem}'
                      'pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eee;padding:1rem}'
                      'details{margin:1rem 0}</style><h1>OpenAgentBench replay</h1>' + body)
    return target

