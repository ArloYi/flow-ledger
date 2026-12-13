//go:build windows

package main

import (
	"context"
	"syscall"
	"time"
	"unsafe"
)

const (
	panelWidth  = 396
	panelHeight = 326
	panelTimer  = 1
)

type rect struct{ Left, Top, Right, Bottom int32 }
type monitorInfo struct {
	Size          uint32
	Monitor, Work rect
	Flags         uint32
}

type quickPanel struct {
	hwnd         uintptr
	dpi          int
	visible      bool
	anchor       point
	outsideSince time.Time
	current      flowReading
	recent       []flowReading
	device       deviceReading
	results      chan deviceReading
	cancel       context.CancelFunc
	started      time.Time
}

var quick quickPanel // All window state belongs to the tray message thread.

func enableDPI() {
	awareness := user.NewProc("SetProcessDpiAwarenessContext")
	if awareness.Find() == nil {
		awareness.Call(^uintptr(3)) // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
	} else {
		call(user, "SetProcessDPIAware")
	}
}

func panelDPI(hwnd uintptr) int {
	dpi := user.NewProc("GetDpiForWindow")
	if dpi.Find() == nil {
		if value, _, _ := dpi.Call(hwnd); value >= 96 && value <= 768 {
			return int(value)
		}
	}
	return 96
}

func (q *quickPanel) px(n int) int {
	return (n*q.dpi + 48) / 96
}

func (q *quickPanel) record(f flowReading) {
	q.current = f
	if !f.hasRates {
		q.recent = nil
	} else {
		if n := len(q.recent); n > 0 {
			gap := f.at.Sub(q.recent[n-1].at)
			if gap < 0 || gap > 6*time.Second {
				q.recent = nil
			} else if gap == 0 {
				q.recent = q.recent[:n-1]
			}
		}
		for len(q.recent) > 0 && (f.at.Sub(q.recent[0].at) > time.Minute || len(q.recent) >= 61) {
			q.recent = q.recent[1:]
		}
		q.recent = append(q.recent, f)
	}
	if q.visible {
		call(user, "InvalidateRect", q.hwnd, 0, 0)
	}
}

// Each opening owns a separate result channel so a delayed response from an
// earlier visit cannot appear in a new one. No hardware polling while hidden.
func (q *quickPanel) startDevice(base string) {
	ctx, stop := context.WithCancel(context.Background())
	ch := make(chan deviceReading, 1)
	q.results, q.cancel, q.started = ch, stop, time.Now()
	go func() {
		for {
			request, cancel := context.WithTimeout(ctx, 4*time.Second)
			d := readDevice(request, base)
			cancel()
			select {
			case <-ctx.Done():
				return
			case ch <- d:
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(2 * time.Second):
			}
		}
	}()
}

func hideQuickPanel() {
	if !quick.visible {
		return
	}
	quick.visible = false
	call(user, "KillTimer", quick.hwnd, panelTimer)
	if quick.cancel != nil {
		quick.cancel()
		quick.cancel = nil
	}
	quick.device, quick.results = deviceReading{}, nil
	call(user, "ShowWindow", quick.hwnd, 0)
}

func (q *quickPanel) position(work rect) (int, int, int, int) {
	w, h, gap := q.px(panelWidth), q.px(panelHeight), q.px(8)
	x := int(q.anchor.X) - w/2
	y := int(q.anchor.Y) - h - gap
	if y < int(work.Top) {
		y = int(q.anchor.Y) + gap
	}
	x = max(int(work.Left), min(x, int(work.Right)-w))
	y = max(int(work.Top), min(y, int(work.Bottom)-h))
	return x, y, w, h
}

func createQuickWindow() uintptr {
	module := call(kernel, "GetModuleHandleW", 0)
	name := wide("FlowLedgerQuickPanel")
	cls := wndclass{Style: 0x20000, Proc: syscall.NewCallback(quickProc), Instance: module,
		Class: name, Cursor: call(user, "LoadCursorW", 0, 32512)}
	call(user, "RegisterClassW", uintptr(unsafe.Pointer(&cls)))
	// WS_EX_TOOLWINDOW | WS_EX_TOPMOST, WS_POPUP
	return call(user, "CreateWindowExW", 0x88, uintptr(unsafe.Pointer(name)), ptr("流量手账 · 快速查看"),
		0x80000000, 0, 0, panelWidth, panelHeight, 0, 0, module, 0)
}

func toggleQuickPanel() {
	if quick.visible {
		hideQuickPanel()
		return
	}
	if quick.hwnd == 0 {
		quick.hwnd = createQuickWindow()
	}
	if quick.hwnd == 0 {
		openWindow()
		return
	}
	call(user, "GetCursorPos", uintptr(unsafe.Pointer(&quick.anchor)))
	// Move the hidden window first to query the DPI of the intended monitor.
	call(user, "SetWindowPos", quick.hwnd, 0, uintptr(quick.anchor.X), uintptr(quick.anchor.Y), 1, 1, 0x14)
	m := call(user, "MonitorFromWindow", quick.hwnd, 2)
	var mi monitorInfo
	mi.Size = uint32(unsafe.Sizeof(mi))
	if call(user, "GetMonitorInfoW", m, uintptr(unsafe.Pointer(&mi))) == 0 {
		openWindow()
		return
	}
	quick.dpi = panelDPI(quick.hwnd)
	// Keep the full button visible on small, highly scaled displays.
	quick.dpi = min(quick.dpi, int(mi.Work.Right-mi.Work.Left)*96/panelWidth, int(mi.Work.Bottom-mi.Work.Top)*96/panelHeight)
	x, y, w, h := quick.position(mi.Work)
	quick.outsideSince = time.Time{}
	quick.visible = true
	quick.startDevice(url)
	call(user, "SetWindowPos", quick.hwnd, ^uintptr(0), uintptr(x), uintptr(y), uintptr(w), uintptr(h), 0x40)
	call(user, "SetForegroundWindow", quick.hwnd)
	if quick.visible {
		call(user, "SetTimer", quick.hwnd, panelTimer, 125, 0)
		call(user, "InvalidateRect", quick.hwnd, 0, 0)
	}
}

func panelTick() {
	if !quick.visible {
		return
	}
	select {
	case quick.device = <-quick.results:
		call(user, "InvalidateRect", quick.hwnd, 0, 0)
	default:
	}
	var r rect
	var p point
	call(user, "GetWindowRect", quick.hwnd, uintptr(unsafe.Pointer(&r)))
	call(user, "GetCursorPos", uintptr(unsafe.Pointer(&p)))
	d := int32(quick.px(12))
	if (p.X >= r.Left && p.X < r.Right && p.Y >= r.Top && p.Y < r.Bottom) ||
		(p.X >= quick.anchor.X-d && p.X <= quick.anchor.X+d && p.Y >= quick.anchor.Y-d && p.Y <= quick.anchor.Y+d) {
		quick.outsideSince = time.Time{}
	} else if quick.outsideSince.IsZero() {
		quick.outsideSince = time.Now()
	} else if time.Since(quick.outsideSince) > 350*time.Millisecond {
		hideQuickPanel()
	}
}

func quickProc(hwnd uintptr, message uint32, wparam, lparam uintptr) uintptr {
	switch message {
	case 0x0006: // WM_ACTIVATE
		if wparam&0xffff == 0 {
			hideQuickPanel()
		}
	case 0x0010: // WM_CLOSE
		hideQuickPanel()
		return 0
	case 0x0113: // WM_TIMER
		panelTick()
		return 0
	case 0x0100: // WM_KEYDOWN
		switch wparam {
		case 27:
			hideQuickPanel()
		case 13, 32:
			hideQuickPanel()
			openWindow()
		}
		return 0
	case 0x0202: // WM_LBUTTONUP
		x, y := int(lparam&0xffff), int(lparam>>16&0xffff)
		if x >= quick.px(16) && x < quick.px(380) && y >= quick.px(268) && y < quick.px(310) {
			hideQuickPanel()
			openWindow()
		}
		return 0
	case 0x0014: // WM_ERASEBKGND, handled by the buffered paint below
		return 1
	case 0x000f: // WM_PAINT
		paintPanel(hwnd)
		return 0
	}
	return call(user, "DefWindowProcW", hwnd, uintptr(message), wparam, lparam)
}
