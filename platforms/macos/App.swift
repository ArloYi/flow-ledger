import AppKit
import WebKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSPopoverDelegate, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    var status: NSStatusItem!
    var window: NSWindow!
    var web: WKWebView!
    let popover = NSPopover()
    var popoverTimer: Timer?
    var outsideSince: Date?
    var openedAt = Date()
    let panel = PanelModel()
    var latest = TrayState()
    var process: Process?
    var timer: Timer?
    var baseURL: URL?
    var polling = false
    var starting = true
    var buffer = ""
    let dataDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/流量手账")

    func applicationDidFinishLaunching(_ notification: Notification) {
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "local.arlo.network-meter")
        if let other = running.first(where: { $0.processIdentifier != ProcessInfo.processInfo.processIdentifier }) {
            if !CommandLine.arguments.contains("--background") { other.activate(options: [.activateAllWindows]) }
            NSApp.terminate(nil)
            return
        }
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        status.button?.title = "⇅ 启动中"
        status.button?.font = .monospacedDigitSystemFont(ofSize: 11, weight: .medium)
        status.button?.target = self
        status.button?.action = #selector(togglePopover)
        launchCollector()
    }

    func buildPopover() {
        let view = MenuPanel(model: panel) { [weak self] action in
            guard let self else { return }
            switch action {
            case .open: self.showWindow()
            case .export: self.exportCSV()
            case .folder: self.openData()
            case .login(let enabled): self.toggleLogin(enabled)
            case .quit: self.quit()
            }
        }
        let controller = NSHostingController(rootView: view)
        controller.sizingOptions = []
        popover.contentViewController = controller
        popover.contentSize = NSSize(width: MenuPanel.width, height: MenuPanel.height)
        popover.appearance = NSAppearance(named: .aqua)
        popover.behavior = .transient
        popover.animates = false
        popover.delegate = self
    }

    func popoverWillClose(_ notification: Notification) {
        popoverTimer?.invalidate()
        popoverTimer = nil
        panel.stop()
    }

    var loginFile: URL { FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents/local.arlo.network-meter.plist") }
    func toggleLogin(_ enabled: Bool) {
        do {
            if enabled {
                let config: [String: Any] = ["Label": "local.arlo.network-meter", "ProgramArguments": [Bundle.main.executableURL!.path, "--background"], "RunAtLoad": true, "LimitLoadToSessionType": "Aqua", "ProcessType": "Interactive"]
                try FileManager.default.createDirectory(at: loginFile.deletingLastPathComponent(), withIntermediateDirectories: true)
                try PropertyListSerialization.data(fromPropertyList: config, format: .xml, options: 0).write(to: loginFile, options: .atomic)
            } else if FileManager.default.fileExists(atPath: loginFile.path) {
                try FileManager.default.removeItem(at: loginFile)
            }
            panel.login = enabled
        } catch {
            popover.close()
            fail("无法修改登录启动：\(error.localizedDescription)")
        }
    }
    func refreshPopover() {
        if popover.isShown { panel.tray = latest }
    }

    @objc func togglePopover() {
        if popover.isShown { popover.close(); return }
        guard let button = status.button else { return }
        if popover.contentViewController == nil { buildPopover() }
        panel.login = FileManager.default.fileExists(atPath: loginFile.path)
        panel.tray = latest
        openedAt = Date()
        outsideSince = nil
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        guard popover.isShown else { return }
        if let baseURL { panel.start(at: baseURL) }
        else if !starting { panel.stop(disconnected: true) }
        popoverTimer?.invalidate()
        popoverTimer = Timer.scheduledTimer(timeInterval: 0.1, target: self,
                                           selector: #selector(checkPointer), userInfo: nil, repeats: true)
    }

    @objc func checkPointer() {
        guard popover.isShown, let button = status.button else { popoverTimer?.invalidate(); return }
        let point = NSEvent.mouseLocation
        let frame = popover.contentViewController?.view.window?.frame ?? .zero
        let buttonRect = button.window?.convertToScreen(button.convert(button.bounds, to: nil)) ?? .zero
        if frame.insetBy(dx: -5, dy: -5).contains(point) || buttonRect.insetBy(dx: -4, dy: -4).contains(point) {
            outsideSince = nil
        } else if Date().timeIntervalSince(openedAt) > 0.4 {
            if let since = outsideSince, Date().timeIntervalSince(since) > 0.2 { popover.close() }
            else if outsideSince == nil { outsideSince = Date() }
        }
    }

    func buildWindow() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: .aqua)
        window.title = "流量手账"
        window.minSize = NSSize(width: 850, height: 620)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.backgroundColor = NSColor(red: 0.96, green: 0.973, blue: 0.997, alpha: 1)
        window.setFrameAutosaveName("NetworkMeterV3")
        window.contentView = web
        window.center()
    }

    func launchCollector() {
        guard let resources = Bundle.main.resourceURL else { return }
        do { try FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true) }
        catch { fail("无法创建数据文件夹：\(error.localizedDescription)"); return }
        let child = Process()
        child.executableURL = resources.appendingPathComponent("runtime/bin/python3")
        child.arguments = ["-B", resources.appendingPathComponent("server.py").path, "--port", "0", "--data-dir", dataDir.path, "--parent-pid", String(ProcessInfo.processInfo.processIdentifier)]
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONHOME"] = resources.appendingPathComponent("runtime").path
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONNOUSERSITE"] = "1"
        child.environment = environment
        let out = Pipe()
        child.standardOutput = out
        let errors = Pipe()
        child.standardError = errors
        errors.fileHandleForReading.readabilityHandler = { handle in
            if handle.availableData.isEmpty { handle.readabilityHandler = nil }
        }
        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            guard let text = String(data: data, encoding: .utf8) else { return }
            DispatchQueue.main.async { self?.receive(text) }
        }
        child.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.timer?.invalidate()
                self.status?.button?.title = "⇅ 已停止"
                self.baseURL = nil
                self.panel.stop(disconnected: true)
                self.latest.disconnect("采集已停止，请退出后重新打开")
                self.refreshPopover()
            }
        }
        process = child
        do { try child.run() }
        catch { fail("无法启动本机采集：\(error.localizedDescription)"); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 12) { [weak self] in
            if self?.starting == true { self?.fail("采集启动超时，请退出工具后重试。请检查应用是否完整。") }
        }
    }

    func receive(_ text: String) {
        buffer += text
        guard starting, let match = buffer.range(of: #"http://127\.0\.0\.1:\d+"#, options: .regularExpression), let url = URL(string: String(buffer[match])) else { return }
        starting = false
        baseURL = url
        if popover.isShown { panel.start(at: url) }
        if window?.isVisible == true || !CommandLine.arguments.contains("--background") { showWindow() }
        poll()
        timer = Timer.scheduledTimer(timeInterval: 2, target: self, selector: #selector(poll), userInfo: nil, repeats: true)
    }

    @objc func poll() {
        guard !polling, let baseURL else { return }
        polling = true
        var request = URLRequest(url: baseURL.appendingPathComponent("api/tray"))
        request.timeoutInterval = 4
        URLSession.shared.dataTask(with: request) { [weak self] data, response, error in
            var result: TraySample?
            if let data, error == nil, (response as? HTTPURLResponse)?.statusCode == 200 {
                result = try? JSONDecoder().decode(TraySample.self, from: data)
            }
            let sample = result
            DispatchQueue.main.async {
                guard let self else { return }
                self.polling = false
                guard self.baseURL == baseURL else { return }
                if let sample {
                    self.latest.receive(sample)
                } else {
                    self.latest.disconnect("无法连接采集程序，正在重试")
                }
                let button = self.status.button
                if let total = self.latest.total {
                    button?.title = String(format: "%.1fG", total / 1_000_000_000)
                    let parts = TrayState.quantity(total)
                    button?.toolTip = "今日上传 + 下载：\(parts.0) \(parts.1)"
                } else {
                    button?.title = self.latest.issue == nil ? "启动中" : "⇅ 异常"
                    button?.toolTip = self.latest.issue
                }
                self.refreshPopover()
            }
        }.resume()
    }

    func tellPage(hidden: Bool) {
        guard web.url != nil else { return }
        web.evaluateJavaScript("window.ledgerWindowHidden = \(hidden); window.dispatchEvent(new Event('ledger-visibility'));", completionHandler: nil)
    }

    func windowWillClose(_ notification: Notification) { tellPage(hidden: true) }
    func windowDidMiniaturize(_ notification: Notification) { tellPage(hidden: true) }
    func windowDidDeminiaturize(_ notification: Notification) { tellPage(hidden: false) }

    @objc func showWindow() {
        popover.close()
        if window == nil { buildWindow() }
        NSApp.activate(ignoringOtherApps: true)
        if web.url == nil, let url = baseURL { web.load(URLRequest(url: url)) }
        window.makeKeyAndOrderFront(nil)
        tellPage(hidden: false)
    }
    @objc func openData() { popover.close(); NSWorkspace.shared.open(dataDir) }
    @objc func quit() { NSApp.terminate(nil) }
    @objc func exportCSV() { saveCSV(path: "export-minutes.csv") }
    func saveCSV(path: String) {
        popover.close()
        guard let base = baseURL, let url = URL(string: path, relativeTo: base)?.absoluteURL, url.host == base.host, url.port == base.port else { return }
        NSApp.activate(ignoringOtherApps: true)
        let panel = NSSavePanel()
        panel.nameFieldStringValue = path == "export-minutes.csv" ? "网络流量分钟记录.csv" : "网络流量每日汇总.csv"
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let destination = panel.url else { return }
        URLSession.shared.downloadTask(with: url) { [weak self] temporary, response, error in
            guard let temporary, error == nil, (response as? HTTPURLResponse)?.statusCode == 200 else {
                DispatchQueue.main.async { self?.fail("导出失败，请确认采集程序仍在运行。") }; return
            }
            do {
                let files = FileManager.default
                let staged = destination.deletingLastPathComponent().appendingPathComponent("." + UUID().uuidString)
                defer { try? files.removeItem(at: staged) }
                try files.copyItem(at: temporary, to: staged)
                if files.fileExists(atPath: destination.path) {
                    _ = try files.replaceItemAt(destination, withItemAt: staged)
                } else {
                    try files.moveItem(at: staged, to: destination)
                }
            }
            catch { DispatchQueue.main.async { self?.fail("无法保存 CSV：\(error.localizedDescription)") } }
        }.resume()
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let base = baseURL, url.scheme == "http", url.host == "127.0.0.1", url.port == base.port else { decisionHandler(.cancel); return }
        if ["/export.csv", "/export-minutes.csv", "/export-ledger.csv"].contains(url.path) {
            decisionHandler(.cancel)
            saveCSV(path: url.path + (url.query.map { "?" + $0 } ?? ""))
            return
        }
        decisionHandler(.allow)
    }
    func fail(_ message: String) {
        starting = false
        let alert = NSAlert()
        alert.messageText = "流量手账"
        alert.informativeText = message
        alert.runModal()
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { showWindow(); return true }
    func applicationWillTerminate(_ notification: Notification) {
        timer?.invalidate()
        popoverTimer?.invalidate()
        panel.stop()
        if process?.isRunning == true { process?.terminate(); process?.waitUntilExit() }
    }
}
