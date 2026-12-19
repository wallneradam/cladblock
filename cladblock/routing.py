"""One destination policy shared by the PAC file and the proxy."""
import json
import re

DIRECT = (
    "localhost", "local", "internal", "home.arpa", "claude.ai", "claude.com",
    "claudeusercontent.com", "anthropic.com", "anthropic.ai", "claudeapps.com",
    "claude.site", "claudeassets.com",
)
PROBE = "example.org"
VERIFY = (PROBE, "www.youtube.com")
LOCAL = r"^(?:[^.:]+|.*:.*:.*|(?:[0-9]+\.){3}[0-9]+)"


def bypass_pattern(exceptions=()):
    domains = [*DIRECT]
    for domain in exceptions:
        domain = domain.strip().lower().rstrip(".")
        if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", domain):
            raise ValueError(f"Expected a domain, got {domain!r}")
        domains.append(domain)
    names = "|".join(re.escape(d) for d in domains)
    return rf"(?:(?:^|\.)(?:{names})|{LOCAL})"


def ignore_hosts(pattern):
    return [pattern + r"\.?:\d+$"]


def pac(port, pattern, probe=False, verify=False):
    sites = (PROBE,) if probe else VERIFY if verify else ()
    limit = ""
    if sites:
        limit = f'if (url.indexOf("https://") !== 0 || {json.dumps(sites)}.indexOf(host) < 0) return "DIRECT";'
    return f"""function FindProxyForURL(url, host) {{
    host = host.toLowerCase().replace(/\\.$/, "");
    var direct = new RegExp({json.dumps(pattern + "$")}, "i");
    if (!/^https?:/.test(url) || direct.test(host)) return "DIRECT";
    {limit}
    return "PROXY 127.0.0.1:{port}; DIRECT";
}}
"""
