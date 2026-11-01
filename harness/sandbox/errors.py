"""Exceptions shared by the simulator and its connected-world services."""


class ToolFailure(Exception):
    """A model-attributable failed call. ``observation`` is what the model sees."""

    def __init__(self, outcome, error, observation=None):
        super().__init__(error)
        self.outcome = outcome
        self.error = error
        self.observation = observation if observation is not None else {"error": error}
