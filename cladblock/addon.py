"""No request bodies, response bodies, browsing history or headers are logged."""
from collections import Counter
from html.parser import HTMLParser
import re

from mitmproxy import http

MAX_HTML = 4 * 1024 * 1024
DESTINATIONS = {
    "iframe": "subdocument", "frame": "subdocument", "style": "stylesheet",
    "video": "media", "audio": "media", "empty": "xmlhttprequest",
    "worker": "script", "sharedworker": "script", "serviceworker": "script",
}
GLOBALS = """const scriptletGlobals = new Proxy(new Map(), {
    get(map, key) {
        if (['get','set','has','delete'].includes(key)) return map[key].bind(map);
        return map.get(key);
    },
    set(map, key, value) { map.set(key, value); return true; }
});
let deAmpEnabled = false;
"""


class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.head = None
        self.nonce = ""
        self.classes = set()
        self.ids = set()
        self.started = False
        self.meta_csp = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and (attrs.get("http-equiv") or "").lower() == "content-security-policy":
            self.meta_csp = True
        if tag == "head" and not self.started and self.head is None:
            line, col = self.getpos()
            self.head = (line - 1, col + len(self.get_starttag_text()))
        if tag in ("body", "script", "template", "textarea", "noscript"):
            self.started = True
        if tag == "script" and not self.nonce:
            nonce = attrs.get("nonce") or ""
            if re.fullmatch(r"[a-zA-Z0-9+/_=-]{8,256}", nonce):
                self.nonce = f' nonce="{nonce}"'
        if len(self.classes) < 4000:
            self.classes.update((attrs.get("class") or "").split())
        if attrs.get("id") and len(self.ids) < 4000:
            self.ids.add(attrs["id"])


def inject(body, url, engine):
    doc = Document()
    doc.feed(body)
    doc.close()
    if doc.head is None or doc.meta_csp:
        return body
    selectors, script = engine.page(url, list(doc.classes), list(doc.ids))
    parts = []
    if script and not re.search(r"</script", script, re.I):
        parts.append(f'<script{doc.nonce}>(()=>{{\n{GLOBALS}{script}\n}})();</script>')
    css = "".join(s + "{display:none!important}" for s in sorted(selectors)
                  if not any(c in s for c in "{}<@"))
    if css:
        parts.append(f'<style{doc.nonce}>{css}</style>')
    line, col = doc.head
    pos = sum(len(s) + 1 for s in body.split("\n", line)[:line]) + col
    return body[:pos] + "".join(parts) + body[pos:]


class Filter:
    def __init__(self, engine, pattern):
        self.enabled = True
        self.engine = engine
        self.direct = re.compile(pattern + "$", re.I)
        self.counts = Counter()

    def excluded(self, request):
        return not self.enabled or bool(self.direct.search(request.host.rstrip(".")))

    def requestheaders(self, flow):
        req = flow.request
        if self.excluded(req):
            return
        dest = req.headers.get("sec-fetch-dest", "other")
        kind = DESTINATIONS.get(dest, dest)
        source = req.headers.get("referer") or req.headers.get("origin") or req.url
        self.counts["requests"] += 1
        if self.engine.blocked(req.url, source, kind, req.method):
            self.counts["blocked"] += 1
            flow.response = http.Response.make(204, b"", {"Cache-Control": "no-store"})
        elif req.method not in ("GET", "HEAD"):
            req.stream = True

    def responseheaders(self, flow):
        res = flow.response
        mime = res.headers.get("content-type", "").split(";")[0].strip().lower()
        if (res.status_code != 200 or flow.request.method != "GET" or mime != "text/html"
                or self.excluded(flow.request) or "content-disposition" in res.headers
                or "no-transform" in res.headers.get("cache-control", "").lower()):
            if res.status_code >= 200 and res.status_code not in (204, 304):
                res.stream = True
            return
        flow.metadata["filter_html"] = True

    def response(self, flow):
        res = flow.response
        if not self.enabled or not flow.metadata.get("filter_html") or res.stream or not res.raw_content:
            return
        try:
            content = res.content
            if len(content) > MAX_HTML:
                return
            body = content.decode("utf-8")
            result = inject(body, flow.request.url, self.engine)
            if result == body:
                return
            res.content = result.encode("utf-8")
            for key in ("etag", "last-modified", "content-md5", "digest", "content-digest"):
                res.headers.pop(key, None)
            res.headers["cache-control"] = "private, no-store"
            self.counts["modified"] += 1
        except (ValueError, UnicodeError, AssertionError, RecursionError):
            self.counts["skipped"] += 1
