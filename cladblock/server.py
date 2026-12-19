import asyncio
from functools import partial
import json
import re
import secrets
import signal
import subprocess
import sys
import time

from . import lists, routing
from .integration import Integration, read, write

HOST = "127.0.0.1"


def report(**info):
    print(json.dumps(info), flush=True)


def listen_port(server):
    return server.sockets[0].getsockname()[1]


async def serve_pac(reader, writer, *, path, content):
    try:
        request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        if request.startswith(f"GET {path} HTTP/1.".encode()):
            content = content()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ns-proxy-autoconfig\r\n"
                         b"Cache-Control: no-store\r\nConnection: close\r\nContent-Length: "
                         + str(len(content)).encode() + b"\r\n\r\n" + content)
            report(pac_loaded=True)
        else:
            writer.write(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
        await writer.drain()
    except (OSError, EOFError, asyncio.LimitOverrunError):
        pass
    finally:
        writer.close()


async def probe_tunnel(reader, writer):
    """Only tunnel the fixed test origin. No TLS termination or CA needed."""
    remote = None

    async def pump(src, dst):
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()

    try:
        request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        if not request.startswith(f"CONNECT {routing.PROBE}:443 HTTP/1.".encode()):
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        report(probe_connect=True)
        upstream, remote = await asyncio.wait_for(asyncio.open_connection(routing.PROBE, 443), 10)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        jobs = [asyncio.create_task(pump(reader, remote)), asyncio.create_task(pump(upstream, writer))]
        try:
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED, timeout=60)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
    except (OSError, EOFError, asyncio.LimitOverrunError):
        pass
    finally:
        writer.close()
        if remote:
            remote.close()


def launch(url):
    if subprocess.run(["/usr/bin/pgrep", "-x", "Claude"], stdout=subprocess.DEVNULL).returncode != 1:
        raise SystemExit("Quit Claude first. Existing sessions will not be closed.")
    subprocess.run(["/usr/bin/open", "-a", "Claude", "--args", "--proxy-pac-url=" + url], check=True)


async def ready(port, pattern, mode, start_claude, *, endpoint=None, install=None):
    pac_port, path = endpoint or (0, "/" + secrets.token_urlsafe(24) + ".pac")

    def content():
        return routing.pac(port, pattern(), probe=mode == "probe", verify=mode == "verify").encode()

    server = await asyncio.start_server(partial(serve_pac, path=path, content=content), HOST, pac_port)
    url = f"http://{HOST}:{listen_port(server)}{path}"
    if install:
        try:
            install(url, port)
        except Exception:
            server.close()
            raise
    report(mode=mode, port=port, pac=url)
    if start_claude:
        try:
            launch(url)
        except (OSError, subprocess.SubprocessError) as error:
            server.close()
            raise SystemExit("Failed to launch Claude") from error
    return server


def init_ca(home):
    from mitmproxy.certs import CertStore
    directory = home / "ca"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError(f"{directory} must be accessible to its owner only")
    if not (directory / "mitmproxy-ca.pem").exists():
        CertStore.create_store(directory, "mitmproxy", 3072, "ClADBlock", "ClADBlock Local CA")
    public = directory / "mitmproxy-ca-cert.pem"
    if not public.is_file():
        raise ValueError("Missing public CA certificate")
    return public


def refresh(home, force=False):
    path = home / "filters.json"
    if force or not path.exists():
        return lists.update(path)
    snapshot = json.loads(path.read_bytes())
    if time.time() - snapshot["updated"] >= 86400:
        try:
            return lists.update(path)
        except (OSError, ValueError, subprocess.SubprocessError):
            report(warning="Filter update failed. Using the last working snapshot.")
    return snapshot


async def run(home, command, start_claude, port=0):
    loop = asyncio.get_running_loop()
    if command == "probe":
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        async with await asyncio.start_server(probe_tunnel, HOST, port) as tunnel:
            async with await ready(listen_port(tunnel), routing.bypass_pattern, "probe", start_claude):
                await stop.wait()
        return

    from mitmproxy.options import Options
    from mitmproxy.tools.dump import DumpMaster
    from .addon import Filter
    persistent = command in ("install", "serve")
    integration = Integration(home) if persistent else None
    endpoint = None
    paused = home / "paused"
    if command == "serve":
        port, pac_port, path = integration.load()
        endpoint = pac_port, path
    if persistent and not (home / "ca/mitmproxy-ca.pem").is_file():
        raise ValueError("Use Show certificate and trust the local CA before enabling filtering.")
    config_path = home / "settings.json"
    settings = read(config_path) if config_path.exists() else {}
    pattern = routing.bypass_pattern(settings.get("direct", []))
    ignored = routing.ignore_hosts(pattern)
    custom = home / "custom.txt"
    rules = custom.read_text() if custom.exists() else ""
    if command == "verify":
        allowed = "|".join(re.escape(host) for host in routing.VERIFY)
        ignored.append(rf"^(?!(?:{allowed}):443$).*")
        rules += "\nexample.org##p + p\n"
    cache = home / "filters.json"
    snapshot = read(cache) if persistent and cache.exists() else refresh(home)
    engine = lists.compile_snapshot(snapshot, settings.get("lists", lists.DEFAULTS), rules)
    addon = Filter(engine, pattern)
    addon.enabled = not (persistent and paused.exists())
    ca = init_ca(home)
    report(certificate=str(ca))
    master = DumpMaster(Options(), with_termlog=False, with_dumper=False)
    master.options.update(
        confdir=str(ca.parent), listen_host=HOST, listen_port=port,
        ignore_hosts=ignored if addon.enabled else [".*"], connection_strategy="lazy",
        stream_large_bodies="4m", onboarding=False, command_history=False,
    )

    proxy = master.addons.get("proxyserver")

    def configure(enabled, new_pattern):
        nonlocal pattern
        changed = pattern != new_pattern or enabled != addon.enabled
        pattern = new_pattern
        master.options.update(ignore_hosts=routing.ignore_hosts(pattern) if enabled else [".*"])
        addon.direct = re.compile(pattern + "$", re.I)
        addon.enabled = enabled
        if changed:
            # Existing TLS sessions retain their old certificate until reconnected.
            for conn in list(proxy.connections.values()):
                transport = conn.transports.get(conn.client)
                if transport and transport.handler:
                    conn.close_connection(conn.client)

    async def control():
        # Only the parent menu can issue commands. Its pipe closes if the app exits.
        reader = asyncio.StreamReader()
        pipe, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
        try:
            while line := await reader.readline():
                try:
                    action = line.strip()
                    if action in (b"pause", b"resume"):
                        enabled = action == b"resume"
                        if enabled:
                            paused.unlink(missing_ok=True)
                        else:
                            paused.touch(mode=0o600)
                        configure(enabled, pattern)
                        report(enabled=enabled)
                    elif action == b"quit":
                        break
                    else:
                        if action == b"reload":
                            new = read(config_path) if config_path.exists() else {}
                        else:
                            new = json.loads(line)
                        if not isinstance(new, dict):
                            raise ValueError("Expected a settings object.")
                        new_pattern = routing.bypass_pattern(new.get("direct", []))
                        engine = lists.compile_snapshot(read(cache), new.get("lists", lists.DEFAULTS),
                                                        custom.read_text() if custom.exists() else "")
                        if action != b"reload":
                            write(config_path, new)
                        bypass_changed = pattern != new_pattern
                        addon.engine = engine
                        configure(addon.enabled, new_pattern)
                        report(saved=True, bypass_changed=bypass_changed)
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    report(error=str(exc))
        finally:
            pipe.close()

    class Status:
        async def running(self):
            addresses = proxy.listen_addrs()
            if not addresses:
                raise SystemExit("Proxy did not bind")
            mode = "verify" if command == "verify" else "filter"
            try:
                self.server = await ready(addresses[0][1], lambda: pattern, mode, start_claude,
                                          endpoint=endpoint,
                                          install=integration.install if command == "install" else None)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                report(error=str(exc))
                raise SystemExit(1) from exc
            self.task = asyncio.create_task(self.stats())
            if persistent:
                report(enabled=addon.enabled, stale=time.time() - snapshot["updated"] >= 86400)
                self.control = asyncio.create_task(control())
                self.control.add_done_callback(lambda task: master.shutdown())

        async def stats(self):
            last = {}
            while True:
                await asyncio.sleep(2)
                if last != addon.counts:
                    last = dict(addon.counts)
                    report(counts=last)

        def done(self):
            if hasattr(self, "server"):
                self.server.close()
                self.task.cancel()
            if hasattr(self, "control"):
                self.control.cancel()

    master.addons.add(addon, Status())
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, master.shutdown)
    await master.run()
