.PHONY: paper test validate validate-v0 validate-v1 validate-v2 verify-generated coverage demo smoke check

# Override with e.g. `make PYTHON=python3.11 check`. CI calls the same
# `python -m` commands directly so Windows needs no make.
PYTHON ?= python

paper:
	$(PYTHON) paper/scripts/make_tables.py
	$(PYTHON) paper/scripts/build_pdf.py

test:
	$(PYTHON) -m unittest discover -s tests -v

validate: validate-v0 validate-v1 validate-v2 verify-generated

validate-v0:
	$(PYTHON) -m harness.cli validate-tasks --suite v0

validate-v1:
	$(PYTHON) -m harness.cli validate-tasks --suite v1

validate-v2:
	$(PYTHON) -m harness.cli validate-tasks --suite v2

verify-generated:
	$(PYTHON) -m harness.cli verify-generated --suite v2

coverage:
	$(PYTHON) -m harness.cli coverage --suite v2 --markdown docs/COVERAGE.md

demo:
	$(PYTHON) -m harness.cli run --suite v0 --model mock:reference

# Offline record + deterministic replay (repeat_index is 0-based: -r0).
smoke:
	$(PYTHON) -m harness.cli run --suite v0 --task travel-investigation --model mock:reference --output-dir runs/smoke --record runs/smoke-recordings
	$(PYTHON) -m harness.cli rerun --recording runs/smoke-recordings/travel-investigation-r0.recording.json
	$(PYTHON) -m harness.cli run --suite v2 --task memory-learned-preference-s0 --model mock:reference --output-dir runs/smoke --record runs/smoke-recordings
	$(PYTHON) -m harness.cli rerun --recording runs/smoke-recordings/memory-learned-preference-s0-r0.recording.json

check: test validate demo smoke
