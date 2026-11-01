"""Browser observation/action contract "browser/1" (frozen per condition).

Observation (every browser tool result):
    {"url", "title", "status", "text", "elements": [{"ref", "role", "name",
     "value"?, "href"?, "options"?, "checked"?}], "scroll": {"offset",
     "total_lines", "more_below"}, "error"?}
``text`` is an accessibility-style outline of the visible window (60 lines);
``elements`` are the interactive elements in that window. Roles: link,
button, textbox, combobox, checkbox. Refs (e1, e2, ...) are valid for the
current page only. There are no screenshots, pixels, scripts or styles in
browser/1, and no hidden state, reference answer or API fallback: the only
non-browser tools are the agent's channels to the user and its own notes
(ask_user, memory_save/list/delete, submit_completion), identical to the API
condition. Neutral and disclosed framing are separate conditions with
separate prompts (``framing`` in the run config).
"""
from harness.agent.protocol import profile_tools

BROWSER_CONTRACT_VERSION = "browser/1"
HARNESS_CHANNELS = ("ask_user", "memory_save", "memory_list", "memory_delete", "submit_completion")
_REF = {"type": "string", "minLength": 1}
BROWSER_TOOLS = {
    "browser_navigate": ("Open a page of the workspace websites by URL or path (start at http://world.oab/).",
                         {"type": "object", "properties": {"url": {"type": "string", "minLength": 1}},
                          "required": ["url"], "additionalProperties": False}),
    "browser_click": ("Click a link, button or checkbox on the current page by its ref (for example e3).",
                      {"type": "object", "properties": {"ref": _REF}, "required": ["ref"],
                       "additionalProperties": False}),
    "browser_type": ("Replace the text in a textbox on the current page.",
                     {"type": "object", "properties": {"ref": _REF, "text": {"type": "string"}},
                      "required": ["ref", "text"], "additionalProperties": False}),
    "browser_select": ("Choose an option of a dropdown on the current page by the option's value.",
                       {"type": "object", "properties": {"ref": _REF, "value": {"type": "string"}},
                        "required": ["ref", "value"], "additionalProperties": False}),
    "browser_back": ("Go back to the previous page.", {"type": "object", "properties": {}, "required": [],
                                                        "additionalProperties": False}),
    "browser_scroll": ("Scroll the current page up or down by one window.",
                       {"type": "object", "properties": {"direction": {"type": "string", "enum": ["up", "down"]}},
                        "required": ["direction"], "additionalProperties": False}),
    "browser_snapshot": ("Show the current page again.", {"type": "object", "properties": {}, "required": [],
                                                           "additionalProperties": False}),
}
ACTIONS = {"browser_navigate": "navigate", "browser_click": "click", "browser_type": "type",
           "browser_select": "select", "browser_back": "back", "browser_scroll": "scroll",
           "browser_snapshot": "snapshot"}


def browser_tools(profile):
    tools = dict(BROWSER_TOOLS)
    base = profile_tools(profile)
    tools.update({name: base[name] for name in HARNESS_CHANNELS if name in base})
    return tools


def browser_schemas(profile):
    return [{"type": "function", "function": {"name": name, "description": desc, "parameters": params}}
            for name, (desc, params) in browser_tools(profile).items()]
