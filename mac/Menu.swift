import SwiftUI
import ServiceManagement

@main
struct ClADBlock: App {
    @StateObject private var model = Controller()
    let sources = [("ads", "EasyList"), ("privacy", "EasyPrivacy"), ("ublock", "uBlock filters • YouTube"),
                   ("fixes", "Quick fixes"), ("unbreak", "Site compatibility"), ("cookies", "Cookie notices")]
    var body: some Scene {
        MenuBarExtra("ClADBlock", systemImage: model.enabled ? "shield.checkered" : "shield") {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("ClADBlock").font(.headline)
                    Spacer()
                    Text("Claude Desktop").foregroundStyle(.secondary)
                }
                if model.ready {
                    Toggle("Filter ads", isOn: Binding(get: { model.enabled }, set: {
                        model.send($0 ? "resume" : "pause")
                    })).toggleStyle(.switch).disabled(model.working)
                }
                Text(model.message).fixedSize(horizontal: false, vertical: true)
                if !model.warning.isEmpty {
                    Text(model.warning).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
                }
                if model.ready {
                    HStack {
                        ForEach(["requests", "blocked", "modified"], id: \.self) { key in
                            VStack {
                                Text(String(model.counts[key, default: 0])).font(.title3.monospacedDigit())
                                Text(key).font(.caption).foregroundStyle(.secondary)
                            }.frame(maxWidth: .infinity)
                        }
                    }
                }
                Divider()
                Group {
                    Text("Filter lists").font(.headline)
                    ForEach(sources, id: \.0) { item in
                        Toggle(item.1, isOn: Binding(get: { model.settings.lists.contains(item.0) }, set: { on in
                            model.settings.lists.removeAll { $0 == item.0 }
                            if on { model.settings.lists.append(item.0) }
                        }))
                    }
                    TextField("Bypass domains, comma separated", text: $model.exceptions)
                    HStack {
                        if model.ready { Button("Apply") { model.apply() } }
                        Button("Update lists") { model.start("update") }
                        Button("Show certificate") { model.start("certificate") }
                    }.controlSize(.small)
                    Divider()
                    if model.installed {
                        if !model.ready { Button("Retry proxy") { model.start("serve") } }
                        Toggle("Open at login", isOn: Binding(get: { model.login == .enabled }, set: model.setLogin))
                        if model.login == .requiresApproval {
                            Button("Approve in Login Items…") { SMAppService.openSystemSettingsLoginItems() }
                        }
                        Button("Remove from Claude settings…", role: .destructive) { model.confirmRemove = true }
                            .alert("Remove ClADBlock from Claude?", isPresented: $model.confirmRemove) {
                                Button("Remove", role: .destructive) { model.remove() }
                                Button("Cancel", role: .cancel) {}
                            } message: {
                                Text("Stops filtering, removes our proxy setting and turns off Open at login. Restart Claude afterward. Your filter lists and Keychain trust stay in place.")
                            }
                    } else {
                        Text("Trust your local CA before setup. Filtering can include other Claude traffic.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        Button("Enable for Claude…") { model.confirmInstall = true }
                            .buttonStyle(.borderedProminent)
                            .alert("Enable HTTPS filtering?", isPresented: $model.confirmInstall) {
                                Button("Enable") { model.start("install") }
                                Button("Cancel", role: .cancel) {}
                            } message: {
                                Text("This sets a persistent local proxy for Claude Desktop and opens ClADBlock at login. The proxy can read sensitive data on proxied sites. No system proxy or certificate trust changes.")
                            }
                        if model.login == .enabled || model.login == .requiresApproval {
                            Button("Remove login item") { model.setLogin(false) }
                        }
                    }
                }.disabled(model.working)
                Divider()
                Button("Quit ClADBlock") { model.quit() }
            }
            .padding(16).frame(width: 336)
            .onAppear { model.login = SMAppService.mainApp.status }
        }.menuBarExtraStyle(.window)
    }
}
