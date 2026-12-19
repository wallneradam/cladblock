import SwiftUI
import AppKit
import ServiceManagement

struct Settings: Codable {
    var lists = ["ads", "privacy", "ublock", "fixes", "unbreak"]
    var direct: [String] = []
}

@MainActor
final class Controller: ObservableObject {
    let root: URL
    let home: URL
    let loginService: SMAppService?
    var settingsURL: URL { home.appending(path: "settings.json") }
    var hasIntegration: Bool { FileManager.default.fileExists(atPath: home.appending(path: "integration.json").path) }
    @Published var settings = Settings()
    @Published var exceptions = ""
    @Published var message = "Set up filtering once, then open Claude normally."
    @Published var confirmInstall = false
    @Published var confirmRemove = false
    @Published var warning = ""
    @Published var installed = false
    @Published var ready = false
    @Published var enabled = false
    @Published var working = false
    @Published var counts = [String: Int]()
    @Published var login: SMAppService.Status = .notRegistered
    private var worker: Process?
    private var input: Pipe?
    private var removing = false
    private var invalidConfig = false

    init(root: URL = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent(),
         home: URL = URL.applicationSupportDirectory.appending(path: "ClADBlock"),
         loginService: SMAppService? = .mainApp) {
        self.root = root
        self.home = home
        self.loginService = loginService
        login = loginService?.status ?? .notRegistered
        signal(SIGPIPE, SIG_IGN)
        if FileManager.default.fileExists(atPath: settingsURL.path) {
            do {
                settings = try JSONDecoder().decode(Settings.self, from: Data(contentsOf: settingsURL))
                exceptions = settings.direct.joined(separator: ", ")
            } catch {
                invalidConfig = true
                warning = "Check settings.json before starting. The file could not be read."
            }
        }
        installed = hasIntegration
        if installed { start("serve") }
        else if CommandLine.arguments.contains("--enable-for-claude") { start("install") }
    }

    func setLogin(_ on: Bool) {
        guard let service = loginService else { return }
        defer { login = service.status }
        do {
            if on && service.status != .enabled && service.status != .requiresApproval { try service.register() }
            if !on && (service.status == .enabled || service.status == .requiresApproval) {
                try service.unregister()
            }
        } catch { warning = "Login item: " + error.localizedDescription }
    }

    func encodedSettings() throws -> Data {
        settings.direct = exceptions.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
        return try JSONEncoder().encode(settings)
    }

    func send(_ line: String) {
        guard ready, !working, let input else { return }
        do {
            try input.fileHandleForWriting.write(contentsOf: Data((line + "\n").utf8))
            working = true
        } catch { warning = "Lost contact with the proxy." }
    }

    func apply() {
        warning = ""
        do { send(String(decoding: try encodedSettings(), as: UTF8.self)) }
        catch { warning = error.localizedDescription }
    }

    func remove() {
        guard !working else { return }
        if worker != nil {
            removing = true
            working = true
            try? input?.fileHandleForWriting.close()
        } else {
            start("remove")
        }
    }

    func start(_ mode: String) {
        guard !working else { return }
        let serving = mode == "install" || mode == "serve"
        if serving && worker != nil { return }
        if serving && invalidConfig {
            warning = "Check settings.json before starting. The file could not be read."
            return
        }
        if mode == "install" && loginService != nil && !NSRunningApplication.runningApplications(withBundleIdentifier: "com.anthropic.claudefordesktop").isEmpty {
            message = "Quit Claude with ⌘Q before setup. Your work is still open."
            return
        }
        warning = ""
        do {
            if mode == "install" {
                try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
                try encodedSettings().write(to: settingsURL, options: .atomic)
            }
            let process = Process()
            process.currentDirectoryURL = root
            process.executableURL = root.appending(path: ".venv/bin/python")
            process.arguments = ["-m", "cladblock", mode, "--home", home.path]
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            process.environment = env
            let output = Pipe()
            let commands = Pipe()
            process.standardOutput = output
            if serving { process.standardInput = commands }
            else { process.standardInput = FileHandle.nullDevice }
            try process.run()
            if serving {
                worker = process
                input = commands
                counts = [:]
            }
            working = true
            message = mode == "update" ? "Updating lists…" : "Working…"
            Task {
                do {
                    for try await line in output.fileHandleForReading.bytes.lines {
                        consume(line, mode: mode)
                    }
                } catch {
                    if process.isRunning { process.terminate() }
                    warning = "Lost contact with the local process."
                }
                process.waitUntilExit()
                working = false
                installed = hasIntegration
                if serving {
                    worker = nil
                    input = nil
                    ready = false
                    enabled = false
                    counts = [:]
                    if removing {
                        removing = false
                        start("remove")
                        return
                    }
                    message = "Proxy stopped."
                }
                if process.terminationStatus != 0 {
                    message = "Could not finish " + mode + "."
                    if warning.isEmpty { warning = "Check the build, ports, settings and gh login." }
                } else if mode == "update" && ready {
                    send("reload")
                }
            }
        } catch { warning = error.localizedDescription }
    }

    func consume(_ line: String, mode: String) {
        guard let event = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else { return }
        if let text = event["warning"] as? String { warning = text }
        if let text = event["error"] as? String {
            warning = text
            working = false
        }
        if let values = event["counts"] as? [String: Int] { counts = values }
        if event["updated"] != nil { message = "Lists updated." }
        if let on = event["enabled"] as? Bool {
            let first = !ready
            installed = hasIntegration
            ready = true
            enabled = on
            working = false
            message = on ? (first ? "Proxy ready. Open Claude normally." : "Filtering resumed. Reload the page.")
                         : "Paused. HTTPS passes through unchanged."
            if first && (mode == "install" || CommandLine.arguments.contains("--enable-for-claude")) {
                setLogin(true)
            }
            if event["stale"] as? Bool == true { start("update") }
        }
        if event["saved"] != nil {
            working = false
            message = event["bypass_changed"] as? Bool == true
                ? "Saved. Restart Claude to refresh its bypass rules." : "Filters applied. Reload the page."
        }
        if event["pac_loaded"] != nil && enabled { message = "Claude proxy rules loaded." }
        if event["removed"] != nil {
            installed = false
            setLogin(false)
            message = "Integration removed. Restart Claude if it is open."
        }
        if mode == "certificate", let file = event["certificate"] as? String {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)])
            message = "Public certificate shown in Finder. Manage trust in Keychain Access."
        }
    }

    func quit() {
        try? input?.fileHandleForWriting.close()
        NSApplication.shared.terminate(nil)
    }
}
