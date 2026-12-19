"""Own only our PAC entry in the local Claude Desktop configuration library."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import UUID, uuid4

KEY = "egressProxyPacUrl"
HOME = Path.home() / "Library/Application Support/ClADBlock"


def read(path):
    if path.is_symlink():
        raise ValueError(f"Refusing a symbolic link at {path.name}.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path.name}.")
    return data


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


class Integration:
    def __init__(self, home):
        # A custom --home must never touch a real Claude profile.
        support = home.parent if home == HOME else home
        self.library = support / "Claude-3p/configLibrary"
        self.meta = self.library / "_meta.json"
        self.state = home / "integration.json"
        if self.library.is_symlink() or self.library.parent.is_symlink():
            raise ValueError("Refusing a linked Claude configuration directory.")

    def profile(self, name):
        if not isinstance(name, str) or str(UUID(name)) != name.lower():
            raise ValueError("Invalid Claude profile ID.")
        return self.library / (name + ".json")

    def check_policy(self):
        if self.state.parent == HOME:
            cert = HOME / "ca/mitmproxy-ca-cert.pem"
            if subprocess.run(["/usr/bin/security", "verify-cert", "-c", str(cert), "-p", "ssl", "-L"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                raise ValueError("Check SSL trust for this ClADBlock certificate in Keychain Access.")
            managed = Path("/Library/Managed Preferences")
            for folder in (managed, managed / Path.home().name):
                if (folder / "com.anthropic.claudefordesktop.plist").exists():
                    raise ValueError("Claude is managed. Check your proxy policy before integrating.")

    def install(self, url, port):
        self.check_policy()
        if self.state.exists():
            raise ValueError("Already configured. Remove the existing integration first.")
        meta = read(self.meta) if self.meta.exists() else {}
        new = meta.get("appliedId") is None
        name = str(uuid4()) if new else meta["appliedId"]
        profile = self.profile(name)
        config = {} if new else read(profile)
        if any(key.startswith("egressProxy") for key in config):
            raise ValueError("Claude already has proxy settings. They were left unchanged.")
        # Journal first so a partial installation can also be removed.
        write(self.state, dict(id=name, url=url, port=port, created=new,
                               hadMeta=self.meta.exists(), hadId="appliedId" in meta))
        try:
            write(profile, {**config, KEY: url})
            if new:
                write(self.meta, {**meta, "appliedId": name})
        except Exception:
            self.remove()
            raise

    def load(self):
        self.check_policy()
        state = read(self.state)
        profile = self.profile(state["id"])
        match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})(/[A-Za-z0-9_-]+\.pac)", state["url"])
        if not match or not 1024 <= int(match[1]) <= 65535 or not 1024 <= state["port"] <= 65535:
            raise ValueError("Invalid saved proxy address.")
        if (read(self.meta).get("appliedId") != state["id"]
                or read(profile).get(KEY) != state["url"]):
            raise ValueError("Claude settings changed. Remove the integration before reconnecting.")
        return state["port"], int(match[1]), match[2]

    def remove(self):
        if not self.state.exists():
            return
        state = read(self.state)
        profile = self.profile(state["id"])
        config = read(profile) if profile.exists() else {}
        if config.get(KEY) == state["url"]:
            del config[KEY]
            if config or not state["created"]:
                write(profile, config)
        # Re-read current files instead of restoring a stale copy over later changes.
        if state["created"] and not config:
            meta = read(self.meta) if self.meta.exists() else {}
            if meta.get("appliedId") == state["id"]:
                if state["hadId"]:
                    meta["appliedId"] = None
                else:
                    del meta["appliedId"]
                if meta or state["hadMeta"]:
                    write(self.meta, meta)
                else:
                    self.meta.unlink()
            profile.unlink(missing_ok=True)
        (self.state.parent / "paused").unlink(missing_ok=True)
        self.state.unlink()
