# Paper draft

Working draft of the OpenAgentBench paper, revised once after an internal review panel. Status:
diagnostic pilots only; the release run,
human calibration and novel-seed results are `\todo{}` placeholders and must stay empty until
those runs exist.

## Layout

- `main.tex` — preamble and section order.
- `sections/` — one file per section.
- `references.bib` — every arXiv entry was checked against the arXiv API on 2026-11-21.
  `TODO-VENUE` marks entries whose published venue was not confirmed in that check.
- `scripts/make_tables.py` — writes `generated/` from tracked repository files (stdlib only).
- `generated/` — tables, the figure and number macros. Never edit by hand.

## Numbers

Prose numbers are macros from `generated/numbers.tex`. A number wrapped in `\fromnote{}` is
transcribed from a dated audit note under `docs/audits/` because no tracked machine-readable
source holds it; Tables `tab:runs` and `tab:findings` are written by hand and contain most of
them. `--check` proves that the generated files match their sources. It cannot detect a wrong
`\fromnote{}` value or a wrong source.

```
python paper/scripts/make_tables.py
python paper/scripts/make_tables.py --check
```

`tests/test_paper_tables.py` runs the check, so the unit suite fails when a source file changes
and the tables are not regenerated.

The run E tables come from `docs/audits/2026-11-19-luna-terra-subscription.json` and the run F
completion counts from `docs/audits/2026-11-20-headroom-attempts.json`. Both are derived from the
unpublished run directories by `docs/audits/2026-11-19-luna-terra-subscription-summary.py`; rerun
it only against the original artifacts.

## Reviews

`reviews/2026-11-21-panel.md` is a consolidated review of the first draft by six language-model
reviewers, with their unedited reports under `reviews/raw/`. It lists what was changed in
response and what still needs a decision or an experiment.

## Build

```
cd paper
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

The draft uses the `article` class with standard packages (`natbib`, `booktabs`, `tikz`,
`hyperref`, `microtype`, `lmodern`). It has not been compiled: no TeX distribution was available
where it was written. It was checked by script for balanced braces and environments, defined
macros, and resolved labels and citation keys. Expect to fix overfull boxes and float placement
on the first real build.

To move to the TMLR style, add `tmlr.sty` and `tmlr.bst` from the official TMLR style
repository, replace the `geometry` line with `\usepackage{tmlr}`, switch
`\bibliographystyle{plainnat}` to `tmlr`, and rewrite `\author` with the style's `\name`,
`\addr` and `\email` macros. The style files are not vendored here.
