//go:build windows

package main

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"runtime"
	"syscall"
	"testing"
	"time"
)

func TestTrayReadings(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/device":
			if r.Header.Get("X-Flow-Ledger") != "device" {
				t.Error("missing device header")
			}
			fmt.Fprint(w, `{"cpu":0,"memory_used":2,"memory_total":8,"temperature":41.5,"temperature_source":"zone"}`)
		case "/api/tray":
			fmt.Fprint(w, `{"today":"d","days":[{"day":"d","down":700000000,"up":300000000}],"points":[{"stamp":200,"down":1000000,"up":20}]}`)
		default:
			t.Error("unexpected request")
		}
	}))
	defer server.Close()
	url = server.URL
	defer func() { url = "" }()
	f := readFlow(server.Client())
	if !f.valid || f.total != 1e9 || !f.hasRates || rateText(f.down) != "1.0 MB/s" || rateText(f.up) != "20 B/s" {
		t.Fatal("incorrect daily traffic or rate")
	}
	device := readDevice(context.Background(), url)
	if device.labels() != [3]string{"0.0%", "25.0%", "41.5°C"} {
		t.Fatal("invalid hardware display")
	}
	device.Source, device.Used, device.CPU = "", nil, nil
	if device.labels() != [3]string{"—", "—", "—"} {
		t.Fatal("missing sensors must not read zero")
	}
}

func TestMinuteAndWorkArea(t *testing.T) {
	q := quickPanel{dpi: 144}
	for second := 0; second < 150; second += 2 {
		q.record(flowReading{at: time.Unix(int64(second), 0), hasRates: true})
	}
	q.record(q.current)
	if len(q.recent) != 31 || q.current.at.Sub(q.recent[0].at) != time.Minute {
		t.Fatal("wrong rolling window or duplicated point")
	}
	q.record(flowReading{at: time.Unix(190, 0), hasRates: true})
	if len(q.recent) != 1 {
		t.Fatal("history crossed a sleep gap")
	}
	q.record(flowReading{})
	if q.current.valid || len(q.recent) != 0 {
		t.Fatal("stale data after outage")
	}
	area := rect{-1920, -100, 0, 960}
	for _, pos := range []point{{-8, 985}, {-1919, -108}, {-1900, 300}} {
		q.anchor = pos
		x, y, w, h := q.position(area)
		if x < -1920 || y < -100 || x+w > 0 || y+h > 960 || w != 594 {
			t.Fatal("off-screen panel at 150% DPI")
		}
	}
}

func TestNativePanel(t *testing.T) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	quick = quickPanel{dpi: 96, hwnd: createQuickWindow()}
	if quick.hwnd == 0 {
		t.Fatal("no native popup window")
	}
	defer call(user, "DestroyWindow", quick.hwnd)
	quick.visible = true
	for i := 0; i < 31; i++ {
		quick.record(flowReading{at: time.Unix(int64(i*2), 0), valid: true, hasRates: true, down: float64(i) * 10000})
	}
	// Paint to a memory DC on the Windows runner, never capture the user's desktop.
	screen := call(user, "GetDC", 0)
	defer call(user, "ReleaseDC", 0, screen)
	dc := call(gdi, "CreateCompatibleDC", screen)
	defer call(gdi, "DeleteDC", dc)
	bmp := call(gdi, "CreateCompatibleBitmap", screen, panelWidth, panelHeight)
	defer call(gdi, "DeleteObject", bmp)
	prev := call(gdi, "SelectObject", dc, bmp)
	defer call(gdi, "SelectObject", dc, prev)
	canvas := panelCanvas{dc, &quick}
	canvas.draw()
	if call(gdi, "GetPixel", dc, 36, 288) != colorRef(0xdfeaff) {
		t.Fatal("quick action did not render")
	}
	handle, _ := syscall.GetCurrentProcess()
	count := func() uintptr { return call(user, "GetGuiResources", uintptr(handle), 0) }
	before := count()
	for i := 0; i < 25; i++ {
		canvas.draw()
	}
	if count() > before+2 {
		t.Fatal("GDI handles leaked")
	}
	ctx, cancel := context.WithCancel(context.Background())
	quick.cancel = cancel
	quick.results = make(chan deviceReading, 1)
	call(user, "SendMessageW", quick.hwnd, 0x100, 27, 0)
	if ctx.Err() == nil || quick.visible || quick.results != nil {
		t.Fatal("Escape failed to stop the device session")
	}
}
