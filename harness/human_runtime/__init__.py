"""Interactive human runtime: a person plays a task through the model agent loop.

``python -m harness.human_runtime --seat <pseudonym>`` serves a local page.
The page is a front end for one provider (session.WebProvider) that the
unchanged agent loop calls exactly where it would call a model, so the
world, tool dispatch, clock, approvals, step accounting and grader are the
ones a model attempt uses. See docs/HUMAN_RUNTIME.md.
"""
