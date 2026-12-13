"""Status must stay optional, local, ephemeral and independent of the ledger."""
import ctypes
import json
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from device import DeviceMonitor, MacProbe, utilization
from server import LocalHTTPServer, Meter, handler_for
import windows_device as win


class DeviceTests(unittest.TestCase):
    def test_cpu_uses_deltas_and_total_capacity(self):
        first = dict(total_ticks=100, busy_ticks=10, app_cpu_seconds=1, cores=4)
        second = dict(total_ticks=300, busy_ticks=60, app_cpu_seconds=2, cores=4)
        self.assertEqual(utilization(second, first, 2), (25, 12.5))
        for previous, interval in [(None, 1), (first, 25), (first, 0), (second, 2)]:
            cpu, _ = utilization(second, previous, interval)
            self.assertIsNone(cpu)
        self.assertEqual(utilization(first, second, 2), (None, None))
        self.assertEqual(utilization(dict(second, busy_ticks=999), first, 2)[0], None)

    def test_sensor_and_field_allowlist(self):
        raw = dict(os='Example', cores=10, battery=0, battery_watts=-9.8, temperature=0,
                   thermal=9, sensor_count=123, temperature_source='die', serial='hidden',
                   address='hidden', name='hidden', memory_total=2, memory_used=3)
        probe = Mock(return_value=raw)
        monitor = DeviceMonitor(Path.cwd(), probe=probe)
        self.assertEqual(probe.call_count, 0)
        first = monitor.snapshot()
        self.assertEqual(first, monitor.snapshot())
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(first['battery'], 0)
        self.assertEqual(first['battery_watts'], -9.8)
        self.assertNotIn('hidden', json.dumps(first))
        for key in ('temperature', 'thermal', 'sensor_count', 'memory_used'):
            self.assertNotIn(key, first)
        for sensor in ('die', 'zone'):
            m = DeviceMonitor('.', probe=lambda: dict(raw, temperature=57.4, temperature_source=sensor))
            self.assertEqual(m.snapshot()['temperature'], 57.4)
        self.assertNotIn('temperature', DeviceMonitor('.', probe=lambda: dict(
            raw, temperature=51, temperature_source='other')).snapshot())

    def test_mac_optional_probe_retry_disables_unavailable_sensor(self):
        probe = MacProbe(None)
        ok = subprocess.CompletedProcess([], 0, b'{"cores":4}')
        with patch('device.subprocess.run', side_effect=[subprocess.TimeoutExpired('probe', 3), ok, ok]) as run:
            self.assertEqual(probe(), {'cores': 4})
            self.assertTrue(probe.no_hid)
            self.assertEqual(probe(), {'cores': 4})
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args.kwargs['env']['FLOW_LEDGER_NO_HID'], '1')

    def test_windows_x64_structs_and_signed_power(self):
        for cls, expected in [(win.Power, 12), (win.Battery, 32), (win.Memory, 64),
                              (win.ProcessMemory, 72), (win.CounterItem, 24)]:
            self.assertEqual(ctypes.sizeof(cls), expected)
        self.assertEqual(win.Battery.rate.offset, 16)
        self.assertEqual(win.Battery(rate=0xffffd8f0).rate, -10000)
        self.assertEqual(win.ProcessMemory.working_set.offset, 16)

    def test_zone_kelvin_conversion_and_invalid_counter(self):
        pdh = Mock()
        pdh.PdhOpenQueryW.return_value = pdh.PdhAddEnglishCounterW.return_value = 0
        pdh.PdhCollectQueryData.return_value = 0

        def read(counter, flags, size, count, buffer):
            size._obj.value = 3 * ctypes.sizeof(win.CounterItem)
            if buffer is not None:
                count._obj.value = 3
                items = (win.CounterItem * 3).from_buffer(buffer)
                items[0].counter = win.CounterValue(0, 302)
                items[1].counter = win.CounterValue(1, 320)
                items[2].counter = win.CounterValue(2, 355)
            return 0

        pdh.PdhGetFormattedCounterArrayW.side_effect = read
        with patch.object(ctypes, 'WinDLL', create=True, return_value=pdh):
            result = win.thermal_zones()
            self.assertEqual(result['sensor_count'], 2)
            self.assertAlmostEqual(result['temperature'], 46.85)
            pdh.PdhCollectQueryData.return_value = 1
            self.assertEqual(win.thermal_zones(), {})
        self.assertEqual(pdh.PdhCloseQuery.call_count, 2)

    def test_http_is_opt_in_and_sensor_failure_does_not_affect_traffic(self):
        meter = Meter(':memory:')
        self.addCleanup(meter.db.close)
        monitor = Mock(side_effect=[{'cpu_name': 'Example', 'cores': 2}, OSError()])
        meter.device.snapshot = monitor
        http = LocalHTTPServer(('127.0.0.1', 0), handler_for(meter))
        thr = threading.Thread(target=http.serve_forever, daemon=True)
        thr.start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        url = f'http://127.0.0.1:{http.server_port}'
        for suffix in ('/', '/device.js', '/device.css', '/api/overview', '/api/stats', '/api/tray'):
            with urlopen(url + suffix) as response:
                self.assertEqual(response.status, 200)
                self.assertNotIn(b'"cpu_name"', response.read())
        hdr = {'X-Flow-Ledger': 'device'}
        for bad in ({}, dict(hdr, **{'Sec-Fetch-Site': 'cross-site'})):
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(url+'/api/device', headers=bad))
            self.assertEqual(caught.exception.code, 403)
        monitor.assert_not_called()
        before = meter.db.total_changes
        with urlopen(Request(url+'/api/device', headers=hdr)) as response:
            self.assertEqual(json.load(response)['cores'], 2)
        with self.assertRaises(HTTPError) as caught:
            urlopen(Request(url+'/api/device', headers=hdr))
        self.assertEqual(caught.exception.code, 503)
        self.assertEqual(before, meter.db.total_changes)
        with urlopen(url + '/api/tray') as response:
            self.assertEqual(response.status, 200)
