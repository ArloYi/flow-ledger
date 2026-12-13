//go:build windows

package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"
)

// Read only the fields needed for the tray. No names, identities or disk history.
type flowReading struct {
	at              time.Time
	total, down, up float64
	valid, hasRates bool
}

var pendingFlow flowReading // protected by mu

func readFlow(client *http.Client) flowReading {
	var state struct {
		Today string
		Error *string
		Days  []struct {
			Day      string
			Down, Up float64
		}
		Points []struct{ Down, Up, Stamp float64 }
	}
	response, err := client.Get(url + "/api/tray")
	if err != nil {
		return flowReading{}
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(response.Body, 65536)).Decode(&state) != nil || state.Error != nil {
		return flowReading{}
	}
	for _, d := range state.Days {
		if d.Day == state.Today {
			f := flowReading{total: d.Down + d.Up, valid: true}
			if n := len(state.Points); n > 0 {
				p := state.Points[n-1]
				f.at = time.UnixMilli(int64(p.Stamp * 1000))
				f.down, f.up, f.hasRates = p.Down, p.Up, p.Stamp > 0 && p.Down >= 0 && p.Up >= 0
			}
			return f
		}
	}
	return flowReading{}
}

type deviceReading struct {
	CPU, Temperature *float64
	Source           string   `json:"temperature_source"`
	Total            *float64 `json:"memory_total"`
	Used             *float64 `json:"memory_used"`
}

func (d deviceReading) labels() [3]string {
	labels := [3]string{"—", "—", "—"}
	if d.CPU != nil && *d.CPU >= 0 && *d.CPU <= 100 {
		labels[0] = fmt.Sprintf("%.1f%%", *d.CPU)
	}
	if d.Used != nil && d.Total != nil && *d.Total > 0 && *d.Used >= 0 && *d.Used <= *d.Total {
		labels[1] = fmt.Sprintf("%.1f%%", *d.Used / *d.Total * 100)
	}
	if d.Temperature != nil && d.Source == "zone" && *d.Temperature > 0 && *d.Temperature < 130 {
		labels[2] = fmt.Sprintf("%.1f°C", *d.Temperature)
	}
	return labels
}

func readDevice(ctx context.Context, base string) (d deviceReading) {
	req, err := http.NewRequestWithContext(ctx, "GET", base+"/api/device", nil)
	if err != nil {
		return
	}
	req.Header.Set("X-Flow-Ledger", "device")
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(res.Body, 65536)).Decode(&d) != nil {
		return deviceReading{}
	}
	return
}

func rateText(n float64) string {
	for _, unit := range []string{"B/s", "KB/s", "MB/s", "GB/s", "TB/s"} {
		if n < 1000 || unit == "TB/s" {
			if unit == "B/s" {
				return fmt.Sprintf("%.0f %s", n, unit)
			}
			return fmt.Sprintf("%.1f %s", n, unit)
		}
		n /= 1000
	}
	return "—"
}
