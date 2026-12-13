# 流量手账 · Flow Ledger

[English](README.md) · **简体中文**

今天用了多少流量，哪一分钟下载最多，手机热点用了多少？在 Mac 菜单栏或 Windows 托盘打开流量手账，就能查看这些记录和电脑当前的负载。

**[下载 Mac 和 Windows 版 2.1.2](https://github.com/ArloYi/flow-ledger/releases/tag/v2.1.2)** · [安装与升级](docs/INSTALL.zh-CN.md) · [隐私说明](docs/PRIVACY.zh-CN.md) · [开发与验证](docs/DEVELOPMENT.zh-CN.md)

![今日用量、实时速率和最近一小时的下载与上传趋势](docs/overview.png)

*应用界面为简体中文。截图展示 Mac 版，使用虚构名称和模拟数据。*

## 安装包

| 系统 | 下载 |
| --- | --- |
| macOS 13 及以上，Apple 芯片 | [DMG 安装包 2.1.2](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.2/FlowLedger-2.1.2-macOS-arm64.dmg) |
| Windows 10 或 11，x64 · 2.1.2 | [安装程序](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.2/FlowLedger-2.1.2-Windows-x64-Setup.exe) · [便携 ZIP](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.2/FlowLedger-2.1.2-Windows-x64-portable.zip) |

安装包自带运行环境，无需安装开发工具或注册账号。Mac 包采用本地签名，未经 Apple 公证。Windows 包无发布者签名。系统可能提示或阻止运行。下载后可核对 [Mac 校验值](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.2/SHA256SUMS.txt)或 [Windows 校验值](https://github.com/ArloYi/flow-ledger/releases/download/v2.1.2/SHA256SUMS-Windows.txt)。

## 第一次使用

1. **看今天的流量**。Mac 菜单栏的 `1.2G` 代表今天累计下载和上传的总量。Windows 可悬停在托盘图标上查看。进入「概览」，移动指针或聚焦折线图后按左右键，读到每分钟的数据。
2. **区分 Wi-Fi 和手机热点**。打开「网络 → 编辑」，为识别出的网络命名并选择类型。下次连接会沿用分类，切换期间和无法识别的流量单列。
3. **查上上个月**。打开「历史记录 → 月份导航 → 上上月」。选中日期后可展开分钟记录。导出所选月会沿用网络筛选，导出全部分钟包含所有已保存月份和全部网络。没有记录的日期会与实测 0 B 区分。
4. **看电脑状态**。点 Mac 菜单栏的流量数字或 Windows 托盘图标，直接查看 CPU、内存、温度和最近一分钟的网速。点「打开流量手账」进入主窗口。进入「电脑状态」可以查看 CPU 使用率和最近 60 秒曲线、内存、磁盘空间、温度与电池。应用自身占用统计主程序与采集服务，不含浏览器。电脑状态页和快速面板都隐藏后停止刷新硬件读数。

![电脑状态显示 CPU 曲线、内存、芯片温度和电池读数](docs/computer.png)

受支持的 Mac 显示可读取的芯片测点最高温和系统热状态。Windows 显示系统提供的温区读数，测点可能位于主板等部件。无法获取的项目显示「—」。电池功率只反映充入或放出的功率，无法推算整机耗电。

## 记录与隐私

- 关闭窗口后继续记录，退出菜单栏或托盘应用后停止。可在菜单中设置登录后自动记录。
- 统计物理网卡的字节变化，包含局域网传输和 VPN 在物理链路上的开销，可能与运营商账单不同。应用未运行时无法补算。旧版只有日汇总的日期会保留原值。
- 流量和电脑状态留在本机。只有单独确认后才会连接 Cloudflare 测速，每次约下载 16 MiB、上传 4 MiB，含协议开销约 22 MB。可以取消。速度档位显示当前网络上次成功的测试结果，短时测试可能低估高速宽带。
- 提交公开问题时，请勿附上真实网络名称、标识、数据库、日志、私人截图或导出文件。详见[隐私说明](docs/PRIVACY.zh-CN.md)。

## 开发与许可证

共享采集和账本使用 Python 标准库。Mac 使用 Swift、AppKit、WebKit 和独立的 Objective-C 状态读取程序。Windows 使用 Go、Win32 和系统 Edge，缺少 Edge 时使用默认浏览器。构建及离线容量测试见[开发指南](docs/DEVELOPMENT.zh-CN.md)。

项目代码使用 [MIT 许可证](LICENSE)，随包依赖保留[各自的许可证](third_party/)。
