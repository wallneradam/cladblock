import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from mitmproxy.test import tflow
from cladblock import lists, routing
from cladblock.addon import Filter, inject
from cladblock._filter import Blocker
from cladblock.server import refresh


class Routing(unittest.TestCase):
    def test_verify_scope(self):
        check = routing.pac(12345, routing.bypass_pattern(), verify=True) + """
        for (const host of ['example.org', 'www.youtube.com', 'youtube.com', 'example.com',
                            'example.org.evil.test', 'accounts.google.com', 'claude.ai']) {
            const allowed = ['example.org', 'www.youtube.com'].includes(host);
            if (FindProxyForURL('https://' + host + '/', host).startsWith('PROXY') !== allowed)
                throw Error(host);
            if (FindProxyForURL('http://' + host + '/', host) !== 'DIRECT') throw Error(host);
        }
        """
        subprocess.run(["node"], input=check, text=True, check=True)

    def test_pac_and_tls_agree(self):
        pattern = routing.bypass_pattern(["bank.example"])
        ignore = routing.ignore_hosts(pattern)[0]
        hosts = {
            "localhost": True, "127.0.0.1": True, "::1": True, "[::1]": True,
            "test.local": True, "private": True, "api.anthropic.com": True,
            "claude.ai": True, "app.claude.ai.": True, "auth.bank.example": True,
            "www.youtube.com": False, "example.org": False, "notclaude.ai": False,
            "claude.ai.bad.test": False, "www.bank.example.evil": False,
        }
        check = routing.pac(12345, pattern) + """
        for (const [host, direct] of Object.entries(%s)) {
            const route = FindProxyForURL("https://" + host + "/", host);
            if ((route === "DIRECT") !== direct) throw Error(host);
        }
        """ % json.dumps(hosts)
        subprocess.run(["node"], input=check, text=True, check=True)
        for host, expected in hosts.items():
            self.assertEqual(bool(re.search(ignore, host + ":443")), expected, host)

    def test_reject_bad_domain(self):
        with self.assertRaises(ValueError):
            routing.bypass_pattern([".*"])


class Filters(unittest.TestCase):
    def setUp(self):
        rules = """||ads.example.test^$script,domain=example.org
@@||ads.example.test/good.js$script
example.org##.banner
##.generic-ad
"""
        self.engine = Blocker([(rules, False)], "[]")
        self.addon = Filter(self.engine, routing.bypass_pattern())

    def test_filter_types_and_exceptions(self):
        for path, dest, blocked in [("bad.js", "script", True), ("good.js", "script", False),
                                    ("bad.js", "image", False)]:
            f = tflow.tflow()
            f.request.url = "https://ads.example.test/" + path
            f.request.headers["sec-fetch-dest"] = dest
            f.request.headers["referer"] = "https://example.org/"
            self.addon.requestheaders(f)
            self.assertEqual(f.response is not None, blocked)

    def test_early_injection_and_compression(self):
        f = tflow.tflow(resp=True)
        f.request.url = "https://example.org/"
        f.response.headers["content-type"] = "text/html"
        f.response.headers["etag"] = "original"
        f.response.headers["content-security-policy"] = "script-src 'nonce-abc123456'"
        f.response.content = (b'<!doctype html>\n<!-- <head> -->\n<head>\n<script nonce="abc123456"></script>'
                              b'</head><body class="generic-ad">Text</body>')
        f.response.encode("gzip")
        self.addon.responseheaders(f)
        self.addon.response(f)
        self.assertIn(b'<head><style nonce="abc123456">', f.response.content)
        self.assertIn(b'.generic-ad{', f.response.content)
        self.assertIn(b'.banner{', f.response.content)
        self.assertEqual(f.response.headers["content-encoding"], "gzip")
        self.assertIn("content-security-policy", f.response.headers)
        self.assertNotIn("etag", f.response.headers)

    def test_leave_non_html_and_exclusions_alone(self):
        for url, mime in [("https://claude.ai/", "text/html"), ("https://example.org/", "video/mp4")]:
            f = tflow.tflow(resp=True)
            f.request.url = url
            f.response.headers["content-type"] = mime
            self.addon.responseheaders(f)
            self.assertTrue(f.response.stream)
            self.assertNotIn("filter_html", f.metadata)

    def test_document_guards(self):
        for body in ["<div>fragment</div>", "<head><meta http-equiv='Content-Security-Policy'>",
                     "<script>first()</script><head>"]:
            self.assertEqual(inject(body, "https://example.org/", self.engine), body)

    def test_desktop_rules(self):
        text = "!#if !cap_html_filtering\n!#if env_chromium && !env_mobile\nyes\n!#else\nno\n!#endif\n!#endif"
        self.assertEqual(list(lists.active_lines(text)), ["yes"])
        with self.assertRaises(ValueError):
            list(lists.active_lines("!#if env_mobile"))

    def test_broken_update_preserves_cache(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "filters.json"
            path.write_text('{"updated": 0}')
            with patch.object(lists, "fetch", side_effect=OSError("offline")):
                self.assertEqual(refresh(path.parent), {"updated": 0})
                self.assertEqual(path.read_text(), '{"updated": 0}')

    @unittest.skipUnless(Path(".build/filters.json").exists(), "run update --home .build")
    def test_snapshot(self):
        snapshot = json.loads(Path(".build/filters.json").read_bytes())
        engine = lists.compile_snapshot(snapshot)
        self.assertTrue(engine.blocked("https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js",
                                       "https://example.org", "script", "GET"))
        page = inject("<head></head>", "https://www.youtube.com/watch?v=test", engine)
        js = page.partition("<script>")[2].partition("</script>")[0]
        self.assertIn("adPlacements", js)
        subprocess.run(["node", "--check"], input=js, text=True, check=True)
        snapshot["resources"] += " "
        with self.assertRaises(ValueError):
            lists.compile_snapshot(snapshot)
