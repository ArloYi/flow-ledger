# Flow Ledger

**English** · [简体中文](README.zh-CN.md)

Track your Mac or PC's network usage from the menu bar or system tray. See how much data went over a phone hotspot, find the minute a download peaked, and check the computer's current load without leaving the app.

**[Download Flow Ledger 2.1.0](https://github.com/ArloYi/flow-ledger/releases/tag/v2.1.0)** · [Install or upgrade](docs/INSTALL.md) · [Privacy](docs/PRIVACY.md) · [Build and test](docs/DEVELOPMENT.md)

![Daily totals and a minute-by-minute upload and download chart with a time selected](docs/overview.png)

*The interface is in Simplified Chinese. Both screenshots use synthetic readings and names.*

## Choose a package

| System | Download |
| --- | --- |
| macOS 13 or later on Apple Silicon | [Drag-to-install DMG](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.0/FlowLedger-2.1.0-macOS-arm64.dmg) |
| Windows 10 or 11 on x64 | [Installer](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.0/FlowLedger-2.1.0-Windows-x64-Setup.exe) · [Portable ZIP](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.0/FlowLedger-2.1.0-Windows-x64-portable.zip) |

The packages include Python. No development tools or account are required. The Mac build has an ad hoc signature and no Apple notarization. The Windows builds have no publisher signature. Your system may display a warning or block the app. [Verify SHA-256 checksums](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.0/SHA256SUMS.txt).

## Find an answer quickly

1. **What did I use today?** Open **概览**. The Mac menu bar shows the combined daily total, such as `1.2G`. On Windows, hover over the tray icon. Move the pointer across the graph or focus it and use the arrow keys to inspect individual minutes.
2. **Which network used it?** In **网络**, choose **编辑** and label each recognized network as Wi-Fi, hotspot or other. The app remembers the label. Unknown traffic and handovers are kept separate.
3. **What happened two months ago?** Open **历史记录 → 月份导航 → 上上月**. Pick a day to expand its minutes. Export the selected month and network, or use **导出全部分钟** for all saved minutes across all networks. Empty dates stay distinct from observed zeroes.
4. **Is my computer busy?** Open **电脑状态** for the last minute of CPU readings, memory, available disk space, temperature and battery status where supported. The app's own CPU and memory figures cover its launcher and collector, excluding the browser. Switching away stops hardware polling.

![Computer status with a CPU chart, memory, chip temperature and battery readings](docs/computer.png)

On supported Macs the temperature is the highest accessible chip reading. Windows can report system thermal zones, which may be elsewhere on the board. A dash means a reading is unavailable. Battery watts show charge or discharge at the battery. Total system power can differ substantially.

## Recording and privacy

- Closing the window keeps recording. Choose the menu's login-start option to resume after signing in. Quit the menu bar or tray app to stop.
- Flow Ledger counts physical adapter bytes, including local transfers and VPN overhead. Carrier totals may differ. It cannot reconstruct usage while it was closed. A historical daily total that predates minute recording remains a daily total.
- Normal recording and computer metrics stay local. Only a separately confirmed speed test contacts Cloudflare. It downloads 16 MiB and uploads 4 MiB, about 22 MB including overhead. Cancel at any time. Speed bands mark the last successful test on the selected network. Short tests may underestimate fast connections.
- Keep network labels, identifiers, usage databases, private screenshots and exports out of public issues. Read [how the data is handled](docs/PRIVACY.md).

## Development

The Python standard library handles accounting and local storage. The Mac wrapper uses Swift, AppKit and WebKit with an optional Objective-C status reader. Windows uses Go and Win32 with Edge app mode or the default browser. See the [build guide and offline capacity test](docs/DEVELOPMENT.md).

Project code is licensed under [MIT](LICENSE). Bundled dependencies retain [their own licenses](third_party/).
