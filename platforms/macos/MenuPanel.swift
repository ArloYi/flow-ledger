import AppKit
import SwiftUI

// Only the small tray response is needed while the panel is closed.
struct TraySample: Decodable {
    struct Point: Decodable {
        let stamp, down, up: Double
    }
    struct Day: Decodable {
        let day: String
        let down, up: Double
    }
    let today: String
    let days: [Day]
    let points: [Point]
    let updated: String?
    let error: String?
}

struct TrayState {
    private(set) var history: [TraySample.Point] = []
    private(set) var total: Double?
    private(set) var time = ""
    private(set) var issue: String?
    var isRecording: Bool { !time.isEmpty && issue == nil }

    mutating func disconnect(_ message: String) {
        self = TrayState()
        issue = message
    }

    mutating func receive(_ sample: TraySample) {
        if let error = sample.error {
            disconnect(error)
            return
        }
        issue = nil
        time = String((sample.updated ?? "").dropFirst(11).prefix(8))
        total = sample.days.first { $0.day == sample.today }.map { $0.down + $0.up }
        guard let point = sample.points.last else { history.removeAll(); return }
        // A pause or a clock correction must never look like steady traffic.
        if let last = history.last {
            let gap = point.stamp - last.stamp
            if gap == 0 { return }
            if gap < 0 || gap > 6 { history.removeAll() }
        }
        history.append(point)
        while history.count > 31 || history[0].stamp < point.stamp - 60 { history.removeFirst() }
    }

    static func quantity(_ value: Double?, rate: Bool = false) -> (String, String) {
        guard var n = value, n.isFinite, n >= 0 else { return ("–", "") }
        let units = ["B", "KB", "MB", "GB", "TB", "PB"]
        var i = 0
        while n >= 1000 && i < units.count - 1 { n /= 1000; i += 1 }
        if n >= 999.95 && i < units.count - 1 { n /= 1000; i += 1 }
        return (String(format: i == 0 ? "%.0f" : "%.1f", n), units[i] + (rate ? "/s" : ""))
    }
}

// Decode only fields actually displayed. Never write readings to disk.
struct PanelDevice: Decodable {
    let cpu: Double?
    let cores: Int?
    let memoryUsed, memoryTotal: Double?
    let temperature: Double?
    let temperatureSource: String?
    let thermal: Int?

    var memory: Double? {
        guard let used = memoryUsed, let total = memoryTotal,
              total > 0, used >= 0, used <= total else { return nil }
        return 100 * used / total
    }
    var memoryDetail: String? {
        guard memory != nil, let used = memoryUsed, let total = memoryTotal else { return nil }
        return String(format: "%.1f / %g GB", used / 1073741824, total / 1073741824)
    }
    var chip: Double? {
        guard temperatureSource == "die", let value = temperature, value > 0, value < 130 else { return nil }
        return value
    }
    var thermalLabel: String? {
        switch thermal {
        case 0: return "散热正常"
        case 1: return "轻度升温"
        case 2: return "过热"
        case 3: return "严重过热"
        default: return nil
        }
    }
}

@MainActor
final class PanelModel: ObservableObject {
    @Published var tray = TrayState()
    @Published var login = false
    @Published private(set) var device: PanelDevice?
    @Published private(set) var waiting = true
    @Published private(set) var failed = false
    private var reader: Task<Void, Never>?

    func start(at base: URL, session: URLSession = .shared) {
        guard reader == nil, base.host == "127.0.0.1", base.scheme == "http" else { return }
        var request = URLRequest(url: base.appendingPathComponent("api/device"))
        request.timeoutInterval = 7
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("device", forHTTPHeaderField: "X-Flow-Ledger")
        // The same local monitor is shared with the full computer view.
        reader = Task { [weak self] in
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            var first = true
            while !Task.isCancelled {
                var delay = 3.0
                do {
                    let (data, response) = try await session.data(for: request)
                    guard !Task.isCancelled, self != nil else { return }
                    guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
                    let reading = try decoder.decode(PanelDevice.self, from: data)
                    self?.device = reading
                    self?.failed = false
                    // CPU load is a difference between two readings. Server cache lasts one second.
                    self?.waiting = first && reading.cpu == nil
                    if first && reading.cpu == nil { delay = 1.1 }
                    first = false
                } catch {
                    guard !Task.isCancelled, self != nil else { return }
                    self?.device = nil
                    self?.failed = true
                    self?.waiting = false
                    first = true
                }
                do { try await Task.sleep(for: .seconds(delay)) } catch { return }
            }
        }
    }

    func stop(disconnected: Bool = false) {
        reader?.cancel()
        reader = nil
        device = nil
        waiting = !disconnected
        failed = false
    }

    deinit { reader?.cancel() }
}

enum PanelAction {
    case open, export, folder, quit, login(Bool)
}

private enum Tint {
    static let ink = Color(red: 0.065, green: 0.135, blue: 0.225)
    static let muted = Color(red: 0.30, green: 0.38, blue: 0.47)
    static let line = Color(red: 0.84, green: 0.89, blue: 0.93)
    static let blue = Color(red: 0.04, green: 0.37, blue: 0.85)
    static let violet = Color(red: 0.41, green: 0.26, blue: 0.83)
    static let amber = Color(red: 0.8, green: 0.32, blue: 0.025)
    static let green = Color(red: 0, green: 0.47, blue: 0.37)
}

// Shared, time-based scale for incoming and outgoing traffic. No invented samples.
private struct SpeedTrace: View {
    let points: [TraySample.Point]
    var body: some View {
        Canvas { ctx, size in
            guard let now = points.last?.stamp else { return }
            let peak = max(1, points.reduce(0.0) { max($0, $1.down, $1.up) })
            let floor = size.height - 3
            for ratio in [0.0, 0.5, 1.0] {
                let y = 3 + (floor - 3) * ratio
                var guide = Path()
                guide.move(to: CGPoint(x: 0, y: y))
                guide.addLine(to: CGPoint(x: size.width, y: y))
                ctx.stroke(guide, with: .color(Tint.line), style: StrokeStyle(lineWidth: 0.6, dash: [2, 3]))
            }
            for down in [true, false] {
                let color = down ? Tint.green : Tint.amber
                let dots = points.map { p in
                    CGPoint(x: 3 + (size.width - 6) * (1 - (now - p.stamp) / 60),
                            y: floor - (floor - 3) * (down ? p.down : p.up) / peak)
                }
                guard let start = dots.first, let end = dots.last else { continue }
                var trace = Path()
                trace.addLines(dots)
                var area = trace
                area.addLine(to: CGPoint(x: end.x, y: floor))
                area.addLine(to: CGPoint(x: start.x, y: floor))
                area.closeSubpath()
                ctx.fill(area, with: .linearGradient(Gradient(colors: [color.opacity(0.19), color.opacity(0.01)]),
                                                       startPoint: .zero, endPoint: CGPoint(x: 0, y: floor)))
                ctx.stroke(trace, with: .color(color), style: StrokeStyle(lineWidth: 1.55, lineCap: .round,
                             lineJoin: .round, dash: down ? [] : [3, 3]))
                ctx.fill(Path(ellipseIn: CGRect(x: end.x-2.6, y: end.y-2.6, width: 5.2, height: 5.2)), with: .color(color))
            }
        }
        .accessibilityHidden(true)
    }
}

private struct Readout: View {
    let icon: String
    let label: String
    let tint: Color
    let value: Double?
    let unit: String
    let detail: String
    var waiting = false
    var urgent = false

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Label(label, systemImage: icon)
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(tint)
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                if let value {
                    Text(String(format: "%.1f", value))
                        .font(.system(size: 25, weight: .semibold, design: .rounded)).monospacedDigit()
                    Text(unit).font(.system(size: 13, weight: .medium)).foregroundColor(Tint.muted)
                } else {
                    Text(waiting ? "读取中" : "–")
                        .font(.system(size: waiting ? 15 : 24, weight: .medium))
                        .foregroundColor(Tint.muted)
                }
            }
            .frame(height: 30)
            .minimumScaleFactor(0.78)
            Text(detail).font(.system(size: 11, weight: urgent ? .semibold : .medium))
                .foregroundColor(urgent ? Color(red: 0.76, green: 0.15, blue: 0.1) : Tint.muted)
                .minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .lineLimit(1)
        .accessibilityElement(children: .combine)
    }
}

private struct PanelButton: ButtonStyle {
    var primary = false
    // Select the SwiftUI property wrapper even on CLT-only toolchains without macro plugins.
    private typealias HoverState = State<Bool>
    @HoverState private var hover = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: primary ? 13 : 12, weight: .medium))
            .foregroundColor(primary ? Tint.blue : (hover ? Tint.blue : Tint.ink))
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, minHeight: primary ? 35 : 30)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(primary ? Tint.blue.opacity(hover ? 0.14 : 0.085) : (hover ? Tint.blue.opacity(0.08) : Color.clear)))
            .contentShape(Rectangle())
            .opacity(configuration.isPressed ? 0.68 : (primary && hover ? 0.89 : 1))
            .onHover { hover = $0 }
    }
}

struct MenuPanel: View {
    @ObservedObject var model: PanelModel
    let perform: (PanelAction) -> Void
    static let width: CGFloat = 358
    static let height: CGFloat = 395
    private var device: PanelDevice? { model.device }
    private var tray: TrayState { model.tray }

    var body: some View {
        VStack(spacing: 0) {
            header
            hardware.padding(.top, 17).padding(.bottom, 15)
            traffic
            actions.padding(.top, 10)
        }
        .foregroundColor(Tint.ink)
        .padding(.horizontal, 16)
        .frame(width: Self.width, height: Self.height)
        .background(
            ZStack {
                Color.white
                RadialGradient(colors: [Color.cyan.opacity(0.15), .clear],
                               center: .topLeading, startRadius: 8, endRadius: 185)
                RadialGradient(colors: [Tint.violet.opacity(0.105), .clear],
                               center: UnitPoint(x: 0.83, y: -0.1), startRadius: 10, endRadius: 220)
                LinearGradient(colors: [.clear, Tint.blue.opacity(0.035)],
                               startPoint: .center, endPoint: .bottom)
            }
        )
        .environment(\.colorScheme, .light)
    }

    private var header: some View {
        HStack(spacing: 7) {
            Image(nsImage: NSApplication.shared.applicationIconImage).resizable().frame(width: 25, height: 25)
                .accessibilityHidden(true)
            Text("流量手账").font(.system(size: 15, weight: .semibold))
            Spacer()
            Circle().fill(tray.isRecording ? Tint.green : Tint.amber).frame(width: 6, height: 6)
            Text(tray.issue == nil ? (tray.isRecording ? "正在记录" : "连接中") : "记录中断")
                .font(.system(size: 11, weight: .medium))
                .foregroundColor(tray.isRecording ? Tint.green : Tint.amber)
                .help(tray.issue ?? "流量采集状态")
            if tray.isRecording {
                Text(tray.time).font(.system(size: 11)).monospacedDigit().foregroundColor(Tint.muted)
            }
        }
    }

    private var hardware: some View {
        let missing = model.failed ? "正在重试" : model.waiting ? " " : "暂无读数"
        let cpu = device?.cpu.flatMap { (0...100).contains($0) ? $0 : nil }
        return HStack(spacing: 13) {
            Readout(icon: "cpu", label: "CPU", tint: Tint.blue, value: cpu, unit: "%",
                    detail: device?.cores.map { "\($0) 核处理器" } ?? (cpu == nil ? missing : "使用率"), waiting: model.waiting)
            rule
            Readout(icon: "memorychip", label: "内存", tint: Tint.violet, value: device?.memory, unit: "%",
                    detail: device?.memoryDetail ?? missing, waiting: device == nil && model.waiting)
            rule
            Readout(icon: "thermometer.medium", label: "芯片温度", tint: Tint.amber, value: device?.chip, unit: "°C",
                    detail: device?.thermalLabel ?? (device?.chip != nil ? "最高测点" : missing),
                    waiting: device == nil && model.waiting, urgent: (device?.thermal ?? 0) >= 2)
                .help("显示芯片测点最高温，散热状态由 macOS 提供")
        }
        .padding(.horizontal, 5)
    }

    private var rule: some View { Rectangle().fill(Tint.line).frame(width: 1, height: 56) }

    private func speed(_ label: String, _ value: Double?, _ icon: String, _ color: Color) -> some View {
        let parts = TrayState.quantity(value, rate: true)
        return VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 3) {
                Image(systemName: icon)
                Text(label)
            }.font(.system(size: 11, weight: .medium)).foregroundColor(color)
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(parts.0).font(.system(size: 16, weight: .semibold, design: .rounded)).monospacedDigit()
                Text(parts.1).font(.system(size: 10)).foregroundColor(Tint.muted)
            }
        }.lineLimit(1).frame(maxWidth: .infinity, alignment: .leading).accessibilityElement(children: .combine)
    }

    private var traffic: some View {
        let total = TrayState.quantity(tray.total)
        return VStack(spacing: 7) {
            HStack(alignment: .top, spacing: 8) {
                speed("下载", tray.history.last?.down, "arrow.down", Tint.green)
                speed("上传", tray.history.last?.up, "arrow.up", Tint.amber)
                VStack(alignment: .trailing, spacing: 3) {
                    Text("今日流量").font(.system(size: 11, weight: .medium)).foregroundColor(Tint.muted)
                    HStack(alignment: .firstTextBaseline, spacing: 2) {
                        Text(total.0).font(.system(size: 16, weight: .semibold, design: .rounded)).monospacedDigit()
                        Text(total.1).font(.system(size: 10)).foregroundColor(Tint.muted)
                    }
                }.frame(width: 86, alignment: .trailing).accessibilityElement(children: .combine)
            }
            ZStack {
                if tray.history.count >= 2 {
                    SpeedTrace(points: tray.history)
                } else {
                    Text(tray.issue ?? "等待网速采样")
                        .font(.system(size: 11)).foregroundColor(Tint.muted)
                        .multilineTextAlignment(.center).lineLimit(2)
                }
            }.frame(height: 42)
            HStack {
                Text("60 秒前")
                Spacer()
                Text("现在")
            }.font(.system(size: 10)).foregroundColor(Tint.muted).opacity(tray.history.count >= 2 ? 1 : 0)
        }
        .padding(.horizontal, 13).padding(.vertical, 11)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.white))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Tint.line, lineWidth: 0.8))
    }

    private var actions: some View {
        VStack(spacing: 4) {
            Button { perform(.open) } label: {
                HStack(spacing: 7) {
                    Text("打开流量手账")
                    Text("NEW").font(.system(size: 9, weight: .bold, design: .rounded))
                        .padding(.horizontal, 4).padding(.vertical, 2)
                        .foregroundColor(.white)
                        .background(RoundedRectangle(cornerRadius: 4).fill(Tint.blue))
                    Spacer()
                    Image(systemName: "arrow.up.right").font(.system(size: 12, weight: .semibold))
                }.padding(.horizontal, 4)
            }.buttonStyle(PanelButton(primary: true)).accessibilityLabel("打开流量手账，新版")
            HStack(spacing: 3) {
                Button { perform(.export) } label: { Label("导出分钟明细", systemImage: "square.and.arrow.down") }
                Button { perform(.folder) } label: { Label("数据文件夹", systemImage: "folder") }
            }.buttonStyle(PanelButton())
            Rectangle().fill(Tint.line).frame(height: 0.7)
            HStack(spacing: 6) {
                Toggle("登录 Mac 后自动记录", isOn: Binding(get: { model.login }, set: { perform(.login($0)) }))
                    .toggleStyle(.switch).controlSize(.mini).tint(Tint.blue)
                    .font(.system(size: 11))
                Spacer()
                Button { perform(.quit) } label: { Label("退出", systemImage: "power") }
                    .buttonStyle(PanelButton()).frame(width: 74)
                    .help("退出并停止流量记录").accessibilityLabel("退出并停止记录")
            }.padding(.leading, 4)
        }
    }
}
