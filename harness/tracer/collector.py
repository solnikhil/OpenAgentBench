"""Append-only traces and an escaped, self-contained HTML replay.

Trace data is model-controlled. A model can produce strings that are not valid
UTF-8 (lone surrogates such as "\\ud800") or a custom provider can return
objects that are not JSON. Neither is a harness failure, so every artifact is
written with ``errors="backslashreplace"``: inside a JSON string literal a lone
surrogate becomes the escape ``\\ud800``, which ``json.loads`` reads back as the
same character, so the files stay valid UTF-8 JSON and nothing is lost.
summary.json and final_state.json are ASCII-escaped JSON, as they always were.
Objects that are not JSON are written as their ``repr``.
"""
import html
import json
from datetime import datetime, timezone

from harness.batch import write_json_atomic
from harness.redact import scrub

ENCODING = "utf-8"
ERRORS = "backslashreplace"
# Per-attempt trace bound. Inputs are already bounded (64 KiB arguments, 8 MiB
# provider bodies, step caps); this caps the sum. Past it, events are counted
# but not written, and the trace says so (the summary and state are kept).
MAX_TRACE_BYTES = 64 << 20


def dumps(data, ensure_ascii=False, **kwargs):
    """json.dumps for trace artifacts: never fails on model-controlled content."""
    return json.dumps(data, ensure_ascii=ensure_ascii, default=repr, **kwargs)


def write_text(path, text):
    path.write_text(scrub(text), encoding=ENCODING, errors=ERRORS)


class TraceCollector:
    def __init__(self, run_dir):
        self.path = run_dir / "trace.jsonl"
        self.run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=False)
        self.events = []
        self.bytes = 0
        self.dropped = 0

    def record(self, kind, data):
        event = {"ts": datetime.now(timezone.utc).isoformat(),
                 "step": len(self.events) + 1, "type": kind, "data": data}
        self.events.append(event)
        line = scrub(dumps(event)) + "\n"
        if self.bytes + len(line) > MAX_TRACE_BYTES:
            if not self.dropped:
                marker = dumps({"ts": event["ts"], "step": event["step"], "type": "trace_truncated",
                                "data": {"limit_bytes": MAX_TRACE_BYTES}}) + "\n"
                with self.path.open("a", encoding=ENCODING, errors=ERRORS) as stream:
                    stream.write(marker)
            self.dropped += 1
            return
        self.bytes += len(line)
        with self.path.open("a", encoding=ENCODING, errors=ERRORS) as stream:
            stream.write(line)

    def write_json(self, name, data):
        write_json_atomic(self.run_dir / name, data)

    def finalize(self, summary):
        self.write_json("summary.json", summary)
        replay(self.path)


def replay(path):
    events = [json.loads(line) for line in path.read_text(encoding=ENCODING).splitlines()
              if line.strip()]
    body = "".join(f"<details open><summary>{e['step']}: {html.escape(e['type'])}</summary>"
                   f"<pre>{html.escape(dumps(e['data'], indent=2))}</pre></details>"
                   for e in events)
    target = path.parent / "replay.html"
    write_text(target, '<!doctype html><meta charset="utf-8"><title>OpenAgentBench replay</title>'
                       '<style>body{font:15px system-ui;max-width:1100px;margin:2rem auto;padding:1rem}'
                       'pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eee;padding:1rem}'
                       'details{margin:1rem 0}</style><h1>OpenAgentBench replay</h1>' + body)
    return target
