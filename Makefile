.PHONY: test validate demo

test:
	python -m unittest discover -s tests -v

validate:
	python -m harness.cli validate-tasks

demo:
	python -m harness.cli run --suite v0 --model mock:reference

