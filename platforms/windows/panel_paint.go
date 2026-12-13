//go:build windows

package main

import (
	"fmt"
	"syscall"
	"time"
	"unsafe"
)

var gdi = syscall.NewLazyDLL("gdi32.dll")

type paintState struct {
	DC                 uintptr
	Erase              int32
	Update             rect
	Restore, Increment int32
	Reserved           [32]byte
}

// Colors in source are ordinary RGB; GDI expects COLORREF byte order.
func colorRef(rgb uintptr) uintptr {
	return (rgb&255)<<16 | rgb&0xff00 | (rgb>>16)&255
}

type panelCanvas struct {
	dc uintptr
	*quickPanel
}

func (c panelCanvas) xy(n int) uintptr { return uintptr(c.px(n)) }

func (c panelCanvas) box(x, y, w, h, radius int, rgb uintptr) {
	brush := call(gdi, "CreateSolidBrush", colorRef(rgb))
	prev := call(gdi, "SelectObject", c.dc, brush)
	call(gdi, "RoundRect", c.dc, c.xy(x), c.xy(y), c.xy(x+w), c.xy(y+h), c.xy(radius*2), c.xy(radius*2))
	call(gdi, "SelectObject", c.dc, prev)
	call(gdi, "DeleteObject", brush)
}

func (c panelCanvas) label(text string, x, y, width, height, size, weight int, rgb uintptr, center bool) {
	font := call(gdi, "CreateFontW", uintptr(-c.px(size)), 0, 0, 0, uintptr(weight), 0, 0, 0,
		1, 0, 0, 5, 0, ptr("Microsoft YaHei UI"))
	prev := call(gdi, "SelectObject", c.dc, font)
	call(gdi, "SetTextColor", c.dc, colorRef(rgb))
	r := rect{int32(c.px(x)), int32(c.px(y)), int32(c.px(x + width)), int32(c.px(y + height))}
	flags := uintptr(0x824) // DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX
	if center {
		flags |= 1
	}
	call(user, "DrawTextW", c.dc, ptr(text), ^uintptr(0), uintptr(unsafe.Pointer(&r)), flags)
	call(gdi, "SelectObject", c.dc, prev)
	call(gdi, "DeleteObject", font)
}

const (
	ink    = 0x10233b
	muted  = 0x53657d
	blue   = 0x105ed6
	green  = 0x007c65
	orange = 0xbf500c
)

func (c panelCanvas) trend() {
	for _, y := range []int{187, 207, 227} {
		c.box(32, y, 332, 2, 0, 0xe7eff8)
	}
	if len(c.recent) == 0 {
		c.label("等待网速采样", 32, 190, 332, 32, 12, 400, muted, true)
		return
	}
	peak := 1.0
	for _, f := range c.recent {
		peak = max(peak, f.down, f.up)
	}
	now := c.recent[len(c.recent)-1].at
	for series, rgb := range []uintptr{green, orange} {
		pen := call(gdi, "CreatePen", 0, c.xy(2), colorRef(rgb))
		old := call(gdi, "SelectObject", c.dc, pen)
		var x, y int
		for i, f := range c.recent {
			value := f.down
			if series == 1 {
				value = f.up
			}
			x = 364 - int(now.Sub(f.at).Seconds()*332/60)
			y = 227 - int(value*39/peak)
			if i == 0 {
				call(gdi, "MoveToEx", c.dc, c.xy(x), c.xy(y), 0)
			} else {
				call(gdi, "LineTo", c.dc, c.xy(x), c.xy(y))
			}
		}
		call(gdi, "SelectObject", c.dc, old)
		call(gdi, "DeleteObject", pen)
		c.box(x-3, y-3, 7, 7, 3, rgb)
	}
	c.label("60 秒前", 32, 231, 75, 20, 11, 400, muted, false)
	c.label("现在", 338, 231, 32, 20, 11, 400, muted, false)
}

func (c panelCanvas) draw() {
	call(gdi, "SetBkMode", c.dc, 1)
	nullPen := call(gdi, "GetStockObject", 8)
	previous := call(gdi, "SelectObject", c.dc, nullPen)
	defer call(gdi, "SelectObject", c.dc, previous)
	c.box(0, 0, panelWidth+1, panelHeight+1, 0, 0xf2f7ff)
	if icon.Icon != 0 {
		call(user, "DrawIconEx", c.dc, c.xy(18), c.xy(15), icon.Icon, c.xy(24), c.xy(24), 0, 0, 3)
	}
	c.label("流量手账", 49, 11, 130, 31, 16, 700, ink, false)
	status, color := "等待采集", uintptr(muted)
	if c.current.valid {
		status, color = "正在记录", green
	}
	c.box(300, 23, 9, 9, 4, color)
	c.label(status, 315, 14, 70, 25, 13, 500, color, false)

	readings := c.device.labels()
	if readings[0] == "—" && time.Since(c.started) < 3*time.Second {
		readings[0] = "采样中"
	}
	values := [3]string{"—", "—", "—"}
	if c.current.valid {
		values[2] = fmt.Sprintf("%.1f GB", c.current.total/1e9)
	}
	if c.current.hasRates {
		values[0], values[1] = rateText(c.current.down), rateText(c.current.up)
	}
	c.box(16, 123, 364, 132, 12, 0xffffff)
	for i := 0; i < 3; i++ {
		x := 18 + 120*i
		if i > 0 {
			c.box(x, 58, 2, 48, 0, 0xd9e6fa)
		}
		c.label([3]string{"CPU", "内存", "系统温区"}[i], x, 49, 120, 23, 14, 600, [3]uintptr{blue, 0x6946d4, orange}[i], true)
		c.label(readings[i], x, 72, 120, 37, 22, 700, ink, true)
		c.label([3]string{"↓ 下载", "↑ 上传", "今日流量"}[i], x, 131, 120, 20, 12, 600, [3]uintptr{green, orange, muted}[i], true)
		c.label(values[i], x, 151, 120, 27, 15, 600, ink, true)
	}
	c.trend()
	c.box(16, 268, 364, 42, 9, 0xdfeaff)
	c.label("打开流量手账    ↗", 16, 268, 364, 42, 15, 600, blue, true)
}

func paintPanel(hwnd uintptr) {
	var ps paintState
	addr := uintptr(unsafe.Pointer(&ps))
	screen := call(user, "BeginPaint", hwnd, addr)
	defer call(user, "EndPaint", hwnd, addr)
	if screen == 0 || !quick.visible {
		return
	}
	w, h := uintptr(quick.px(panelWidth)), uintptr(quick.px(panelHeight))
	dc := call(gdi, "CreateCompatibleDC", screen)
	bitmap := call(gdi, "CreateCompatibleBitmap", screen, w, h)
	old := call(gdi, "SelectObject", dc, bitmap)
	panelCanvas{dc, &quick}.draw()
	call(gdi, "BitBlt", screen, 0, 0, w, h, dc, 0, 0, 0x00cc0020)
	call(gdi, "SelectObject", dc, old)
	call(gdi, "DeleteObject", bitmap)
	call(gdi, "DeleteDC", dc)
}
