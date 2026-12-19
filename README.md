# ClADBlock

**Block ads in Claude Desktop’s built-in browser on macOS.**

I built ClADBlock because I kept seeing ads while Claude was looking things up. My usual ad blocker worked fine in my browser, but it couldn’t help with pages that opened inside Claude.

ClADBlock lives in the Mac menu bar. Once you set it up, open Claude from the Dock as usual. Click the shield to pause filtering, change lists, or let a site through. Your other browsers keep their own settings.

**Status** · Experimental · Apple Silicon · Build from source

[Install](#install) · [Everyday use](#everyday-use) · [Remove](#remove-cladblock) · [How it works](docs/technical-notes.md)

## Before you install

ClADBlock runs a local proxy on your Mac. To block requests and hide ads on HTTPS pages, it needs to decrypt traffic and modify some pages. That requires trusting a certificate generated on your Mac.

> [!IMPORTANT]
> The proxy setting applies to **Claude Desktop as a whole**. Other requests from the app can pass through the proxy, including sensitive data. Certificate trust can also extend beyond Claude. Keep the private key on your Mac. Skip this setup if you need browser-only isolation or rely on a managed proxy.

**What about YouTube?** ClADBlock includes rules for the YouTube player. Some ads can still get through, especially after player updates. If playback breaks, pause filtering and reload the page.

## Install

### 1. Build the menu bar app

You’ll need Xcode Command Line Tools, Rust, [uv](https://docs.astral.sh/uv/) and [GitHub CLI](https://cli.github.com/). ClADBlock uses GitHub CLI to download public filter lists. If you haven’t signed in yet, run `gh auth login`. The build uses Python 3.13 in a local environment managed by uv.

```sh
gh repo clone wallneradam/cladblock
cd cladblock
./scripts/build
open .build/ClADBlock.app
```

Look for the shield in the menu bar. Keep the project folder where it is. The app uses the Python environment and Rust library inside it.

### 2. Trust your own certificate

1. Click the shield and choose **Show certificate**. Finder selects `mitmproxy-ca-cert.pem`.
2. Import **only that file** into your **login** keychain in Keychain Access. The similarly named [`mitmproxy-ca.pem`](https://docs.mitmproxy.org/stable/concepts/certificates/) contains the private key. Never import or share it.
3. Double-click **ClADBlock Local CA**, expand **Trust**, and set **Secure Sockets Layer (SSL)** to **Always Trust**. Leave the other policies alone. Close the window and confirm the change. [Apple’s Keychain Access guide](https://support.apple.com/guide/keychain-access/kyca11871/mac) shows where to find these settings.

### 3. Connect Claude

1. Click **Update lists**. The defaults are a good starting point.
2. Quit Claude with **⌘Q**, then choose **Enable for Claude…** in the shield menu.
3. When the proxy is ready, reopen Claude. Open a web page in its built-in browser and check that the **requests** counter goes up.

## Everyday use

| I want to…               | In the shield menu                                                                                   |
| ------------------------ | ---------------------------------------------------------------------------------------------------- |
| Fix a broken page        | Turn off **Filter ads** and reload. Turn it back on when done.                                       |
| Always skip a site       | Enter a domain such as `example.com`, click **Apply**, then restart Claude. Subdomains are included. |
| Change what gets blocked | Select lists, click **Apply**, and reload the page.                                                  |
| Start automatically      | Leave **Open at login** on. Approve it in System Settings if asked.                                  |

If the counter stays at zero, make sure ClADBlock is running, quit Claude completely, and reopen it. [Troubleshooting and tests](docs/technical-notes.md#troubleshooting) cover the next steps.

## Remove ClADBlock

1. Quit Claude. In the shield menu, choose **Remove from Claude settings…** and confirm. This removes ClADBlock’s proxy entry and turns off automatic startup.
2. Quit ClADBlock. In Keychain Access, remove the matching **ClADBlock Local CA** from your login keychain to revoke trust.
3. If you’re done with ClADBlock, delete `~/Library/Application Support/ClADBlock/` and the project folder. Reopen Claude normally.

Quitting the app alone leaves the proxy setting and certificate trust in place. If the menu won’t open, follow the [manual removal instructions](docs/technical-notes.md#manual-removal).
