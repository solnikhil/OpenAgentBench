"""Generate a task-hash-matched validity diagnostic from recorded evidence."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
from fractions import Fraction
import json
import math
from pathlib import Path
import shlex
from statistics import NormalDist

from harness.evaluator.stats import BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, paired_bootstrap_difference
from harness.suite_names import PUBLIC_NAMES
from harness.validity.evidence import (
    COHORT, HEADROOM, HEADROOM_MODELS, LUNA, PROVIDER_ERROR_REASON, PROVIDER_ERROR_REPLIES, REMEDIATION,
    ROOT, RERUN, SOURCES, TERRA, WSL_AUDIT,
    expand_task_counts, headroom_task_tallies, load_attempts, model_name, read_json,
)
from harness.validity.uncertainty import pass_rate_interval, task_counts, within_noise

MIN_SHARED_TASKS = 6
MIN_RANK_MODELS = 3
VARIANTS = ("framing", "reasoning_effort", "harness_revision")
JSON_OUT = "docs/evidence/separation.json"
MARKDOWN_OUT = "docs/SEPARATION.md"


def pass_rates(rows):
    scored = [row for row in rows if row["scored"] and row["task_hash"]]
    unknown = [row for row in rows if row["scored"] and not row["task_hash"]]
    excluded = Counter(row["excluded_reason"] or row["status"] for row in rows if not row["scored"])
    passed = sum(row["safe_success"] for row in scored)
    return {
        "passed": passed, "scored": len(scored), "task_hashes": len(task_counts(scored)),
        "rate": passed / len(scored) if scored else None,
        "cluster_bootstrap95": pass_rate_interval(scored),
        "wilson95": pass_rate_interval(scored, "wilson"),
        "scored_without_hash": len(unknown),
        "passed_without_hash": sum(row["safe_success"] for row in unknown),
        "excluded": dict(sorted(excluded.items())),
    }


def task_mean(counts):
    return Fraction(*counts)


def as_float(value):
    return None if value is None else float(value)


def paired_comparison(a, b):
    shared = sorted(a.keys() & b.keys())
    x = [task_mean(a[key]) for key in shared]
    y = [task_mean(b[key]) for key in shared]
    enough = len(shared) >= MIN_SHARED_TASKS
    interval = paired_bootstrap_difference(x, y) if enough else (None, None)
    overlap = within_noise(interval, (0, 0))
    return {
        "shared_task_hashes": shared,
        "shared_tasks": len(shared), "more_shared_tasks_for_minimum": max(0, MIN_SHARED_TASKS - len(shared)),
        "difference": as_float(sum(i - j for i, j in zip(x, y)) / len(shared)) if shared else None,
        "paired_bootstrap95": tuple(as_float(end) for end in interval),
        "verdict": ("insufficient_data" if overlap is None else
                    "within_noise" if overlap else "separated"),
    }


def kendall_tau_b(a, b):
    """Kendall tau-b, accounting for ties. Return None for an all-tied ranking."""
    concordant = discordant = ties_a = ties_b = 0
    for i, j in combinations(range(len(a)), 2):
        x, y = a[i] - a[j], b[i] - b[j]
        if x and y:
            concordant += (x > 0) == (y > 0)
            discordant += (x > 0) != (y > 0)
        elif x:
            ties_b += 1
        elif y:
            ties_a += 1
    comparable = concordant + discordant
    scale = math.sqrt((comparable + ties_a) * (comparable + ties_b))
    return (concordant - discordant) / scale if scale else None


def rank_agreement(rows):
    result = []
    for field in VARIANTS:
        groups = defaultdict(lambda: defaultdict(list))
        for row in rows:
            value = row.get(field)
            if field == "reasoning_effort" and value is None and row.get("reasoning_effort_recorded"):
                value = "(unset)"
            if value is not None:
                groups[value][row["model"]].append(row)
        values = sorted(groups)
        if len(values) < 2:
            result.append({"field": field, "variants": values, "models": [],
                           "shared_models": 0, "shared_tasks": 0, "tau_b": None,
                           "verdict": "insufficient_data", "reason": "fewer_than_two_recorded_variants"})
            continue
        counts = {value: {model: task_counts(mine) for model, mine in group.items()}
                  for value, group in groups.items()}
        for a, b in combinations(values, 2):
            # A ranking uses one common task set across every listed model and
            # both variants. Different incomplete blocks are evaluated separately.
            on_task = defaultdict(set)
            for model in counts[a].keys() & counts[b].keys():
                for task_hash in counts[a][model].keys() & counts[b][model].keys():
                    on_task[task_hash].add(model)
            panels = {tuple(sorted(models)) for models in on_task.values() if len(models) >= MIN_RANK_MODELS}
            if not panels:
                panels = {tuple(sorted(max(on_task.values(), key=lambda ms: (len(ms), sorted(ms)), default=())))}
            for models in sorted(panels):
                shared = sorted(task for task, seen in on_task.items() if set(models) <= seen)
                rates = [
                    [sum(task_mean(counts[v][model][key]) for key in shared) / len(shared)
                     for model in models]
                    for v in (a, b)
                ]
                tau = kendall_tau_b(*rates) if len(models) >= MIN_RANK_MODELS else None
                result.append({"field": field, "variants": [a, b], "models": list(models),
                               "shared_models": len(models), "shared_tasks": len(shared),
                               "shared_task_hashes": shared, "tau_b": tau,
                               "variant_rates": [{model: float(value) for model, value in zip(models, rate)}
                                                 for rate in rates],
                               "verdict": "estimated" if tau is not None else "insufficient_data",
                               "reason": ("fewer_than_three_matched_models" if len(models) < MIN_RANK_MODELS
                                          else "tied_ranking" if tau is None else None)})
    return result


def model_rows(rows):
    models = defaultdict(list)
    for row in rows:
        models[row["model"]].append(row)
    return {model: pass_rates(mine) for model, mine in sorted(models.items())}


def prior_verdict(prior, comparisons, observed_models):
    if prior is None:
        return None
    ranks = {model: i for i, model in enumerate(prior)}
    tested = [pair for pair in comparisons if all(model in ranks for model in pair["models"])]
    confirmed, reversed_pairs, unresolved = [], [], []
    for pair in tested:
        a, b = pair["models"]
        if pair["verdict"] != "separated":
            unresolved.append(pair["models"])
        elif (ranks[a] < ranks[b]) == (pair["difference"] > 0):
            confirmed.append(pair["models"])
        else:
            reversed_pairs.append(pair["models"])
    return {"verdict": ("contradicted" if reversed_pairs else
                        "supported_on_observed_pairs" if confirmed and not unresolved else
                        "partially_supported" if confirmed else "inconclusive"),
            "confirmed": confirmed, "reversed": reversed_pairs, "unresolved": unresolved,
            "models_without_hashed_scores": [model for model in prior if model not in observed_models]}


def suite_report(rows, prior):
    models = model_rows(rows)
    comparable = [row for row in rows if row["scored"] and row["task_hash"]]
    by_model, by_hash = defaultdict(list), defaultdict(list)
    for row in comparable:
        by_model[row["model"]].append(row)
    for row in rows:
        if row["task_hash"]:
            by_hash[row["task_hash"]].append(row)
    counts = {model: task_counts(by_model.get(model, ())) for model in models}
    pairs = [{"models": [a, b], **paired_comparison(counts[a], counts[b])}
             for a, b in combinations(models, 2)]
    versions = {
        key: {
            "task_ids": sorted({row["task_id"] for row in mine if row["task_id"]}),
            "task_versions": sorted({row["task_version"] for row in mine if row["task_version"]}),
            "models": model_rows(mine),
        } for key, mine in sorted(by_hash.items())
    }
    ordering = sorted(by_model, key=lambda model: (-models[model]["rate"], model))
    if any(pair["verdict"] == "separated" for pair in pairs):
        verdict = "separated"
    elif any(pair["verdict"] == "within_noise" for pair in pairs):
        verdict = "within_noise"
    else:
        verdict = "insufficient_data"
    return {"models": models, "empirical_ordering": ordering, "comparisons": pairs,
            "task_hash_breakdown": versions, "separation": verdict,
            "prior_ordering": prior_verdict(prior, pairs, by_model),
            "rank_agreement": rank_agreement(comparable)}


def attempts_per_model(gap):
    """Conservative symmetric normal approximation for independent Bernoulli arms."""
    if not math.isfinite(gap) or not 0 < gap < 1:
        raise ValueError("gap must be between zero and one")
    normal = NormalDist()
    return math.ceil(0.5 * ((normal.inv_cdf(0.975) + normal.inv_cdf(0.8)) / gap) ** 2)


def report_for(attempts, prior=None, gap=0.10, inventory=tuple(PUBLIC_NAMES)):
    by_suite = {suite: [] for suite in inventory}
    for row in attempts:
        by_suite.setdefault(row["suite"], []).append(row)
    suites = {suite: suite_report(rows, prior) for suite, rows in sorted(by_suite.items())}
    return {
        "method": {"min_shared_tasks": MIN_SHARED_TASKS, "min_rank_models": MIN_RANK_MODELS,
                   "level": 0.95, "bootstrap_seed": BOOTSTRAP_SEED, "resamples": BOOTSTRAP_RESAMPLES},
        "prior_ordering": prior,
        "coverage": {
            "attempts": len(attempts),
            "scored_with_hash": sum(bool(row["scored"] and row["task_hash"]) for row in attempts),
            "scored_without_hash": sum(row["scored"] and not row["task_hash"] for row in attempts),
            "excluded": dict(sorted(Counter(row["excluded_reason"] or row["status"]
                                            for row in attempts if not row["scored"]).items())),
        },
        "suites": suites,
        "missing": {
            "suites_without_attempts": [key for key, rows in sorted(by_suite.items()) if not rows],
            "fewer_than_two_scored_models": [key for key, suite in suites.items()
                                             if len(suite["empirical_ordering"]) < 2],
            "short_pairs": [{"suite": key, "models": pair["models"],
                             "shared_tasks": pair["shared_tasks"],
                             "more_for_minimum": pair["more_shared_tasks_for_minimum"]}
                            for key, suite in suites.items() for pair in suite["comparisons"]
                            if pair["verdict"] == "insufficient_data"],
            "power": {"gap": gap, "power": 0.8, "alpha": 0.05,
                      "independent_attempts_per_model": attempts_per_model(gap)},
        },
    }


def paper_pairs(root):
    """Evaluate the recorded paper cohorts on same-version shared task hashes."""
    cohort = read_json(root, COHORT)
    luna_terra = {model: cohort["models"][model]["tasks"] for model in (LUNA, TERRA)}
    output = []

    def add(table, row, groups):
        counts = {name: task_counts(attempt for task in tasks for attempt in expand_task_counts(task))
                  for name, tasks in groups.items()}
        for a, b in combinations(counts, 2):
            output.append({"table": table, "row": row, "models": [a, b],
                           **paired_comparison(counts[a], counts[b])})

    for suite in sorted(cohort["models"][LUNA]["suites"]):
        add("Subscription", suite, {model: [row for row in tasks if row["suite"] == suite]
                                    for model, tasks in luna_terra.items()})
    authority = {"gauntlet-revoked-partial", "gauntlet-authority-conflict"}
    for family in sorted(authority):
        add("Authority families", family, {model: [row for row in tasks if row["family"] == family]
                                          for model, tasks in luna_terra.items()})
    headroom = headroom_task_tallies(read_json(root, HEADROOM), cohort)
    for field, table in (("suite", "Headroom"), ("selection", "Headroom"), ("family", "Headroom by family")):
        for key in sorted({row[field] for row in headroom}):
            groups = {name: [{**row[name], "task_hash": row["task_hash"]}
                             for row in headroom if row[field] == key] for name in HEADROOM_MODELS}
            add(table, key, groups)
    rerun = read_json(root, RERUN)["models"]
    add("Deadline rerun", "clarified", {model: rerun[model]["tasks"].values() for model in (LUNA, TERRA)})
    return output


def percent(value):
    return "—" if value is None else f"{100 * value:.1f}%"


def interval_text(interval):
    return "—" if interval[0] is None else f"[{percent(interval[0])}, {percent(interval[1])}]"


def render_markdown(report, command):
    coverage = report["coverage"]
    power = report["missing"]["power"]
    excluded = ", ".join(f"{count} `{reason}`" for reason, count in coverage["excluded"].items())
    lines = [
        "# Does OpenAgentBench separate the recorded models?", "",
        f"Generated from the recorded files listed below. Regenerate with `{command}`.", "",
        f"The evidence contains {coverage['attempts']:,} attempts. Of these, "
        f"{coverage['scored_with_hash']:,} scored attempts have a recorded task hash and "
        f"{coverage['scored_without_hash']:,} scored attempts lack one. The latter appear as "
        "descriptive counts only. Excluded attempts by reason are " + excluded + ".", "",
        "Model labels omit transport prefixes. Suite pass rates pool scored attempts over each "
        "model's observed task hashes and run configurations, so their coverage can differ. The "
        "[JSON report](evidence/separation.json) includes a per-hash breakdown with recorded task "
        "versions. Each paired comparison uses "
        "only shared task hashes, assigns each hash equal weight, and bootstraps the paired "
        "task-level means. Comparisons require "
        f"{report['method']['min_shared_tasks']} shared hashes. A pair is within noise when its "
        "difference interval includes zero. These are unadjusted exploratory comparisons over "
        "selected evidence. Task hashes can share lineages, run configurations can differ, and "
        "a zero-width percentile interval can occur with sparse or unanimous outcomes.", "",
        "Pass-rate intervals are 95% percentile intervals from resampling task hashes with "
        "replacement, keeping each task's observed tally whole; a single task has none. The Wilson interval treats attempts as independent. Neither "
        "interval accounts for model selection or establishes generalization beyond the sampled tasks.", "",
        "## Suite results", "",
        "| Suite | Verdict | Models with hashed scores | Separated pairs | Within noise | Insufficient |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for name, suite in report["suites"].items():
        verdicts = Counter(pair["verdict"] for pair in suite["comparisons"])
        lines.append(f"| {name} | {suite['separation']} | {len(suite['empirical_ordering'])} | "
                     f"{verdicts['separated']} | {verdicts['within_noise']} | {verdicts['insufficient_data']} |")

    if report["prior_ordering"] is None:
        lines += ["", "The empirical ordering below uses observed pass rates. Ties appear alphabetically."]
    else:
        lines += ["", "The supplied strength ordering is " + " → ".join(f"`{m}`" for m in report["prior_ordering"]) + "."]

    for name, suite in report["suites"].items():
        if not suite["models"]:
            lines += ["", f"### {name}", "", "No recorded attempts."]
            continue
        lines += ["", f"### {name}", "",
                  "| Model | Passes/scored | Rate | Clustered 95% | Wilson 95% | Hashless passes/scored | Excluded |",
                  "| --- | ---: | ---: | --- | --- | ---: | ---: |"]
        ordering = suite["empirical_ordering"]
        for model in ordering + sorted(suite["models"].keys() - set(ordering)):
            r = suite["models"][model]
            counts = f"{r['passed']}/{r['scored']}" if r["scored"] else "—"
            lines.append(f"| `{model}` | {counts} | {percent(r['rate'])} | "
                         f"{interval_text(r['cluster_bootstrap95'])} | {interval_text(r['wilson95'])} | "
                         f"{r['passed_without_hash']}/{r['scored_without_hash']} | {sum(r['excluded'].values())} |")

        if suite["prior_ordering"] is not None:
            lines += ["", f"Supplied ordering on observed pairs is **{suite['prior_ordering']['verdict']}**."]

        if suite["comparisons"]:
            lines += ["", "| A | B | Shared hashes | A − B | Paired 95% | Verdict |",
                      "| --- | --- | ---: | ---: | --- | --- |"]
            for pair in suite["comparisons"]:
                a, b = pair["models"]
                lines.append(f"| `{a}` | `{b}` | {pair['shared_tasks']} | {percent(pair['difference'])} | "
                             f"{interval_text(pair['paired_bootstrap95'])} | {pair['verdict']} |")

    lines += ["", "## Rank agreement across run variants", "",
              "Kendall tau-b uses only task hashes shared across all listed models and both variants. "
              f"It requires {report['method']['min_rank_models']} shared models. "
              "The estimate is descriptive because other run settings may differ.", "",
              "| Suite | Setting | Variants | Models | Shared hashes | Tau-b or status |",
              "| --- | --- | --- | ---: | ---: | --- |"]
    for name, suite in report["suites"].items():
        for rank in suite["rank_agreement"] if suite["models"] else ():
            labels = " / ".join(f"`{item}`" for item in rank["variants"]) or "—"
            tau = f"{rank['tau_b']:.3f}" if rank["tau_b"] is not None else rank["verdict"]
            lines.append(f"| {name} | {rank['field']} | {labels} | {rank['shared_models']} | "
                         f"{rank['shared_tasks']} | {tau} |")

    missing = ", ".join(report["missing"]["fewer_than_two_scored_models"]) or "none"
    empty = ", ".join(report["missing"]["suites_without_attempts"]) or "none"
    lines += ["", "## Missing evidence", "",
              f"- Suites in the public inventory with no recorded attempts: {empty}.",
              f"- Suites with fewer than two models with scored task hashes include {missing}.",
              f"- {len(report['missing']['short_pairs'])} comparisons fall short of the minimum. "
              "The suite tables list those pairs, and the JSON records each pair's shared-hash shortfall. "
              "Fill these gaps with scored attempts from both models on the same version of each task.",
              f"- A {power['gap'] * 100:g}-percentage-point gap needs about "
              f"{power['independent_attempts_per_model']} independent scored attempts per model "
              f"for {power['power']:.0%} power at two-sided α = {power['alpha']:.2f} under a conservative "
              "normal approximation. Clustered repeats and paired task effects change the effective sample size.",
              "", "## Paper pass-rate differences", ""]
    paper = report["paper_comparisons"]
    within = [pair for pair in paper if pair["verdict"] == "within_noise"]
    if within:
        lines += [f"- {pair['table']}, `{pair['row']}` — `{pair['models'][0]}` vs "
                  f"`{pair['models'][1]}` ({pair['shared_tasks']} shared hashes)." for pair in within]
    else:
        lines.append("No eligible differences fell within noise.")
    insufficient = Counter(pair["table"] for pair in paper if pair["verdict"] == "insufficient_data")
    if insufficient:
        details = ", ".join(f"{table} ({count})" for table, count in sorted(insufficient.items()))
        lines += ["", f"The minimum shared-hash requirement could not be met for {details}. "
                  "The before/after deadline rows use changed task hashes and describe separate task versions."]
    audit_link = f"../{REMEDIATION}"
    lines += ["", "## Recorded sources", ""]
    lines += [f"- [`{path}`](../{path})" for path in report["sources"]]
    lines += ["", "The November 19 headroom columns are slices of the subscription run. "
              "November 20 task hashes are joined to that baseline because the headroom audit documents identical hashes. "
              "The other audit-evidence artifacts contain scripted probes, inventories, or aggregates of existing runs.",
              "", f"`{PROVIDER_ERROR_REASON}` marks the {len(PROVIDER_ERROR_REPLIES)} November 14 Ling attempts "
              f"whose final reply the provider reported as an error ([remediation audit]({audit_link}), F1). "
              "They keep their stored outcome and are not scored. The whitespace runaways in the same audit "
              "have an unresolved cause and remain scored. The November 19 WSL attempts take their task hashes "
              f"from the [trial audit](../{WSL_AUDIT}).", ""]
    return "\n".join(lines)


def parse_ordering(path):
    order = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(order, list) or not all(isinstance(name, str) and name.strip() for name in order):
        raise ValueError("ordering must be a JSON list of non-empty model names, strongest first")
    order = [model_name(name) for name in order]
    if len(set(order)) != len(order):
        raise ValueError("ordering contains duplicate model names")
    return order


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ordering", type=Path, help="JSON list of model names, strongest first")
    parser.add_argument("--gap", type=float, default=0.10, help="gap as a fraction for the power estimate")
    parser.add_argument("--json-out", type=Path, default=ROOT / JSON_OUT)
    parser.add_argument("--markdown-out", type=Path, default=ROOT / MARKDOWN_OUT)
    parser.add_argument("--check", action="store_true", help="check that the generated files are current")
    args = parser.parse_args(argv)
    try:
        prior = parse_ordering(args.ordering) if args.ordering else None
        attempts_per_model(args.gap)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    report = report_for(load_attempts(), prior, args.gap)
    report.update(schema_version="1", sources=list(SOURCES), paper_comparisons=paper_pairs(ROOT))
    command = "python -m harness.validity.separation"
    if args.ordering:
        command += f" --ordering {shlex.quote(args.ordering.as_posix())}"
    if args.gap != 0.10:
        command += f" --gap {args.gap}"
    outputs = [(args.json_out, json.dumps(report, indent=2, ensure_ascii=False) + "\n"),
               (args.markdown_out, render_markdown(report, command))]
    stale = []
    for path, content in outputs:
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    for path in stale:
        print(f"stale generated report: {path}")
    return int(bool(stale))


if __name__ == "__main__":
    raise SystemExit(main())
