# Privacy and release checks

**English** | [简体中文](PRIVACY.zh-CN.md)

Flow Ledger saves daily and minute totals, network fingerprints, labels and types you enter, and successful speed tests locally. It uses adapter and gateway details to identify a network on this computer. Treat fingerprints and CSV exports as private. The app does not inspect packet contents, web pages, account credentials or contacts.

Opening **Computer status** or the quick panel in the 2.1.2 Mac build reads the CPU model, OS and hardware configuration, processor and memory load, storage capacity, uptime, and available thermal and battery counters. Readings live in memory and are excluded from the ledger and exports. Each view stops requesting readings when hidden. The Mac menu keeps the last minute of transfer rates in memory for its graph. An isolated Mac helper optionally reads hardware-specific chip sensors. Windows uses system thermal zones when available. Neither requires a sensor driver or administrator rights.

Regular recording stays local. The interface uses a loopback-only HTTP server, which other software on the same machine may be able to access. A separately confirmed speed test connects to Cloudflare, which can see the connection IP.

The public repository contains source, general documentation, synthetic test fixtures and dependency licenses. Databases, logs, real network names, private document links, local screenshots and history backups are excluded from source and installers. Test addresses and identifiers are synthetic.

Release review covers three layers:

1. Source and the Git file list: inspect secret patterns, private paths, actual network identifiers and files outside the release scope. Check author and committer email metadata as well.
2. Extracted packages: inspect Mac app resources and Windows portable contents; verify that the installer embeds the same ZIP payload. Exclude databases and runtime logs.
3. Published files: verify the remote tree and downloaded asset checksums against the reviewed local packages.

Automated scans help identify problems; they cannot prove that all privacy risks are absent. Never attach your database, real screenshots, logs or personal system paths directly to a public issue.
