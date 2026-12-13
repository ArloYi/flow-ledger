# Development and validation

**English** | [简体中文](DEVELOPMENT.zh-CN.md)

No npm or pip packages are required. The shared core uses the Python standard library, the Mac shell uses Swift/AppKit + Objective-C, and the Windows shell and installer use Go/Win32.

## Tests

With Python 3.9 or later:

```sh
python3 scripts/test.py
node tests/test_speed_consent.cjs
node --check app/ui/app.js
node --check app/ui/device.js
python3 scripts/privacy_scan.py . --source
```

Node 20 or later is needed only for the interface checks. The suite covers accounting, fault recovery, network changes, calendar boundaries, consent, streaming downloads and optional sensors. Windows skips Mac-specific fixtures. CI exercises Windows install, upgrade, bundled collection, CPU sampling, uninstall and data preservation. Physical hotspot handovers and vendor-specific sensors still need testing on corresponding hardware.

## Offline capacity test

These commands create disposable synthetic ledgers. They never open a user's records or initiate a speed test. The 3,600-day case needs about 287 MB of temporary database space. Each round reports median, p95 and peak time for the Python query and JSON encoding. CSV time to first chunk and full generation are reported separately. Timings exclude browser rendering, transport and saving the download.

```sh
python3 scripts/benchmark.py --days 36 --samples 200 --rounds 3 --export --legacy-poll
python3 scripts/benchmark.py --days 360 --samples 200 --rounds 3 --export
python3 scripts/benchmark.py --days 3600 --samples 200 --rounds 3 --export
```

## Build for Mac

Use an Apple Silicon Mac with Xcode Command Line Tools and Python 3.12+ (the download script uses safe tar extraction APIs).

```sh
python3 scripts/fetch_runtime.py macos --dest .build/macos
python3 scripts/build_macos.py --runtime .build/macos/python
```

Outputs `dist/流量手账.app` and an arm64 DMG with a bundled runtime. The build script applies ad-hoc signatures only. A production distribution needs a Developer ID and notarization.

## Build for Windows

Use Go 1.25+ and Python 3.12+ on Windows or Mac:

```sh
python3 scripts/fetch_runtime.py windows --dest .build/windows
python3 scripts/build_windows.py --runtime .build/windows --icon docs/icon.png
```

Outputs an x64 Setup EXE and portable ZIP. Windows package names and the installer read the version from `platforms/windows/VERSION`. On Windows, run `go test -v ./...` in `platforms/windows` to check the native quick panel. Both use the same verified Python embeddable runtime and shared core. The installer embeds the ZIP and never reads the developer's database or settings.

Windows collection uses `GetIfTable2` hardware adapter byte counters, plus routing and neighbor tables for gateway identity. IPv6-only or unavailable gateway identities remain unclassified. The tray uses Win32 APIs; the window uses Edge app mode.

## Run from source

```sh
python3 app/core/server.py --open --data-dir .data
```

For computer status in Mac source mode, compile the reader before starting the service. The packaged app includes it.

```sh
xcrun clang -O2 -fobjc-arc -framework Foundation -framework IOKit platforms/macos/DeviceProbe.m -o app/core/DeviceProbe
```

Requires physical adapter access on Mac or Windows. This mode starts collection and a browser page, without the native tray shell. Do not commit `.data` or exported personal records.

## Privacy review

`privacy_scan.py` accepts `--known-private private-values.json`, an external JSON array of strings to reject. It reports only matched rule types and filenames. Keep that file outside the source tree. Also review the Git file list, commit metadata and extracted packages before publishing.
