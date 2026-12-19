// Exercise the generated scriptlets in a disposable, offline page.
import AppKit
import WebKit

@MainActor
final class Check: NSObject, WKNavigationDelegate {
    let web: WKWebView
    override init() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: config)
        super.init()
        web.navigationDelegate = self
    }

    func run() {
        let html = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
        web.loadHTMLString(html, baseURL: URL(string: "https://www.youtube.com/watch?v=fixture"))
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { exit(2) }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript("""
        JSON.stringify([window.fixtureResult, getComputedStyle(document.getElementById('sample')).display])
        """) { result, error in
            print(result ?? "no result", error?.localizedDescription ?? "")
            exit(result as? String == #"[[true,true,true,"original"],"none"]"# ? 0 : 1)
        }
    }
}

_ = NSApplication.shared
let check = Check()
check.run()
RunLoop.main.run()
