# ClADBlock technical notes

[Back to setup](../README.md) · [Troubleshooting](#troubleshooting) · [Manual removal](#manual-removal) · [Tests](#tests)

## What changes on your Mac

The menu app starts a proxy and a small web server on two ports bound to `127.0.0.1`. The web server supplies a proxy auto-configuration (PAC) file, a set of rules that tells Claude Desktop which destinations to send through the proxy. The system proxy stays unchanged. Other local clients could explicitly connect to the proxy port.

During setup, [integration.py](../cladblock/integration.py) adds `egressProxyPacUrl` to the active profile in the [local configuration library](https://claude.com/docs/third-party/claude-desktop/configuration-format) at `~/Library/Application Support/Claude-3p/configLibrary/`. If necessary, it creates a UUID profile and selects it in `_meta.json`. Setup checks SSL trust, refuses to replace an existing proxy in the selected profile, and stops if it finds a managed preferences file. This worked with Claude Desktop 19.39161.4. Updates may change how it reads these settings.

[The routing rules](../cladblock/routing.py) bypass known Claude services, user exceptions, literal IP addresses, single-label names and certain local suffixes. A public-looking hostname that resolves to a private address can still pass through the proxy. The rules see a destination, so they cannot distinguish browser tabs from other parts of the app.

The PAC permits direct connections if the proxy is unavailable. When you pause filtering, the proxy stays up and passes HTTPS through without decrypting it. Switching modes closes existing proxy connections and can interrupt downloads. Reload the page after switching.

## What gets filtered

[mitmproxy](https://mitmproxy.org/) handles HTTP and HTTPS. [Brave’s adblock-rust](https://docs.rs/adblock/) matches requests and selects page rules through a [small Rust extension](../native/src/lib.rs). Blocked requests receive an empty HTTP 204 response.

[The page filter](../cladblock/addon.py) inserts CSS and small scripts into eligible UTF-8 HTML pages with an explicit head. It reuses an existing script nonce where available, preserves Content Security Policy headers and skips pages with a CSP meta tag. A site's policy can still prevent scripts from running. Generic selectors use the initial markup. Procedural filters, resource substitution and dynamic generic matching are unsupported.

The **requests** counter covers requests examined by the filter. **Blocked** counts rejected requests. **Modified** counts rewritten HTML responses. None of these counters can tell you whether a video ad would have played.

## Filter sources and local data

- [EasyList and EasyPrivacy](https://easylist.to/) and [uBlock Origin filters](https://github.com/uBlockOrigin/uAssets) come from uAssets. Cookie notice rules are optional.
- [The scriptlet pack](https://github.com/wallneradam/anypwa-filters) is pinned to a specific revision and checked against a SHA-256 digest. Updating lists keeps that revision. See [lists.py](../cladblock/lists.py) for the exact sources. Upstream licenses apply.

The app keeps its data under `~/Library/Application Support/ClADBlock/`. Keep this directory private. ClADBlock does not save a browsing history or traffic dumps.

| File               | Purpose                                                                                                                             |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------- |
| `ca/`              | Contains the private CA key and public certificate. Never upload this folder.                                                       |
| `integration.json` | Records the profile ID and local addresses. Keep it until removal.                                                                  |
| `settings.json`    | Stores the selected lists and bypass domains.                                                                                       |
| `paused`           | Remembers that filtering is off across restarts.                                                                                    |
| `filters.json`     | Caches the last validated download. On startup the app refreshes snapshots older than a day. Failed updates keep the previous copy. |
| `custom.txt`       | Optional local rules, one per line. Click **Apply** after editing. Local rules cannot invoke privileged scriptlets.                 |

## Troubleshooting

**The shield is missing.** From the project folder run `open .build/ClADBlock.app`. If you moved the app out of that folder, put it back or rebuild it with `./scripts/build`.

**List updates fail.** Check `gh auth status` in Terminal. If necessary, run `gh auth login`, then click **Update lists**. To refresh manually, run `.venv/bin/python -m cladblock update` from the project folder, then click **Apply**.

**Websites show certificate errors.** Pause filtering. Check the exact certificate revealed by **Show certificate** against the one you trusted in the login keychain. Leave browser certificate verification enabled.

**The request counter stays at zero.** A PAC download only proves the app fetched the rules. Check that **Filter ads** is on and try a fresh page outside the bypass list. Fully quit and reopen Claude after changing bypass domains or restarting ClADBlock.

**A site breaks.** Pause filtering and reload. If that fixes it, add the hostname to the bypass field, click **Apply**, and restart Claude. Use comma-separated domains without schemes or paths.

## Manual removal

If the menu still works, use [Remove ClADBlock](../README.md#remove-cladblock). If it won’t open, quit both apps and run the following from the project folder before deleting any local data.

```sh
.venv/bin/python -m cladblock remove
```

This removes the matching proxy entry. An existing replacement proxy and unrelated profile settings are preserved. Disable any remaining login item in System Settings and remove the matching local certificate in Keychain Access. The command leaves those two steps to you.

## Terminal diagnostics

Run these temporary modes one at a time **before** persistent setup. Quit Claude with ⌘Q before each launch. Quit it again before stopping the proxy with Ctrl-C. Omitting `--launch` starts the proxy alone. The terminal prints JSON status events. Keep local addresses and file paths private when sharing diagnostics.

```sh
.venv/bin/python -m cladblock probe --launch
```

This tunnels HTTPS to `example.org` unchanged without creating a CA. Open [example.org](https://example.org/) in the built-in browser and look for `probe_connect`.

```sh
.venv/bin/python -m cladblock verify --launch
```

After trusting the local certificate, this limits HTTPS filtering to `example.org` and `www.youtube.com`. It adds an in-memory rule to hide consecutive paragraphs on the example page. For a temporary session with all eligible sites, use `.venv/bin/python -m cladblock start --launch`.

To perform persistent setup from Terminal, quit both apps first and trust your own certificate. Running `open .build/ClADBlock.app --args --enable-for-claude` enables HTTPS inspection using saved or default filters and requests automatic startup at login.

## Tests

Build first and make sure Node.js is installed. The first run downloads public lists to `.build/` if needed.

```sh
./scripts/test
LIVE=1 ./scripts/test
```

The controller check uses a temporary configuration with login registration disabled. A disposable WebKit page runs the generated scripts against synthetic player data. The optional live tests use isolated clients and temporary certificates to check routing, HTTPS passthrough, blocking and HTML rewriting. They leave Keychain and your Claude profile alone. The YouTube test checks page content and does not play a video.

## Upgrading from mitmblock

Quit Claude, turn off **Open at login** in the old menu and quit the old app. Before starting ClADBlock, move the entire existing `~/Library/Application Support/mitmblock` directory to `~/Library/Application Support/ClADBlock` if the destination does not exist. Keep the directory private. This preserves the local key, filter settings and the PAC address. Do not merge two installations. Start ClADBlock and turn **Open at login** back on if desired.

The original certificate retains the name **mitmblock Local CA**. You can continue using it without changing Keychain trust. New installations create **ClADBlock Local CA**.
