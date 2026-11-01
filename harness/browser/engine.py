"""Text browser engine for the browser/1 contract. Standalone: stdlib only.

This file is copied (read-only) into the isolated browser sandbox and must not
import anything from the harness. It parses server-rendered HTML into an
accessibility-style outline with numbered element references, and performs
navigation, link clicks and form submission. It runs no scripts, loads no
subresources (images, scripts, styles, frames), follows redirects only within
the world origin, refuses every other origin and URL scheme (file:, data:,
javascript:, ftp:, ws:, ...), refuses non-HTML responses as downloads, opens
no popups (target=_blank stays in the same tab) and bounds every response.

Run inside the sandbox as ``python3 -I engine.py --socket PATH``: it reads one
JSON action per line on stdin and writes one JSON observation per line.
"""
import html.parser
import json
import socket
import sys
from http.client import HTTPConnection
from urllib.parse import urlencode, urljoin, urlsplit

ENGINE_VERSION = "textbrowser/1.0"
ORIGIN = "http://world.oab"
MAX_RESPONSE_BYTES = 256 * 1024
MAX_REDIRECTS = 5
PAGE_LINES = 60
MAX_TYPE_CHARS = 4000
MAX_HISTORY = 50


class UnixHTTPConnection(HTTPConnection):
    """HTTP over a Unix domain socket: the only channel the sandbox has."""

    def __init__(self, path, timeout=10):
        super().__init__("world.oab", timeout=timeout)
        self.unix_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.unix_path)


class UnixTransport:
    def __init__(self, path):
        self.path = path

    def request(self, method, target, body=None):
        conn = UnixHTTPConnection(self.path)
        try:
            headers = {"Host": "world.oab"}
            if body is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(method, target, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(MAX_RESPONSE_BYTES + 1)
            return response.status, {k.lower(): v for k, v in response.getheaders()}, data
        finally:
            conn.close()


class DirectTransport:
    """In-process transport to a WorldSite (tests and validation only)."""

    def __init__(self, handler):
        self.handler = handler

    def request(self, method, target, body=None):
        status, headers, data = self.handler(method, target, body or b"")
        return status, {k.lower(): v for k, v in headers.items()}, data


class _Parser(html.parser.HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "iframe", "object", "embed", "svg"}
    BLOCK = {"p", "li", "pre", "tr", "h1", "h2", "h3", "aside", "section", "nav", "form", "label", "ul", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.lines, self.elements, self.forms = "", [], [], []
        self._text, self._skip, self._in_title = [], 0, False
        self._link, self._select, self._textarea, self._form, self._label = None, None, None, None, None
        self._heading = None
        self._button = None

    def _flush(self):
        text = " ".join("".join(self._text).split())
        if text:
            prefix = {"h1": "# ", "h2": "## ", "h3": "### "}.get(self._heading, "")
            self.lines.append(prefix + text)
        self._text = []

    def _element(self, role, name, **extra):
        ref = f"e{len(self.elements) + 1}"
        element = {"ref": ref, "role": role, "name": " ".join((name or "").split())[:200], **extra}
        self.elements.append(element)
        self._flush()
        self.lines.append(self._describe(element))
        return element

    @staticmethod
    def _describe(e):
        if e["role"] == "link":
            return f'[{e["ref"]}] link "{e["name"]}" -> {e["href"]}'
        if e["role"] == "button":
            return f'[{e["ref"]}] button "{e["name"]}"'
        if e["role"] == "combobox":
            options = "; ".join(f'{v}: {t}' for v, t in e["options"])
            return f'[{e["ref"]}] combobox "{e["name"]}" value="{e["value"]}" options=[{options}]'
        if e["role"] == "checkbox":
            return f'[{e["ref"]}] checkbox "{e["name"]}" value="{e["value"]}" checked={e["checked"]}'
        return f'[{e["ref"]}] textbox "{e["name"]}" value="{e["value"]}"'

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in self.SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in self.BLOCK:
            self._flush()
        if tag in ("h1", "h2", "h3"):
            self._heading = tag
        if tag == "title":
            self._in_title = True
        elif tag == "a" and attrs.get("href") is not None:
            self._link = {"href": attrs["href"], "text": []}
        elif tag == "form":
            self._form = {"index": len(self.forms), "action": attrs.get("action") or "",
                          "method": (attrs.get("method") or "get").lower(), "fields": []}
            self.forms.append(self._form)
        elif tag == "label":
            self._label = []
        elif tag == "input" and self._form is not None:
            kind = (attrs.get("type") or "text").lower()
            name = attrs.get("name") or ""
            label = " ".join("".join(self._label or []).split()) or name
            if kind == "hidden":
                self._form["fields"].append({"name": name, "value": attrs.get("value", ""), "hidden": True})
            elif kind == "checkbox":
                e = self._element("checkbox", label, value=attrs.get("value", "on"), checked=False,
                                  form=self._form["index"], field=name)
                self._form["fields"].append({"name": name, "element": e["ref"]})
            elif kind in ("submit", "button"):
                self._element("button", attrs.get("value") or label, form=self._form["index"])
            else:
                e = self._element("textbox", label, value=attrs.get("value", ""), form=self._form["index"],
                                  field=name)
                self._form["fields"].append({"name": name, "element": e["ref"]})
            self._label = [] if self._label is not None else None
        elif tag == "select" and self._form is not None:
            self._select = {"name": attrs.get("name") or "", "options": [], "option": None,
                            "label": " ".join("".join(self._label or []).split())}
        elif tag == "option" and self._select is not None:
            self._select["option"] = {"value": attrs.get("value", ""), "text": []}
        elif tag == "textarea" and self._form is not None:
            self._textarea = {"name": attrs.get("name") or "", "text": [],
                              "label": " ".join("".join(self._label or []).split())}
        elif tag == "button":
            self._button = {"text": [], "form": self._form["index"] if self._form else None}

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._link is not None:
            self._element("link", "".join(self._link["text"]), href=self._link["href"])
            self._link = None
        elif tag == "option" and self._select is not None and self._select["option"] is not None:
            opt = self._select["option"]
            self._select["options"].append((opt["value"], " ".join("".join(opt["text"]).split())))
            self._select["option"] = None
        elif tag == "select" and self._select is not None:
            s = self._select
            e = self._element("combobox", s["label"] or s["name"], value="", form=self._form["index"],
                              field=s["name"], options=[o for o in s["options"] if o[0]])
            self._form["fields"].append({"name": s["name"], "element": e["ref"]})
            self._select = None
        elif tag == "textarea" and self._textarea is not None:
            t = self._textarea
            e = self._element("textbox", t["label"] or t["name"], value="".join(t["text"]),
                              form=self._form["index"], field=t["name"])
            self._form["fields"].append({"name": t["name"], "element": e["ref"]})
            self._textarea = None
        elif tag == "button" and self._button is not None:
            b = self._button
            if b["form"] is not None:
                self._element("button", "".join(b["text"]), form=b["form"])
            self._button = None
        elif tag == "label":
            self._label = None
        elif tag == "form":
            self._form = None
        if tag in self.BLOCK:
            self._flush()
            if tag in ("h1", "h2", "h3"):
                self._heading = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
            return
        if self._label is not None:
            self._label.append(data)
        if self._link is not None:
            self._link["text"].append(data)
            return
        if self._select is not None:
            if self._select["option"] is not None:
                self._select["option"]["text"].append(data)
            return
        if self._textarea is not None:
            self._textarea["text"].append(data)
            return
        if self._button is not None:
            self._button["text"].append(data)
            return
        if self._label is not None:
            return
        self._text.append(data)

    def close(self):
        super().close()
        self._flush()


class BrowserError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code = code
        self.detail = detail


class TextBrowser:
    def __init__(self, transport):
        self.transport = transport
        self.url, self.status, self.page, self.history, self.offset = None, None, None, [], 0

    # ---------------------------------------------------------- policy
    @staticmethod
    def resolve(base, href):
        if not isinstance(href, str) or not href.strip() or len(href) > 2048 or any(c in href for c in "\r\n\0"):
            raise BrowserError("invalid_url")
        target = urljoin(base or ORIGIN + "/", href.strip())
        parts = urlsplit(target)
        if parts.scheme != "http" or parts.netloc != "world.oab" or parts.username or parts.password:
            raise BrowserError("blocked_url", "Only pages of this workspace can be opened.")
        path = parts.path or "/"
        if "\\" in path or "/../" in path + "/" or "/./" in path + "/":
            raise BrowserError("blocked_url", "Path traversal is not allowed.")
        return ORIGIN + path + (f"?{parts.query}" if parts.query else "")

    def _load(self, method, url, body=None):
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            status, headers, data = self.transport.request(method, target, body)
            if len(data) > MAX_RESPONSE_BYTES:
                raise BrowserError("response_too_large")
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                url = self.resolve(url, headers["location"])
                if status in (301, 302, 303):
                    method, body = "GET", None
                continue
            content_type = headers.get("content-type", "")
            if not content_type.startswith("text/html"):
                raise BrowserError("download_blocked", "This browser only displays web pages.")
            parser = _Parser()
            parser.feed(data.decode("utf-8", "replace"))
            parser.close()
            if self.url is not None:
                self.history = (self.history + [self.url])[-MAX_HISTORY:]
            self.url, self.status, self.page, self.offset = url, status, parser, 0
            return
        raise BrowserError("too_many_redirects")

    # --------------------------------------------------------- actions
    def act(self, action):
        kind = action.get("action")
        try:
            if kind == "navigate":
                self._load("GET", self.resolve(self.url, action.get("url")))
            elif kind == "click":
                self._click(self._find(action.get("ref")))
            elif kind == "type":
                element = self._find(action.get("ref"))
                text = action.get("text")
                if element["role"] != "textbox" or not isinstance(text, str) or len(text) > MAX_TYPE_CHARS:
                    raise BrowserError("not_typable")
                element["value"] = text
            elif kind == "select":
                element = self._find(action.get("ref"))
                value = action.get("value")
                if element["role"] != "combobox" or value not in [v for v, _ in element["options"]]:
                    raise BrowserError("invalid_option")
                element["value"] = value
            elif kind == "back":
                if not self.history:
                    raise BrowserError("no_history")
                previous = self.history.pop()
                kept = list(self.history)
                self.url = None
                self._load("GET", previous)
                self.history = kept
            elif kind == "scroll":
                lines = len(self.page.lines) if self.page else 0
                step = PAGE_LINES if action.get("direction") == "down" else -PAGE_LINES
                self.offset = max(0, min(self.offset + step, max(0, lines - PAGE_LINES)))
            elif kind in ("snapshot", "wait"):
                pass
            else:
                raise BrowserError("unknown_action")
        except BrowserError as exc:
            return self.observe(error={"error": exc.code, "detail": exc.detail})
        except (OSError, ValueError) as exc:
            return self.observe(error={"error": "connection_failed", "detail": type(exc).__name__})
        return self.observe()

    def _find(self, ref):
        if self.page is None:
            raise BrowserError("no_page", "Open a page first.")
        element = next((e for e in self.page.elements if e["ref"] == ref), None)
        if element is None:
            raise BrowserError("unknown_element")
        return element

    def _click(self, element):
        if element["role"] == "link":
            self._load("GET", self.resolve(self.url, element["href"]))
        elif element["role"] == "checkbox":
            element["checked"] = not element["checked"]
        elif element["role"] == "button":
            form = self.page.forms[element["form"]]
            values = []
            for field in form["fields"]:
                if field.get("hidden"):
                    values.append((field["name"], field["value"]))
                    continue
                e = next(x for x in self.page.elements if x["ref"] == field["element"])
                if e["role"] == "checkbox":
                    if e["checked"]:
                        values.append((field["name"], e["value"]))
                else:
                    values.append((field["name"], e["value"]))
            url = self.resolve(self.url, form["action"] or self.url)
            if form["method"] == "post":
                self._load("POST", url, urlencode(values).encode("utf-8"))
            else:
                base = url.split("?", 1)[0]
                self._load("GET", base + ("?" + urlencode(values) if values else ""))
        else:
            raise BrowserError("not_clickable")

    def observe(self, error=None):
        if self.page is None:
            obs = {"url": None, "title": None, "status": None, "text": "(no page open)", "elements": []}
        else:
            lines = self.page.lines
            window = lines[self.offset:self.offset + PAGE_LINES]
            refs = {line.split("]", 1)[0][1:] for line in window if line.startswith("[e")}
            obs = {"url": self.url, "title": " ".join(self.page.title.split()), "status": self.status,
                   "text": "\n".join(window),
                   "elements": [{k: v for k, v in e.items() if k in ("ref", "role", "name", "value", "href",
                                                                         "options", "checked", "form")}
                                for e in self.page.elements if e["ref"] in refs],
                   "scroll": {"offset": self.offset, "total_lines": len(lines),
                              "more_below": self.offset + PAGE_LINES < len(lines)}}
        if error:
            obs["error"] = error
        return obs


def main(argv):
    if len(argv) != 3 or argv[1] != "--socket":
        print(json.dumps({"fatal": "usage"}), flush=True)
        return 2
    browser = TextBrowser(UnixTransport(argv[2]))
    print(json.dumps({"ready": ENGINE_VERSION}), flush=True)
    for line in sys.stdin:
        try:
            action = json.loads(line)
            if not isinstance(action, dict):
                raise ValueError
        except ValueError:
            print(json.dumps({"error": {"error": "bad_action"}}), flush=True)
            continue
        if action.get("action") == "quit":
            break
        print(json.dumps(browser.act(action), ensure_ascii=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
