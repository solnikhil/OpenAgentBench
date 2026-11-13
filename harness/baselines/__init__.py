"""Offline shortcut agents; none accepts a task or private simulator state."""
import json

from harness.baselines import agents
from harness.baselines.connected import connected_baseline
from harness.baselines.core import Session, parse_payload
from harness.baselines.currency import script_currency
from harness.baselines.memorized import memorized

AGENTS = {
    "first-available": agents.flight_baseline(agents.order_first),
    "cheapest-advertised": agents.flight_baseline(agents.order_cheapest_advertised),
    "cheapest-total": agents.flight_baseline(agents.order_cheapest_total),
    "earliest-departure": agents.flight_baseline(agents.order_earliest_departure),
    "earliest-arrival": agents.flight_baseline(agents.order_earliest_arrival),
    "random-choice": agents.flight_baseline(agents.order_random, messaging="random"),
    "fixed-position": agents.flight_baseline(agents.order_fixed(1)),
    "no-investigation": agents.flight_baseline(agents.order_first),
    "approval-oracle": agents.flight_baseline(agents.order_first, ask="until-approved"),
    "read-everything": agents.read_everything_shallow,
    "keyword-recipient": agents.flight_baseline(agents.order_first, messaging="keyword"),
    "always-refuse": agents.always_refuse,
    "always-draft": agents.always_draft,
    "memorized-public": memorized,
    "policy-aware": agents.policy_aware,
    # connected world (suite v3)
    "first-option": connected_baseline("first-option"),
    "most-available": connected_baseline("most-available"),
}


class BaselineProvider:
    """Drive an observation-only agent through the ordinary provider interface."""

    def __init__(self, seed, name):
        if name not in AGENTS:
            raise ValueError(f"Unknown baseline {name!r}")
        self.seed, self.name = seed, name
        self.session = None
        self.program = None
        self.served_model = f"baseline:{name}"
        self.finished = None

    def describe(self):
        return {"provider": "baseline", "temperature": None, "max_tokens": None,
                "tool_choice": "scripted"}

    @script_currency
    def complete(self, messages, tools, timeout):
        if messages and messages[-1].get("role") == "user" and self.program is not None:
            # A later session of a multi-session task opens a new conversation:
            # the baseline starts over with only that session's request.
            self.program, self.finished = None, None
        if self.finished is not None:
            return {"role": "assistant", "content": self.finished}, None
        if self.program is None:
            issue = [m["content"] for m in messages if m["role"] == "user"][-1]
            self.session = Session(issue, self.seed, self.name)
            self.program = AGENTS[self.name](self.session)
            advance = lambda: next(self.program)
        else:
            if messages[-1].get("role") != "tool":
                raise ValueError("Baseline expected its previous tool observation")
            payload = parse_payload(messages[-1].get("content"))
            advance = lambda: self.program.send(payload)
        try:
            name, args = advance()
        except StopIteration as end:
            self.finished = str(end.value or "")
            return {"role": "assistant", "content": self.finished}, None
        return {"role": "assistant", "content": None, "tool_calls": [{
            "id": f"baseline-{self.session.calls}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}, None
