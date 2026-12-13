"""Local, read-only Windows x64 counters. No driver, WMI scripts or elevation."""
import ctypes as C
import os
import sys
import time

U32 = C.c_uint32
U64 = C.c_uint64
Handle = C.c_void_p


class Memory(C.Structure):
    _fields_ = [('size', U32), ('load', U32)] + [
        (name, U64) for name in ('total', 'free', 'page', 'page_free', 'virtual',
                                 'virtual_free', 'extended_free')]


class ProcessMemory(C.Structure):
    _fields_ = [('size', U32), ('faults', U32)] + [
        (name, C.c_size_t) for name in ('peak', 'working_set', 'peak_paged', 'paged',
                                        'peak_nonpaged', 'nonpaged', 'page', 'peak_page')]


class Power(C.Structure):
    _fields_ = [('ac', C.c_ubyte), ('flags', C.c_ubyte), ('percent', C.c_ubyte),
                ('saver', C.c_ubyte), ('remaining', U32), ('full', U32)]


class Battery(C.Structure):
    _fields_ = [('ac', C.c_ubyte), ('present', C.c_ubyte), ('charging', C.c_ubyte),
                ('discharging', C.c_ubyte), ('reserved', U32), ('maximum', U32),
                ('remaining', U32), ('rate', C.c_int32), ('estimated', U32),
                ('alert1', U32), ('alert2', U32)]


class CounterValue(C.Structure):
    _fields_ = [('status', U32), ('value', C.c_double)]


class CounterItem(C.Structure):
    _fields_ = [('name', Handle), ('counter', CounterValue)]


def thermal_zones():
    """The Windows performance counter reports whole Kelvin, not CPU die °C."""
    pdh = C.WinDLL('pdh')
    query, counter = Handle(), Handle()
    if pdh.PdhOpenQueryW(None, 0, C.byref(query)):
        return {}
    try:
        path = r'\Thermal Zone Information(*)\Temperature'
        if pdh.PdhAddEnglishCounterW(query, path, 0, C.byref(counter)):
            return {}
        if pdh.PdhCollectQueryData(query):
            return {}
        read = pdh.PdhGetFormattedCounterArrayW
        size, count = U32(), U32()
        flags = 0x200 | 0x8000  # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        read(counter, flags, C.byref(size), C.byref(count), None)
        if not 0 < size.value <= 1024 * 1024:
            return {}
        buffer = C.create_string_buffer(size.value)
        if read(counter, flags, C.byref(size), C.byref(count), buffer):
            return {}
        if not 0 < count.value <= C.sizeof(buffer) // C.sizeof(CounterItem):
            return {}
        items = (CounterItem * count.value).from_buffer(buffer)
        values = [item.counter.value - 273.15 for item in items
                  if item.counter.status in (0, 1) and 273.15 < item.counter.value < 403.15]
        if values:
            return dict(temperature=max(values), temperature_source='zone', sensor_count=len(values))
        return {}
    finally:
        pdh.PdhCloseQuery(query)


def process_usage(kernel, pid):
    # Query information and read the working-set counter for our two processes.
    handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        return None
    try:
        handle = Handle(handle)
        created, ended, system, user = U64(), U64(), U64(), U64()
        memory = ProcessMemory()
        memory.size = C.sizeof(memory)
        if (kernel.GetProcessTimes(handle, C.byref(created), C.byref(ended),
                                   C.byref(system), C.byref(user))
                and kernel.K32GetProcessMemoryInfo(handle, C.byref(memory), memory.size)):
            return (system.value + user.value) / 10_000_000, memory.working_set
        return None
    finally:
        kernel.CloseHandle(handle)


def power(kernel, result):
    p = Power()
    if not kernel.GetSystemPowerStatus(C.byref(p)):
        return
    if p.ac != 255:
        result['ac'] = bool(p.ac)
    result['low_power'] = bool(p.saver)
    if p.flags != 255:
        result['has_battery'] = not bool(p.flags & 128)
        result['charging'] = bool(p.flags & 8)
    if p.percent <= 100 and result.get('has_battery', True):
        result['battery'] = p.percent
    if not result.get('has_battery'):
        return
    battery = Battery()
    # SystemBatteryState = 5. Rate is a signed LONG, in milliwatts.
    status = C.WinDLL('powrprof').CallNtPowerInformation(
        5, None, 0, C.byref(battery), C.sizeof(battery))
    if status == 0 and battery.present and 0 < abs(battery.rate) <= 300_000:
        if (battery.charging and battery.rate > 0) or (battery.discharging and battery.rate < 0):
            result['battery_watts'] = battery.rate / 1000


class WindowsProbe:
    def __init__(self, parent):
        import winreg
        self.kernel = C.WinDLL('kernel32')
        self.kernel.GetTickCount64.restype = U64
        self.kernel.OpenProcess.restype = Handle
        self.parent = parent
        self.sensor = {}
        self.next_sensor = 0
        build = sys.getwindowsversion().build
        self.hardware = dict(os=f'Windows {"11" if build >= 22000 else "10"} · {build}',
                             cores=os.cpu_count() or 1)
        try:
            path = r'HARDWARE\DESCRIPTION\System\CentralProcessor\0'
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                self.hardware['cpu_name'] = winreg.QueryValueEx(key, 'ProcessorNameString')[0]
        except OSError:
            pass

    def __call__(self):
        k = self.kernel
        result = dict(self.hardware, uptime=k.GetTickCount64() / 1000)
        idle, kernel, user = U64(), U64(), U64()
        # GetSystemTimes returns only the primary group on >64 logical CPUs.
        if result['cores'] <= 64 and k.GetSystemTimes(C.byref(idle), C.byref(kernel), C.byref(user)):
            total = kernel.value + user.value
            result.update(total_ticks=total, busy_ticks=total - idle.value)
        memory = Memory()
        memory.size = C.sizeof(memory)
        if k.GlobalMemoryStatusEx(C.byref(memory)):
            result.update(memory_total=memory.total, memory_used=memory.total - memory.free)
        processes = [process_usage(k, os.getpid())]
        if self.parent:
            processes.append(process_usage(k, self.parent))
        if all(processes):
            result.update(app_cpu_seconds=sum(row[0] for row in processes),
                          app_memory=sum(row[1] for row in processes))
        try:
            power(k, result)
        except (OSError, AttributeError):
            pass
        if time.monotonic() >= self.next_sensor:
            self.next_sensor = time.monotonic() + 15
            try:
                self.sensor = thermal_zones()
            except (OSError, AttributeError, ValueError):
                self.sensor = {}
        result.update(self.sensor)
        return result
