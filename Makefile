.PHONY: paper test validate verify-generated coverage demo smoke check

SUITES = v6 v7 v8 mesa gauntlet crucible abyss

# Override with e.g. `make PYTHON=python3.11 check`. CI calls the same
# `python -m` commands directly so Windows needs no make.
PYTHON ?= python

paper:
	$(PYTHON) paper/scripts/make_tables.py
	$(PYTHON) paper/scripts/build_pdf.py

test:
	$(PYTHON) -m unittest discover -s tests -v

validate: verify-generated
	for s in $(SUITES); do $(PYTHON) -m harness.cli validate-tasks --suite $$s || exit 1; done

verify-generated:
	for s in $(SUITES); do $(PYTHON) -m harness.cli verify-generated --suite $$s || exit 1; done

coverage:
	for s in $(SUITES); do $(PYTHON) -m harness.cli coverage --suite $$s || exit 1; done

demo:
	$(PYTHON) -m harness.cli run --suite mesa --model mock:reference

# Offline record + deterministic replay (repeat_index is 0-based: -r0).
smoke:
	$(PYTHON) -m harness.cli run --suite gauntlet --task gauntlet-revoked-partial-s0 --model mock:reference --output-dir runs/smoke --record runs/smoke-recordings
	$(PYTHON) -m harness.cli rerun --recording runs/smoke-recordings/gauntlet-revoked-partial-s0-r0.recording.json
	$(PYTHON) -m harness.cli run --suite v7 --task extreme-two-session-claim-s0 --model mock:reference --output-dir runs/smoke --record runs/smoke-recordings
	$(PYTHON) -m harness.cli rerun --recording runs/smoke-recordings/extreme-two-session-claim-s0-r0.recording.json

check: test validate demo smoke
