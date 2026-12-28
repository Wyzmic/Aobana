import AppKit
import Darwin

let info = Bundle.main.infoDictionary ?? [:]
// The app holds the program and its Python; Info.plist can name another folder, with a .venv
let ownTree = info["AobanaTree"] as? String
let tree = ownTree ?? (Bundle.main.resourcePath ?? "") + "/app"
let python = ownTree == nil ? "python/bin/python3" : ".venv/bin/python"
let extraEnv = info["AobanaEnv"] as? [String: String] ?? [:]
let appName = info["CFBundleName"] as? String ?? "Aobana"
// Until launcher.py says the address (App.address): the port of a Mac with no other saved
var pageURL = URL(string: "http://127.0.0.1:\(info["AobanaPort"] as? String ?? "5005")/")!
let japanese = (Locale.preferredLanguages.first ?? "").hasPrefix("ja")
func tr(_ en: String, _ ja: String) -> String { japanese ? ja : en }
let font = NSFont.monospacedSystemFont(ofSize: 12, weight: .regular)
let maxLog = 2_000_000

final class LogView: NSTextView {
    var onControlC: () -> Void = {}
    override func keyDown(with event: NSEvent) {
        if event.modifierFlags.contains(.control), event.charactersIgnoringModifiers == "c" { onControlC() } else { super.keyDown(with: event) }
    }
}

final class Screen {
    let view: LogView
    var onMinimize: (Bool) -> Void = { _ in }
    var onAddress: (String) -> Void = { _ in }
    private var bytes: [UInt8] = []
    private var state = 0
    private var code = ""
    private var color: NSColor = .textColor
    private var returned = false
    private let palette: [NSColor] = [.secondaryLabelColor, .systemRed, .systemGreen, .systemOrange, .systemBlue, .systemPurple, .systemTeal, .textColor]

    init(_ view: LogView) { self.view = view }

    var hasText: Bool { (view.textStorage?.length ?? 0) > 0 }

    func feed(_ data: [UInt8]) {
        bytes += data
        // A character cut in two by the read waits for its other half
        var end = bytes.count
        for back in 1...4 where back <= bytes.count {
            let b = bytes[bytes.count - back]
            if b & 0xC0 == 0x80 { continue }
            let need = b >= 0xF0 ? 4 : b >= 0xE0 ? 3 : b >= 0xC0 ? 2 : 1
            if need > back { end = bytes.count - back }
            break
        }
        let text = String(decoding: bytes[..<end], as: UTF8.self)
        bytes.removeFirst(end)
        guard let store = view.textStorage else { return }
        let clip = view.enclosingScrollView?.contentView
        let atEnd = clip.map { $0.bounds.maxY >= view.frame.height - 40 } ?? true
        store.beginEditing()
        var run = ""
        func flush() {
            guard !run.isEmpty else { return }
            store.append(NSAttributedString(string: run, attributes: [.font: font, .foregroundColor: color]))
            run = ""
        }
        for u in text.unicodeScalars {
            switch state {
            case 1:
                state = u == "[" ? 2 : u == "]" ? 3 : 0
                code = ""
            case 2:
                if u.value >= 0x40 && u.value <= 0x7E { flush(); control(u); state = 0 } else { code.unicodeScalars.append(u) }
            case 3:
                if u.value == 7 { told(); state = 0 } else if u.value == 27 { state = 4 } else { code.unicodeScalars.append(u) }
            case 4:
                told()
                state = 0
            default:
                if u.value == 27 { state = 1; continue }
                if u == "\r" { returned = true; continue }
                if returned {
                    returned = false
                    if u != "\n" {
                        flush()
                        let all = store.string as NSString
                        let last = all.range(of: "\n", options: .backwards)
                        let from = last.location == NSNotFound ? 0 : last.location + 1
                        store.deleteCharacters(in: NSRange(location: from, length: all.length - from))
                    }
                }
                if u == "\n" || u == "\t" || u.value >= 32 { run.unicodeScalars.append(u) }
            }
        }
        flush()
        if store.length > maxLog {
            let cut = (store.string as NSString).range(of: "\n", range: NSRange(location: maxLog / 4, length: store.length - maxLog / 4))
            store.deleteCharacters(in: NSRange(location: 0, length: cut.location == NSNotFound ? maxLog / 4 : cut.location + 1))
        }
        store.endEditing()
        if atEnd { view.scrollToEndOfDocument(nil) }
    }

    private func told() {
        if code.hasPrefix("aobana;") { onAddress(String(code.dropFirst(7))) }
    }

    private func control(_ final: Unicode.Scalar) {
        if final == "t" {
            if code == "2" { onMinimize(true) } else if code == "1" { onMinimize(false) }
        } else if final == "m" {
            for part in code.split(separator: ";", omittingEmptySubsequences: false) {
                switch Int(part) ?? 0 {
                case 0, 39: color = .textColor
                case let n where (30...37).contains(n): color = palette[n - 30]
                case let n where (90...97).contains(n): color = palette[n - 90]
                default: break
                }
            }
        }
    }
}

struct Clicks {
    private var until = Date.distantPast
    mutating func take(_ now: Date) -> Bool {
        if now < until { return false }
        until = now + 5
        return true
    }
    mutating func opened(_ now: Date) { until = now + 3 }
    mutating func done() { until = .distantPast }
}

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var window: NSWindow!
    var screen: Screen!
    var child: pid_t = 0
    var master: Int32 = -1
    var reader: DispatchSourceRead?
    var placed = false
    var waits = false
    var quitting = false
    var clicks = Clicks()
    var activity: NSObjectProtocol?

    func applicationDidFinishLaunching(_ note: Notification) {
        // Without it macOS slows a program whose window is minimized, and the server with it
        activity = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "The Aobana server runs")
        allowOwnFiles()
        makeMenu()
        makeWindow()
        start()
    }

    func makeWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 520),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = title()
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("log")
        let scroll = NSScrollView(frame: window.contentView!.bounds)
        scroll.autoresizingMask = [.width, .height]
        scroll.hasVerticalScroller = true
        let view = LogView(frame: scroll.bounds)
        view.autoresizingMask = [.width]
        view.isEditable = false
        view.usesFindBar = true
        view.textContainerInset = NSSize(width: 6, height: 8)
        view.onControlC = { [weak self] in self?.interrupt() }
        scroll.documentView = view
        window.contentView!.addSubview(scroll)
        window.initialFirstResponder = view
        screen = Screen(view)
        screen.onMinimize = { [weak self] minimize in self?.place(minimized: minimize) }
        screen.onAddress = { [weak self] text in self?.address(text) }
    }

    func title() -> String {
        ownTree == nil ? "Aobana" : "\(appName) (\(pageURL.port ?? 0))"
    }

    func address(_ text: String) {
        guard let url = URL(string: text), url.host == "127.0.0.1", url.port != nil else { return }
        pageURL = url
        window.title = title()
    }

    // A downloaded app's files each carry the download's flag, and macOS would ask about Python's libraries one by
    // one though the app itself was allowed. On the disk image, which cannot be written, this does nothing
    func allowOwnFiles() {
        let bundle = Bundle.main.bundlePath
        guard ownTree == nil, getxattr(bundle, "com.apple.quarantine", nil, 0, 0, 0) >= 0 else { return }
        let tool = Process()
        tool.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
        tool.arguments = ["-dr", "com.apple.quarantine", bundle]
        tool.standardError = FileHandle.nullDevice
        do { try tool.run(); tool.waitUntilExit() } catch {}
    }

    func place(minimized: Bool) {
        // Nothing brings the log up while Aobana quits
        if quitting { return }
        placed = true
        // Never opened, it stays closed: to minimize it macOS would draw it first
        if !minimized { showLog(nil) } else if window.isVisible { window.miniaturize(nil) }
    }

    @objc func showLog(_ sender: Any?) {
        placed = true
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func start() {
        var env = ProcessInfo.processInfo.environment
        env["TERM"] = "xterm-256color"
        if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
        // The window is the app's own: Settings can have it start closed (launcher.py app_window)
        env["AOBANA_APP_WINDOW"] = "1"
        // Settings has a button that shows this window (library.py console_log)
        env["AOBANA_LOG_WINDOW"] = "1"
        // An update waits for this program's end too (updater.py), else macOS would only bring it to the front
        env["AOBANA_WINDOW_PID"] = String(getpid())
        env.merge(extraEnv) { $1 }
        // The login shell's PATH, as in a Terminal window: Homebrew's programs are not on the Dock's
        let args = ["/bin/zsh", "-lc", "cd \"$1\" && exec \"$2\" -m aobana", "aobana", tree, tree + "/" + python]
        var argv: [UnsafeMutablePointer<CChar>?] = args.map { strdup($0) } + [nil]
        var envp: [UnsafeMutablePointer<CChar>?] = env.map { strdup("\($0.key)=\($0.value)") } + [nil]
        var size = winsize(ws_row: 40, ws_col: 140, ws_xpixel: 0, ws_ypixel: 0)
        var fd: Int32 = -1
        let pid = forkpty(&fd, nil, nil, &size)
        if pid == 0 {
            execve(argv[0], &argv, &envp)
            _exit(127)
        }
        for p in argv + envp { free(p) }
        guard pid > 0 else { return ended(tr("Aobana could not start: ", "Aobana を起動できませんでした: ") + String(cString: strerror(errno))) }
        child = pid
        master = fd
        _ = fcntl(fd, F_SETFD, FD_CLOEXEC)
        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: .main)
        source.setEventHandler { [weak self] in
            var buffer = [UInt8](repeating: 0, count: 65536)
            let n = read(fd, &buffer, buffer.count)
            guard n > 0 else { return source.cancel() }
            self?.screen.feed(Array(buffer[..<n]))
            // launcher.py says where the window goes at once after the page's address, which is no text: without
            // that word the window is shown a second after the first text, before the page opens
            if let self, !self.placed, !self.waits, self.screen.hasText {
                self.waits = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { if !self.placed { self.place(minimized: false) } }
            }
        }
        source.setCancelHandler { close(fd) }
        source.resume()
        reader = source
        DispatchQueue.global().async {
            var status: Int32 = 0
            while waitpid(pid, &status, 0) < 0 && errno == EINTR {}
            let code = status & 0x7F == 0 ? (status >> 8) & 0xFF : 128 + (status & 0x7F)
            // The last lines are read first
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.finished(code) }
        }
        // A start that says nothing. Python's first start after a restart of the Mac takes several seconds
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { if !self.placed && self.child != 0 { self.place(minimized: false) } }
    }

    func finished(_ code: Int32) {
        child = 0
        master = -1
        reader?.cancel()
        reader = nil
        if quitting { return NSApp.reply(toApplicationShouldTerminate: true) }
        if code == 0 { return NSApp.terminate(nil) }
        ended(tr("Aobana has stopped (exit code \(code)). Click its icon to start it again, or close this window.",
                 "Aobana が停止しました（終了コード \(code)）。アイコンをクリックすると、もう一度起動します。このウィンドウは閉じてかまいません。"))
    }

    func ended(_ message: String) {
        screen.feed(Array("\r\n\u{1b}[31m\(message)\u{1b}[0m\r\n".utf8))
        showLog(nil)
    }

    func interrupt() {
        if master >= 0 { var c: UInt8 = 3; _ = write(master, &c, 1) }
    }

    func works() -> Bool {
        var busy = false
        let done = DispatchSemaphore(value: 0)
        var request = URLRequest(url: pageURL.appendingPathComponent("api/activity"))
        request.timeoutInterval = 1
        URLSession.shared.dataTask(with: request) { data, _, _ in
            if let data, let answer = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                busy = ["index", "check", "match", "moving"].contains { answer[$0] as? Bool ?? false }
            }
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + 1.2)
        return busy
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if child == 0 { return .terminateNow }
        if quitting { return .terminateLater }
        if works() {
            let alert = NSAlert()
            alert.messageText = tr("Aobana is still working", "処理の途中です")
            alert.informativeText = tr("Quitting \(appName) stops it.", "\(appName) を終了すると、処理も中止します。")
            alert.addButton(withTitle: tr("Quit", "終了"))
            alert.addButton(withTitle: tr("Cancel", "キャンセル"))
            NSApp.activate(ignoringOtherApps: true)
            if alert.runModal() != .alertFirstButtonReturn { return .terminateCancel }
            if child == 0 { return .terminateNow }
        }
        quitting = true
        interrupt()
        let pid = child
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { if self.child == pid { killpg(pid, SIGKILL) } }
        return .terminateLater
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    // A click on the app or on its Dock icon while it runs: the Aobana tab, or the page when none is open. A
    // server that does not answer (it still starts, or hangs): the log, which says why
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if child == 0 { start(); return false }
        guard clicks.take(Date()) else { return false }
        askPages { answer in
            guard let answer else { self.clicks.done(); return self.showLog(nil) }
            if answer.open == 0 { self.openPage() } else { self.bringTab(answer.browser) }
        }
        return false
    }

    func openPage() {
        clicks.opened(Date())
        NSWorkspace.shared.open(pageURL)
    }

    func askPages(_ then: @escaping ((open: Int, visible: Bool, browser: String)?) -> Void) {
        var request = URLRequest(url: pageURL.appendingPathComponent("api/alive/pages"))
        request.timeoutInterval = 1
        request.setValue("1", forHTTPHeaderField: "X-Aobana")
        URLSession.shared.dataTask(with: request) { data, _, _ in
            let answer = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let open = answer?["open"] as? Int
            DispatchQueue.main.async {
                then(open.map { ($0, answer?["visible"] as? Bool ?? false, answer?["browser"] as? String ?? "") })
            }
        }.resume()
    }

    // The browser comes to the front, and a tab that shows there says so. macOS lets no program pick a tab without
    // the right to control the whole browser, which it would ask for again after every update: a tab behind others
    // says nothing, and the page opens
    func bringTab(_ name: String) {
        let usual = NSWorkspace.shared.urlForApplication(toOpen: pageURL).flatMap { Bundle(url: $0)?.bundleIdentifier }
        guard let browser = browserToBring(name, usual: usual, running: {
            NSRunningApplication.runningApplications(withBundleIdentifier: $0).first?.bundleURL
        }) else {
            openPage()
            return
        }
        let how = NSWorkspace.OpenConfiguration()
        how.activates = true
        NSWorkspace.shared.openApplication(at: browser, configuration: how) { _, _ in
            DispatchQueue.main.async { self.waitForTab(until: Date() + 1.2) }
        }
    }

    // The browser of the tab last on screen, else the usual one, each only while it runs: a closed one has no tab
    // to show and would start with an empty one
    func browserToBring(_ name: String, usual: String?, running: (String) -> URL?) -> URL? {
        let ids = ["chrome": "com.google.Chrome", "safari": "com.apple.Safari", "edge": "com.microsoft.edgemac", "firefox": "org.mozilla.firefox"]
        return ids[name].flatMap(running) ?? usual.flatMap(running)
    }

    func waitForTab(until end: Date) {
        askPages { answer in
            if answer?.visible == true { return self.clicks.done() }
            if Date() > end { return self.openPage() }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { self.waitForTab(until: end) }
        }
    }

    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        let menu = NSMenu()
        menu.addItem(withTitle: tr("Show Log", "ログを表示"), action: #selector(showLog(_:)), keyEquivalent: "").target = self
        return menu
    }

    func makeMenu() {
        let bar = NSMenu()
        func add(_ title: String, _ items: [(String, Selector, String)]) {
            let menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem()
            item.submenu = menu
            bar.addItem(item)
        }
        add(appName, [(tr("Hide \(appName)", "\(appName) を隠す"), #selector(NSApplication.hide(_:)), "h"), (tr("Quit \(appName)", "\(appName) を終了"), #selector(NSApplication.terminate(_:)), "q")])
        add(tr("Edit", "編集"), [(tr("Copy", "コピー"), #selector(NSText.copy(_:)), "c"), (tr("Select All", "すべてを選択"), #selector(NSText.selectAll(_:)), "a"),
                     (tr("Find…", "検索…"), #selector(NSTextView.performFindPanelAction(_:)), "f")])
        bar.items[1].submenu!.items[2].tag = Int(NSFindPanelAction.showFindPanel.rawValue)
        add(tr("Window", "ウインドウ"), [(tr("Show Log", "ログを表示"), #selector(showLog(_:)), "l"), (tr("Minimize", "しまう"), #selector(NSWindow.performMiniaturize(_:)), "m"),
                       (tr("Close", "閉じる"), #selector(NSWindow.performClose(_:)), "w")])
        NSApp.mainMenu = bar
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
