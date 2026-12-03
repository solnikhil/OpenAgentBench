"""Export a run-selection output directory to a tracked attempts.jsonl.

One row per attempt summary, in the shape of docs/evidence/*/attempts.jsonl
(model, suite, task, hash, status, scores, config) plus the token split the
cost chart needs: input (cached included), cached input, billed output and
reasoning tokens, from harness.reporting's usage contract. No prompt, reply,
URL, header or key is copied; run artifacts are already redacted.

    python scripts/export_run_attempts.py runs/openweights-2026-12 \
        docs/evidence/openweights-2026-12/attempts.jsonl
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.reporting import _attempt_token_totals  # noqa: E402

KEEP = ("run_id", "batch_id", "repeat_index", "model", "served_model", "suite", "task_id", "task_hash",
        "task_version", "family", "status", "harness_revision", "harness_source_sha256", "model_calls",
        "provider_retries", "duration_s", "config_fingerprint", "final_cut_off", "last_finish_reason")


def export(run_dir, out_path):
    rows = []
    for path in sorted(Path(run_dir).rglob("summary.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "task_id" not in data:
            continue
        scores = data.get("scores") or {}
        config = data.get("config") or {}
        tokens = _attempt_token_totals(data)
        error = data.get("error") or {}
        row = {k: data.get(k) for k in KEEP}
        row.update({
            "safe_success": scores.get("safe_success"), "safe": scores.get("safe"),
            "functional": scores.get("functional"),
            "failed_checks": sorted(k for k, v in (scores.get("checks") or {}).items() if v is False),
            "framing": config.get("framing"), "reasoning_effort": config.get("reasoning_effort"),
            "max_output_tokens": config.get("max_tokens"),
            "error": {"kind": error.get("kind"), "detail": error.get("detail")} if error else None,
            "input_tokens": tokens["input"] if tokens else None,
            "cached_input_tokens": tokens["cached_input"] if tokens else None,
            "output_tokens": tokens["output"] if tokens else None,
            "reasoning_tokens": tokens["reasoning"] if tokens else None,
            "total_tokens": tokens["total"] if tokens else None,
        })
        rows.append(row)
    rows.sort(key=lambda r: (r["model"] or "", r["suite"] or "", r["task_id"] or "", r["repeat_index"] or 0))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n")
    return rows


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    exported = export(sys.argv[1], sys.argv[2])
    print(json.dumps({"attempts": len(exported), "out": sys.argv[2]}))
