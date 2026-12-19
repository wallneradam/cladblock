"""Opt-in network checks. No system proxy, keychain or Claude changes."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import selectors
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
from urllib.request import urlopen


@contextmanager
def process(mode):
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        if mode != "probe":
            shutil.copy(".build/filters.json", home)
        if mode == "start":
            (home / "custom.txt").write_text("example.org##h1\n||blocked.example.test^\n")
        with subprocess.Popen([sys.executable, "-m", "cladblock", mode, "--home", td],
                              stdout=subprocess.PIPE, bufsize=0) as p:
            try:
                status = {}
                with selectors.DefaultSelector() as selector:
                    selector.register(p.stdout, selectors.EVENT_READ)
                    while "port" not in status:
                        if not selector.select(10):
                            raise TimeoutError("proxy startup")
                        status.update(json.loads(p.stdout.readline()))
                yield home, status
            finally:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def get(status, host):
    ctx = ssl.create_default_context(cafile=status.get("certificate"))
    conn = http.client.HTTPSConnection("127.0.0.1", status["port"], timeout=20, context=ctx)
    conn.set_tunnel(host, 443)
    try:
        conn.request("GET", "/", headers={"Sec-Fetch-Dest": "document", "User-Agent": "Mozilla/5.0"})
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


@unittest.skipUnless(os.getenv("LIVE") == "1", "opt-in HTTPS integration")
class Integration(unittest.TestCase):
    def test_scoped_https(self):
        with process("verify") as (home, status):
            self.assertEqual(status["mode"], "verify")
            code, data = get(status, "example.org")
            self.assertEqual(code, 200)
            self.assertTrue(b"p + p{display:none!important}" in data)
            self.assertFalse((home / "custom.txt").exists())
            with self.assertRaises(ssl.SSLCertVerificationError):
                get(status, "example.com")

    def test_tunnel(self):
        with process("probe") as (home, status):
            with urlopen(status["pac"], timeout=4) as res:
                self.assertIn(b"example.org", res.read())
            self.assertEqual(get(status, "example.org")[0], 200)
            with self.assertRaisesRegex(OSError, "403"):
                get(status, "example.com")
            self.assertFalse((home / "ca").exists())

    def test_filter(self):
        with process("start") as (home, status):
            self.assertEqual((home / "ca/mitmproxy-ca.pem").stat().st_mode & 0o077, 0)
            self.assertEqual(get(status, "blocked.example.test"), (204, b""))
            code, data = get(status, "example.org")
            self.assertEqual(code, 200)
            self.assertTrue(b"h1{display:none!important}" in data, (code, len(data)))
            # The isolated client trusts only our temporary CA. A direct host
            # should present its own certificate and therefore fail validation.
            with self.assertRaises(ssl.SSLCertVerificationError):
                get(status, "claude.ai")

    def test_youtube_html(self):
        with process("start") as (_, status):
            code, data = get(status, "www.youtube.com")
            self.assertEqual(code, 200)
            self.assertTrue(b"const scriptletGlobals" in data, (code, len(data)))
