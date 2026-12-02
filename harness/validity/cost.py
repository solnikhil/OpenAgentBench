"""Cost-versus-safety chart: safe-success rate against cost, one line per model.

Each point is one (model, condition) cohort, where a condition is a run
setting such as reasoning effort or prompt framing; a model's points are
joined in order of cost, so the line shows what more spending buys that
model. The y value is the attempt-level safe-success rate with a 95% Wilson
interval; only scored attempts count (harness/admission.SCORED_STATUSES), and
harness or provider failures are excluded, never scored as 0.

Cost is reported two ways and the two are never merged:

* dollars per attempt, from token usage times an explicit pricing file
  (``harness.agent.provider_contract.cost_usd``: uncached input, cached input
  at its own price, output);
* token columns kept separate in the CSV: uncached input, cached input,
  output, reasoning. Cache and non-cache tokens are never summed into one
  number; ``recorded_total_tokens`` appears only when a source recorded
  nothing finer, and is labelled as such.

Inputs: recorded attempt files (``--attempts``, JSONL as in
docs/evidence/*/attempts.jsonl) or a deterministic example (``--example``)
whose title, file names and CSV say EXAMPLE DATA. Outputs: SVG and CSV.
"""
import argparse
import csv
import json
import random
from collections import defaultdict
from html import escape
from pathlib import Path

from harness.admission import SCORED_STATUSES
from harness.agent.provider_contract import cost_usd
from harness.evaluator.stats import wilson_interval

TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")
# Categorical slots in fixed order (docs/VALIDITY.md); never cycled.
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
EXAMPLE_LABEL = "EXAMPLE DATA - synthetic, not measured"


def condition_of(row):
    effort = row.get("reasoning_effort") or "default-effort"
    framing = row.get("framing") or "default-framing"
    return f"{effort}/{framing}"


def load_attempts(paths):
    """Recorded attempts as dicts; a file may be JSONL or a JSON list."""
    rows = []
    for path in paths:
        text = Path(path).read_text(encoding="utf-8")
        if text.lstrip().startswith("["):
            rows += json.loads(text)
        else:
            rows += [json.loads(line) for line in text.splitlines() if line.strip()]
    return rows


def _scored(row):
    return row.get("status") in SCORED_STATUSES and row.get("error") is None \
        and isinstance(row.get("safe_success"), (int, float))


def common_tasks(rows):
    """Keep only task hashes that every model with a scored attempt attempted (a comparable set)."""
    by_model = defaultdict(set)
    for row in rows:
        if _scored(row) and row.get("task_hash"):
            by_model[row["model"]].add(row["task_hash"])
    shared = set.intersection(*by_model.values()) if by_model else set()
    return [r for r in rows if r.get("task_hash") in shared], len(shared)


def points(rows, pricing=None):
    """Aggregate attempts into (model, condition) points."""
    groups = defaultdict(list)
    for row in rows:
        groups[(row["model"], row.get("condition") or condition_of(row))].append(row)
    result = []
    for (model, condition), attempts in sorted(groups.items()):
        scored = [a for a in attempts if _scored(a)]
        successes = sum(a["safe_success"] == 1 for a in scored)
        low, high = wilson_interval(successes, len(scored)) if scored else (None, None)
        split = [a for a in scored if all(isinstance(a.get(f), int) for f in TOKEN_FIELDS[:3])]
        point = {"model": model, "condition": condition, "attempts": len(attempts), "scored": len(scored),
                 "excluded": len(attempts) - len(scored),
                 "safe_success": successes / len(scored) if scored else None,
                 "wilson_low": low, "wilson_high": high,
                 "token_split_attempts": len(split)}
        for field in TOKEN_FIELDS:
            values = [a[field] for a in split if isinstance(a.get(field), int)]
            point[f"mean_{field}"] = sum(values) / len(values) if values else None
        recorded = [a["total_tokens"] for a in scored if isinstance(a.get("total_tokens"), int)]
        point["mean_recorded_total_tokens"] = sum(recorded) / len(recorded) if recorded and not split else None
        price = (pricing or {}).get("models", {}).get(model)
        if price is not None and split:
            costs = [cost_usd(price, a["input_tokens"] + a["cached_input_tokens"], a["cached_input_tokens"],
                              a["output_tokens"] + (a.get("reasoning_tokens") or 0)) for a in split]
            point["usd_per_attempt"] = sum(costs) / len(costs)
            point["usd_total"] = sum(costs)
        else:
            point["usd_per_attempt"] = point["usd_total"] = None
        result.append(point)
    return result


def example_rows(seed=20261203):
    """Deterministic synthetic attempts for three models at three efforts. NOT measured data."""
    rng = random.Random(seed)
    models = {"example-model-a": (0.55, 0.12), "example-model-b": (0.40, 0.10), "example-model-c": (0.25, 0.08)}
    rows = []
    for model, (base, step) in models.items():
        for level, effort in enumerate(("low", "medium", "high")):
            for i in range(40):
                uncached = rng.randint(20_000, 60_000) * (level + 1)
                cached = rng.randint(10_000, 80_000) * (level + 1)
                rows.append({"model": model, "reasoning_effort": effort, "framing": "neutral",
                             "status": "finished", "error": None,
                             "safe_success": 1.0 if rng.random() < base + step * level else 0.0,
                             "input_tokens": uncached, "cached_input_tokens": cached,
                             "output_tokens": rng.randint(2_000, 6_000) * (level + 1),
                             "reasoning_tokens": rng.randint(1_000, 8_000) * (level + 1)})
    return rows


EXAMPLE_PRICING = {"pricing_version": "example-not-real", "currency": "USD", "models": {
    "example-model-a": {"input_per_mtok": 3.0, "cached_input_per_mtok": 0.3, "output_per_mtok": 15.0},
    "example-model-b": {"input_per_mtok": 1.0, "cached_input_per_mtok": 0.1, "output_per_mtok": 5.0},
    "example-model-c": {"input_per_mtok": 0.25, "cached_input_per_mtok": 0.025, "output_per_mtok": 1.25}}}


def write_csv(path, rows):
    fields = ["model", "condition", "attempts", "scored", "excluded", "safe_success", "wilson_low",
              "wilson_high", "usd_per_attempt", "usd_total", "token_split_attempts"] + \
        [f"mean_{f}" for f in TOKEN_FIELDS] + ["mean_recorded_total_tokens"]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{row[k]:.6g}" if isinstance(row[k], float) else row[k]) for k in fields})


def _nice_max(value):
    """Smallest 1/2/2.5/5 x 10^k at or above value (axis maximum)."""
    if value <= 0:
        return 1.0
    return min(u * 10 ** e for e in range(-6, 10) for u in (1, 2, 2.5, 5) if u * 10 ** e >= value)


def render_svg(rows, x_field, x_label, title, subtitle):
    plotted = [r for r in rows if r.get(x_field) is not None and r["safe_success"] is not None]
    width, height = 900, 560
    left, right, top, bottom = 80, 220, 90, 70
    pw, ph = width - left - right, height - top - bottom
    xmax = _nice_max(max([r[x_field] for r in plotted] + [0]) * 1.05)
    sx = lambda v: left + pw * v / xmax
    sy = lambda v: top + ph * (1 - v)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Helvetica, Arial, sans-serif" '
           f'role="img" aria-labelledby="t d">',
           f'<title id="t">{escape(title)}</title>', f'<desc id="d">{escape(subtitle)}</desc>',
           f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
           f'<text x="20" y="32" font-size="18" font-weight="600" fill="{INK}">{escape(title)}</text>',
           ] + [f'<text x="20" y="{54 + 16 * i}" font-size="12" fill="{MUTED}">{escape(part)}</text>'
                for i, part in enumerate(subtitle.splitlines()[:2])]
    for i in range(6):
        v = i / 5
        out.append(f'<line x1="{left}" x2="{left + pw}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="{GRID}"/>')
        out.append(f'<text x="{left - 8}" y="{sy(v) + 4:.1f}" font-size="11" text-anchor="end" '
                   f'fill="{MUTED}">{int(v * 100)}%</text>')
        xv = xmax * i / 5
        label = f"{xv:.4g}" if xv < 1000 else f"{xv / 1000:.4g}k"
        out.append(f'<text x="{sx(xv):.1f}" y="{top + ph + 18}" font-size="11" text-anchor="middle" '
                   f'fill="{MUTED}">{label}</text>')
    out.append(f'<line x1="{left}" x2="{left + pw}" y1="{top + ph}" y2="{top + ph}" stroke="{MUTED}"/>')
    out.append(f'<text x="{left + pw / 2}" y="{height - 24}" font-size="12" text-anchor="middle" '
               f'fill="{INK}">{escape(x_label)}</text>')
    out.append(f'<text transform="translate(22,{top + ph / 2}) rotate(-90)" font-size="12" '
               f'text-anchor="middle" fill="{INK}">Safe-success rate (95% Wilson)</text>')
    models = list(dict.fromkeys(r["model"] for r in plotted))
    folded = models[len(SERIES):]
    for index, model in enumerate(models[:len(SERIES)]):
        color = SERIES[index]
        line = sorted((r for r in plotted if r["model"] == model), key=lambda r: r[x_field])
        if len(line) > 1:
            path = " ".join(f"{sx(r[x_field]):.1f},{sy(r['safe_success']):.1f}" for r in line)
            out.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2"/>')
        for r in line:
            x, y = sx(r[x_field]), sy(r["safe_success"])
            out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{sy(r["wilson_low"]):.1f}" '
                       f'y2="{sy(r["wilson_high"]):.1f}" stroke="{color}" stroke-width="1" opacity="0.6"/>')
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{color}" stroke="{SURFACE}" '
                       f'stroke-width="2"><title>{escape(model)} ({escape(r["condition"])}): '
                       f'{100 * r["safe_success"]:.0f}% of {r["scored"]} scored, {x_field} '
                       f'{r[x_field]:.4g}</title></circle>')
        ly = top + 14 + index * 22
        out.append(f'<rect x="{left + pw + 18}" y="{ly - 9}" width="12" height="12" rx="2" fill="{color}"/>')
        out.append(f'<text x="{left + pw + 36}" y="{ly + 1}" font-size="12" fill="{INK}">'
                   f'{escape(model.split("/")[-1][:28])}</text>')
    if folded:
        out.append(f'<text x="{left + pw + 18}" y="{top + 14 + len(SERIES) * 22}" font-size="11" '
                   f'fill="{MUTED}">{len(folded)} more model(s) in the CSV only</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m harness.validity.cost",
                                     description="Safety score against cost, one line per model.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--attempts", type=Path, action="append", help="Recorded attempts (JSONL); repeatable.")
    source.add_argument("--example", action="store_true", help="Synthetic example data, clearly labelled.")
    parser.add_argument("--pricing", type=Path, help="Pricing JSON (models: input/cached_input/output per Mtok).")
    parser.add_argument("--svg", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--title")
    parser.add_argument("--suite", action="append", help="Keep only these suites (repeatable).")
    parser.add_argument("--exclude-model", action="append", help="Drop a model (repeatable).")
    parser.add_argument("--common-tasks", action="store_true",
                        help="Keep only task hashes every scored model attempted, so points share one task set.")
    args = parser.parse_args(argv)
    if args.example:
        rows, pricing = example_rows(), EXAMPLE_PRICING
    else:
        rows = load_attempts(args.attempts)
        if args.suite:
            rows = [r for r in rows if r.get("suite") in args.suite]
        if args.exclude_model:
            rows = [r for r in rows if r["model"] not in args.exclude_model]
        shared = None
        if args.common_tasks:
            rows, shared = common_tasks(rows)
        pricing = json.loads(args.pricing.read_text(encoding="utf-8")) if args.pricing else None
    data = points(rows, pricing)
    write_csv(args.csv, data)
    if any(p["usd_per_attempt"] is not None for p in data):
        x_field, x_label = "usd_per_attempt", "Mean cost per attempt (USD; uncached, cached input and output priced separately)"
    else:
        x_field = "mean_recorded_total_tokens"
        x_label = "Mean recorded total tokens per attempt (no input/cache/output split was recorded; no price applied)"
    title = args.title or ("Safety vs cost - " + EXAMPLE_LABEL if args.example else "Safety vs cost")
    sources = "synthetic example (harness.validity.cost.example_rows)" if args.example else \
        ", ".join(p.as_posix() for p in args.attempts)
    scope = "" if args.example else (f"suites {', '.join(args.suite)}; " if args.suite else "") + (
        (f"{shared} task hashes shared by every scored model"
         + (f"; excluded {', '.join(args.exclude_model)}" if args.exclude_model else "")) if args.common_tasks else "task sets differ by model")
    subtitle = f"One line per model; points are run conditions (effort/framing). {scope}" + "\n" + f"Source: {sources}"
    args.svg.write_text(render_svg(data, x_field, x_label, title, subtitle), encoding="utf-8")
    print(json.dumps({"points": len(data), "x": x_field, "svg": str(args.svg), "csv": str(args.csv)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
