"""Install an atomic, validated snapshot. Only the pinned resource pack contains JS."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from ._filter import Blocker

PACK = "wallneradam/anypwa-filters/contents/dist/scriptlets.json?ref=99903a292cff9d8ba03dd52dc81b9cb5e25fcfc9"
DIGEST = "dbef3bcdd2b4e4fe1a3b24567e4e01c1f7d5c1b16197576f1f2bdbefc937b89a"
ROOTS = {
    "ads": "thirdparties/easylist/easylist.txt",
    "privacy": "thirdparties/easylist/easyprivacy.txt",
    "ublock": "filters/filters.txt",
    "fixes": "filters/quick-fixes.txt",
    "unbreak": "filters/unbreak.txt",
    "cookies": "filters/annoyances-cookies.txt",
}
DEFAULTS = tuple(k for k in ROOTS if k != "cookies")


def fetch(resource):
    data = subprocess.run(
        ["gh", "api", "-H", "Accept: application/vnd.github.raw+json", "repos/" + resource],
        stdout=subprocess.PIPE, timeout=60, check=True,
    ).stdout
    if not 100 < len(data) < 12_000_000:
        raise ValueError(f"Unexpected size for {resource}")
    return data


def condition(expr):
    tokens = expr.strip().removeprefix("(").removesuffix(")").split()
    if not tokens or len(tokens) % 2 != 1:
        raise ValueError(f"Invalid condition: {expr}")
    result = False
    for i in range(0, len(tokens), 2):
        token = tokens[i]
        value = token.lstrip("!") in {"ext_ublock", "env_chromium"}
        if token.startswith("!"):
            value = not value
        if not i or tokens[i - 1] == "||":
            result = result or value
        elif tokens[i - 1] == "&&":
            result = result and value
        else:
            raise ValueError(f"Unsupported condition: {expr}")
    return result


def active_lines(text):
    active = [True]
    for line in text.splitlines():
        if line.startswith("!#if "):
            active.append(condition(line[5:]))
        elif line.startswith("!#else") and len(active) > 1:
            active[-1] = not active[-1]
        elif line.startswith("!#endif") and len(active) > 1:
            active.pop()
        elif all(active):
            yield line
    if len(active) != 1:
        raise ValueError("Unclosed list conditional")


def download(path, depth=0):
    data = fetch("uBlockOrigin/uAssets/contents/" + path).decode("utf-8-sig")
    if not data.lstrip().startswith(("!", "[Adblock")):
        raise ValueError(f"Invalid list: {path}")
    out = []
    for line in active_lines(data):
        if line.startswith("!#include "):
            name = line[10:].strip()
            if depth or not re.fullmatch(r"[a-z0-9_-]+\.txt", name):
                raise ValueError(f"Unsupported include: {name}")
            out.append(download(str(Path(path).with_name(name)), depth + 1))
        elif line and not line.startswith(("!", "[Adblock")):
            out.append(line)
    return "\n".join(out)


def compile_snapshot(snapshot, enabled=DEFAULTS, custom=""):
    resources = snapshot["resources"]
    if hashlib.sha256(resources.encode()).hexdigest() != DIGEST:
        raise ValueError("Scriptlet integrity check failed")
    rules = [(snapshot["lists"][k], ROOTS[k].startswith("filters/")) for k in enabled]
    return Blocker([*rules, (custom, False)], resources)


def update(path):
    with ThreadPoolExecutor(max_workers=4) as pool:
        pack = pool.submit(fetch, PACK)
        lists = dict(zip(ROOTS, pool.map(download, ROOTS.values())))
    if any(len(s) < 200 for s in lists.values()):
        raise ValueError("Incomplete lists")
    snapshot = dict(lists=lists, resources=pack.result().decode(), updated=time.time())
    engine = compile_snapshot(snapshot)
    if "adPlacements" not in engine.page("https://www.youtube.com/", [], [])[1]:
        raise ValueError("YouTube scriptlets missing")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(json.dumps(snapshot, ensure_ascii=False).encode())
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return snapshot
