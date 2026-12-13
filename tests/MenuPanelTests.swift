// Isolated checks for the native menu. No live collector, hardware or network.
import Foundation

@main
struct MenuPanelTests {
    static func main() throws {
        var tray = TrayState()
        let day = "2026-01-02"
        func record(_ stamp: Double, _ total: Double, _ error: String? = nil) {
            tray.receive(TraySample(today: day,
                days: [.init(day: "2026-01-01", down: 999, up: 999), .init(day: day, down: total, up: 1)],
                points: [.init(stamp: stamp, down: 0, up: total)],
                updated: day + "T15:00:08+08:00", error: error))
        }
        for i in 0..<100 { record(Double(2 * i), Double(i)) }
        precondition(tray.history.count == 31 && tray.total == 100 && tray.time == "15:00:08")
        record(198, 99)
        precondition(tray.history.count == 31, "repeated tray polls must not duplicate samples")
        record(270, 1)
        precondition(tray.history.count == 1 && tray.history.first?.stamp == 270, "gap after sleep")
        record(165, 1)
        precondition(tray.history.count == 1 && tray.history.first?.stamp == 165, "clock moved back")
        record(167, 3, "error")
        precondition(tray.total == nil && !tray.isRecording && tray.history.isEmpty)
        record(169, 0)
        precondition(tray.isRecording && tray.total == 1 && tray.issue == nil)
        precondition(TrayState.quantity(999_990, rate: true) == ("1.0", "MB/s"))
        precondition(TrayState.quantity(0) == ("0", "B"))

        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func read(_ json: String) throws -> PanelDevice {
            try decoder.decode(PanelDevice.self, from: Data(json.utf8))
        }
        let first = try read(#"{"cpu":null,"memory_total":16,"memory_used":8,"temperature_source":"die","temperature":52.1,"thermal":0}"#)
        precondition(first.cpu == nil && first.memory == 50 && first.chip == 52.1)
        let absent = try read(#"{"cpu":0,"memory_total":0,"memory_used":0,"temperature_source":"zone","temperature":36,"thermal":2}"#)
        precondition(absent.cpu == 0 && absent.memory == nil && absent.chip == nil)
        precondition(absent.thermalLabel == "过热")
        let invalid = try read(#"{"memory_total":2,"memory_used":5,"temperature_source":"die","temperature":0,"thermal":9}"#)
        precondition(invalid.memory == nil && invalid.chip == nil && invalid.thermalLabel == nil)
        print("Menu panel data and sensor tests passed")
    }
}
