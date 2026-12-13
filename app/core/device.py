"""On-demand computer status. No database, identifiers, or polling thread."""
import json
import math
from pathlib import Path
import os
import shutil
import subprocess
import sys
import threading
import time


class MacProbe:
    def __init__(self, parent_pid, binary=None):
        self.command = [str(binary or Path(__file__).with_name('DeviceProbe')), str(parent_pid or 0)]
        self.no_hid = False

    def __call__(self):
        # Sensor APIs vary with the hardware and OS. Isolate the optional
        # lookup from the collector and disable it after a probe failure.
        for _ in range(2):
            env = dict(os.environ)
            if self.no_hid:
                env['FLOW_LEDGER_NO_HID'] = '1'
            try:
                data = subprocess.run(self.command, capture_output=True, timeout=3,
                                      check=True, env=env)
                return json.loads(data.stdout)
            except (subprocess.SubprocessError, ValueError):
                if self.no_hid:
                    raise
                self.no_hid = True


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def utilization(sample, previous, elapsed):
    """Return percentages of total capacity. A lone observation has no rate."""
    system = application = None
    if previous and 0.5 <= elapsed <= 15:
        if all(number(row.get(key)) for row in [previous, sample]
               for key in ('busy_ticks', 'total_ticks')):
            total = sample['total_ticks'] - previous['total_ticks']
            busy = sample['busy_ticks'] - previous['busy_ticks']
            if total > 0 and 0 <= busy <= total:
                system = round(100 * busy / total, 1)
        if (number(sample.get('cores')) and sample['cores'] > 0 and
                all(number(row.get('app_cpu_seconds')) for row in [sample, previous])):
            used = sample['app_cpu_seconds'] - previous['app_cpu_seconds']
            percentage = 100 * used / (elapsed * sample['cores'])
            if 0 <= percentage <= 101:
                application = round(min(100, percentage), 2)
    return system, application


class DeviceMonitor:
    def __init__(self, directory, parent_pid=None, probe=None):
        self._directory = directory
        self._parent = parent_pid
        self._probe = probe
        self._lock = threading.Lock()
        self._last = self._sample = self._result = None

    def _read(self):
        if self._probe is None:
            if sys.platform == 'darwin':
                self._probe = MacProbe(self._parent)
            elif sys.platform == 'win32':
                from windows_device import WindowsProbe
                self._probe = WindowsProbe(self._parent)
            else:
                raise OSError('Unsupported system')
        return self._probe()

    def snapshot(self):
        with self._lock:
            if self._last is not None and time.monotonic() - self._last < 1:
                return self._result
            sample = self._read()
            if not isinstance(sample, dict) or not sample:
                raise ValueError('Empty device sample')
            now = time.monotonic()
            cpu, app_cpu = utilization(sample, self._sample, now - (self._last or 0))
            result = {'cpu': cpu, 'app_cpu': app_cpu, 'sampled_at': int(time.time())}
            for key in ('model', 'os', 'cpu_name'):
                if isinstance(sample.get(key), str):
                    result[key] = sample[key].strip()[:120]
            for key in ('low_power', 'ac', 'charging', 'has_battery'):
                if type(sample.get(key)) is bool:
                    result[key] = sample[key]
            for key in ('cores', 'memory_total', 'memory_used', 'app_memory', 'uptime'):
                if number(sample.get(key)) and sample[key] >= 0:
                    result[key] = int(sample[key])
            if result.get('memory_used', 0) > result.get('memory_total', 0):
                result.pop('memory_used', None)
            if type(sample.get('thermal')) is int and 0 <= sample['thermal'] <= 3:
                result['thermal'] = sample['thermal']
            if number(sample.get('battery')) and 0 <= sample['battery'] <= 100:
                result.update(battery=round(sample['battery']), has_battery=True)
            if number(sample.get('battery_watts')) and abs(sample['battery_watts']) <= 300:
                result['battery_watts'] = round(sample['battery_watts'], 1)
            if (number(sample.get('temperature')) and 0 < sample['temperature'] < 130
                    and sample.get('temperature_source') in ('die', 'zone')):
                result.update(temperature=round(sample['temperature'], 1),
                              temperature_source=sample['temperature_source'])
                if type(sample.get('sensor_count')) is int and sample['sensor_count'] > 0:
                    result['sensor_count'] = sample['sensor_count']
            try:
                disk = shutil.disk_usage(self._directory)
                result.update(disk_free=disk.free, disk_total=disk.total)
            except OSError:
                pass
            self._last, self._sample, self._result = now, sample, result
            return result
