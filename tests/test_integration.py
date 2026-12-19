from contextlib import contextmanager
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from uuid import uuid4

from cladblock.integration import Integration, KEY, read, write
from cladblock.server import init_ca

URL = "http://127.0.0.1:56000/test.pac"


class Profile(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Integration(Path(temp.name))
        self.name = str(uuid4())
        self.profile = self.app.profile(self.name)

    def test_round_trip(self):
        app = self.app
        app.install(URL, 56001)
        self.assertEqual(app.load(), (56001, 56000, "/test.pac"))
        self.assertEqual(app.state.stat().st_mode & 0o077, 0)
        app.remove()
        app.remove()
        self.assertFalse(app.state.exists())
        self.assertEqual(list(app.library.iterdir()), [])

    def test_existing_profile_and_later_edits_survive(self):
        app = self.app
        meta = {"appliedId": self.name, "version": 5}
        write(app.meta, meta)
        write(self.profile, {"language": "hu"})
        app.install(URL, 56001)
        self.assertEqual(read(self.profile), {"language": "hu", KEY: URL})
        write(self.profile, {**read(self.profile), "other": 1})
        app.remove()
        self.assertEqual(read(self.profile), {"language": "hu", "other": 1})
        self.assertEqual(read(app.meta), meta)

    def test_replaced_proxy_survives(self):
        app = self.app
        app.install(URL, 56001)
        profile = app.profile(read(app.meta)["appliedId"])
        write(profile, {KEY: "https://other.invalid/new.pac"})
        with self.assertRaises(ValueError):
            app.load()
        app.remove()
        self.assertEqual(read(profile), {KEY: "https://other.invalid/new.pac"})
        self.assertTrue(app.meta.exists())

    def test_foreign_proxy_and_invalid_metadata(self):
        app = self.app
        write(app.meta, {"appliedId": self.name})
        for key in (KEY, "egressProxyUrl"):
            write(self.profile, {key: "existing"})
            with self.assertRaises(ValueError):
                app.install(URL, 56001)
            self.assertEqual(read(self.profile), {key: "existing"})
            self.assertFalse(app.state.exists())
        write(app.meta, {"appliedId": "../../escape"})
        with self.assertRaises(ValueError):
            app.install(URL, 56001)

    def test_created_profile_gained_settings(self):
        app = self.app
        app.install(URL, 56001)
        profile = app.profile(read(app.meta)["appliedId"])
        write(profile, {KEY: URL, "other": 42})
        app.remove()
        self.assertEqual(read(profile), {"other": 42})
        self.assertTrue(app.meta.exists())

    def test_null_selection_and_changed_selection(self):
        app = self.app
        meta = {"appliedId": None, "saved": [self.name]}
        write(app.meta, meta)
        app.install(URL, 56001)
        app.remove()
        self.assertEqual(read(app.meta), meta)
        app.install(URL, 56001)
        write(app.meta, {"appliedId": self.name})
        app.remove()
        self.assertEqual(read(app.meta), {"appliedId": self.name})
        self.assertEqual(list(app.library.iterdir()), [app.meta])

    def test_partial_install_rollback(self):
        app = self.app
        def fail_meta(path, data):
            if path == app.meta:
                raise OSError("no space")
            write(path, data)
        with patch("cladblock.integration.write", side_effect=fail_meta):
            with self.assertRaises(OSError):
                app.install(URL, 56001)
        self.assertFalse(app.state.exists())
        self.assertEqual(list(app.library.iterdir()), [])


def receive(proc, key):
    events = {}
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while key not in events:
            if not selector.select(15):
                raise TimeoutError(key)
            line = proc.stdout.readline()
            if not line:
                raise AssertionError(f"Unexpected exit before {key}: {events}")
            events.update(json.loads(line))
            if key != "error" and "error" in events:
                raise AssertionError(events["error"])
    return events


@contextmanager
def worker(home, mode):
    with subprocess.Popen([sys.executable, "-m", "cladblock", mode, "--home", str(home)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            yield proc, receive(proc, "enabled")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            if proc.returncode:
                raise AssertionError(proc.returncode)


class PersistentProxy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        shutil.copy(".build/filters.json", self.home)
        init_ca(self.home)

    def test_pause_resume_relaunch_and_remove(self):
        app = Integration(self.home)
        with worker(self.home, "install") as (proc, first):
            self.assertTrue(first["enabled"])
            self.assertEqual(read(app.profile(read(app.meta)["appliedId"]))[KEY], first["pac"])
            with urlopen(first["pac"], timeout=4) as res:
                self.assertIn(f'PROXY 127.0.0.1:{first["port"]}; DIRECT'.encode(), res.read())
            proc.stdin.write(b'{"lists":["ads"],"direct":[".*"]}\n')
            self.assertIn("domain", receive(proc, "error")["error"])
            self.assertFalse((self.home / "settings.json").exists())
            proc.stdin.write(b'{"lists":["ads"],"direct":["bank.example"]}\n')
            self.assertTrue(receive(proc, "saved")["bypass_changed"])
            with urlopen(first["pac"], timeout=4) as res:
                self.assertIn(b"bank", res.read())
            proc.stdin.write(b"pause\n")
            self.assertFalse(receive(proc, "enabled")["enabled"])
        with worker(self.home, "serve") as (proc, second):
            self.assertEqual(first["pac"], second["pac"])
            self.assertEqual(first["port"], second["port"])
            self.assertFalse(second["enabled"])
            proc.stdin.write(b"resume\n")
            self.assertTrue(receive(proc, "enabled")["enabled"])
        subprocess.run([sys.executable, "-m", "cladblock", "remove", "--home", str(self.home)],
                       stdout=subprocess.PIPE, check=True)
        self.assertFalse(app.state.exists())
        self.assertFalse(app.meta.exists())
        self.assertTrue((self.home / "settings.json").exists())
        self.assertTrue((self.home / "ca/mitmproxy-ca.pem").exists())

    @unittest.skipUnless(os.getenv("LIVE") == "1", "opt-in HTTPS integration")
    def test_live_pause(self):
        from test_live import get
        import ssl
        import http.client
        from contextlib import closing
        (self.home / "custom.txt").write_text("example.org##h1\n")
        with worker(self.home, "install") as (proc, status):
            self.assertIn(b"h1{display:none!important}", get(status, "example.org")[1])
            ctx = ssl.create_default_context(cafile=status["certificate"])
            with closing(http.client.HTTPSConnection("127.0.0.1", status["port"], timeout=5, context=ctx)) as conn:
                conn.set_tunnel("example.org", 443)
                conn.connect()
                proc.stdin.write(b"pause\n")
                self.assertFalse(receive(proc, "enabled")["enabled"])
                self.assertEqual(conn.sock.recv(1), b"")
            with self.assertRaises(ssl.SSLCertVerificationError):
                get(status, "example.org")
            code, data = get({"port": status["port"]}, "example.org")
            self.assertEqual(code, 200)
            self.assertNotIn(b"h1{display:none!important}", data)
            proc.stdin.write(b"resume\n")
            self.assertTrue(receive(proc, "enabled")["enabled"])
            self.assertIn(b"h1{display:none!important}", get(status, "example.org")[1])
