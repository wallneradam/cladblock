import Foundation

@main
struct ControllerCheck {
    enum Failure: Error { case unexpected(String) }

    @MainActor static func wait(_ model: Controller, _ check: () -> Bool) async throws {
        for _ in 0..<300 {
            if !model.working {
                guard check() else { break }
                return
            }
            try await Task.sleep(for: .milliseconds(50))
        }
        throw Failure.unexpected(model.message + " " + model.warning)
    }

    @MainActor static func main() async throws {
        let fm = FileManager.default
        let root = URL(filePath: fm.currentDirectoryPath)
        let home = fm.temporaryDirectory.appending(path: UUID().uuidString)
        try fm.createDirectory(at: home, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: home) }
        let cache = home.appending(path: "filters.json")
        var data = try JSONSerialization.jsonObject(with: Data(contentsOf: root.appending(path: ".build/filters.json"))) as! [String: Any]
        data["updated"] = Date().timeIntervalSince1970
        try JSONSerialization.data(withJSONObject: data).write(to: cache)
        let ca = Process()
        ca.executableURL = root.appending(path: ".venv/bin/python")
        ca.arguments = ["-m", "cladblock", "certificate", "--home", home.path]
        ca.standardOutput = FileHandle.nullDevice
        try ca.run()
        ca.waitUntilExit()
        let model = Controller(root: root, home: home, loginService: nil)
        model.start("install")
        try await wait(model) { model.ready && model.enabled && model.installed }
        model.send("pause")
        try await wait(model) { model.ready && !model.enabled }
        model.exceptions = "bank.example"
        model.apply()
        try await wait(model) { model.warning.isEmpty && fm.fileExists(atPath: model.settingsURL.path) }
        model.send("resume")
        try await wait(model) { model.enabled }
        model.remove()
        try await wait(model) { !model.installed && !model.hasIntegration && !model.ready }
        guard !fm.fileExists(atPath: home.appending(path: "Claude-3p/configLibrary/_meta.json").path)
        else { throw Failure.unexpected("Profile still active") }
        print("Menu controller passed setup, pause, apply, resume and removal.")
    }
}
