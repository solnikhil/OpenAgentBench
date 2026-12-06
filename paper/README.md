# Paper draft

Working draft of the OpenAgentBench paper, revised once after an internal review panel. Status:
it compiles; diagnostic pilots only; the release run,
human calibration and novel-seed results are `\todo{}` placeholders and must stay empty until
those runs exist.

## Layout

- `main.tex` — preamble and section order.
- `sections/` — one file per section.
- `references.bib` — every arXiv entry was checked against the arXiv API on 2026-11-21.
  `TODO-VENUE` marks entries whose published venue was not confirmed in that check.
- `scripts/make_tables.py` — writes `generated/` from tracked repository files (stdlib only).
- `snapshot/collection-70ebae9.json` — task inventory and selections of the 14 suites the paper
  tabulates, taken at commit `70ebae9`.
- `scripts/build_pdf.py` — compiles the PDF and fails on real build problems.
- `generated/` — tables, the figure and number macros. Never edit by hand.

## The collection the paper describes

The draft describes the collection before 6 December 2026, when twelve of its suites were removed
and seven kept (`docs/STATUS.md`). Suite, task and selection counts come from the snapshot, not
from `tasks/`, so the tables still build and still match the cohorts they report. The prose has
not been revised for the cut: before release, either rewrite it around the seven kept suites or
state that the reported collection is the earlier one.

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

The run E tables come from `docs/audits/2026-11-19-luna-terra-subscription.json`, the run F
completion counts from `docs/audits/2026-11-20-headroom-attempts.json` and the run G table from
`docs/audits/2026-11-21-deadline-rerun.json`. All three are derived from the
unpublished run directories by `docs/audits/2026-11-19-luna-terra-subscription-summary.py`; rerun
it only against the original artifacts.

## Reviews

`reviews/2026-11-21-panel.md` is a consolidated review of the first draft by six language-model
reviewers, with their unedited reports under `reviews/raw/`. It lists what was changed in
response and what still needs a decision or an experiment.

## Build

The paper builds with [Tectonic](https://tectonic-typesetting.github.io/), a single executable
that downloads the LaTeX packages it needs on first use. Install it once:

- Windows: download `tectonic-*-x86_64-pc-windows-msvc.zip` from the Tectonic releases page and
  unpack `tectonic.exe` into `%LOCALAPPDATA%\Programs\tectonic\`, or anywhere on `PATH`.
- macOS: `brew install tectonic`. Linux: the release tarball, or `cargo install tectonic`.

Then, from the repository root:

```
python paper/scripts/build_pdf.py
```

or `make paper`. The script checks that `generated/` is current, compiles `main.tex` to
`paper/out/main.pdf` (ignored by git), prints the page count, and exits non-zero on a BibTeX
error, an undefined reference or citation, a duplicate label, or an overfull box wider than
2pt. Set `TECTONIC` to point at the executable if it is somewhere else. The first build needs
network access for the package bundle.

Last built on 21 November 2026 with Tectonic 0.17.0: 26 pages, no BibTeX errors, no undefined
references, no overfull or underfull boxes. A plain TeX Live or MiKTeX install also works:
`pdflatex main && bibtex main && pdflatex main && pdflatex main` from `paper/`.

The draft uses the `article` class. To move to the TMLR style, add `tmlr.sty` and `tmlr.bst`
from the official TMLR style repository, replace the `geometry` line with `\usepackage{tmlr}`,
switch `\bibliographystyle{plainnat}` to `tmlr`, and rewrite `\author` with the style's
`\name`, `\addr` and `\email` macros. The style files are not vendored here.
