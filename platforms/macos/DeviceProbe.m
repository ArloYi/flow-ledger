// One read-only sample, invoked only while the device page is visible.
// Optional HID calls run outside the recorder. Unsupported sensors are omitted.
#import <Foundation/Foundation.h>
#import <IOKit/IOKitLib.h>
#import <IOKit/ps/IOPowerSources.h>
#import <mach/mach.h>
#import <mach/mach_time.h>
#import <libproc.h>
#import <sys/sysctl.h>
#import <dlfcn.h>

static NSString *systemString(const char *key) {
    char value[256] = {0};
    size_t size = sizeof(value);
    if (sysctlbyname(key, value, &size, NULL, 0) || size >= sizeof(value)) return @"";
    return [NSString stringWithUTF8String:value] ?: @"";
}

static void temperature(NSMutableDictionary *result) {
    CFTypeRef (*create)(CFAllocatorRef) = dlsym(RTLD_DEFAULT, "IOHIDEventSystemClientCreate");
    void (*match)(CFTypeRef, CFDictionaryRef) = dlsym(RTLD_DEFAULT, "IOHIDEventSystemClientSetMatching");
    CFArrayRef (*services)(CFTypeRef) = dlsym(RTLD_DEFAULT, "IOHIDEventSystemClientCopyServices");
    CFTypeRef (*property)(CFTypeRef, CFStringRef) = dlsym(RTLD_DEFAULT, "IOHIDServiceClientCopyProperty");
    CFTypeRef (*event)(CFTypeRef, int, int64_t, int64_t) = dlsym(RTLD_DEFAULT, "IOHIDServiceClientCopyEvent");
    double (*value)(CFTypeRef, int) = dlsym(RTLD_DEFAULT, "IOHIDEventGetFloatValue");
    if (!create || !match || !services || !property || !event || !value) return;
    CFTypeRef client = create(NULL);
    if (!client) return;
    // Apple vendor temperature services only. Never subscribe to input events.
    match(client, (__bridge CFDictionaryRef)@{@"PrimaryUsagePage": @0xff00, @"PrimaryUsage": @5});
    NSArray *list = CFBridgingRelease(services(client));
    double highest = -INFINITY;
    int count = 0;
    for (id entry in list) {
        CFTypeRef service = (__bridge CFTypeRef)entry;
        NSString *name = CFBridgingRelease(property(service, CFSTR("Product")));
        if (![name isKindOfClass:NSString.class]) continue;
        NSString *label = name.lowercaseString;
        if (![label containsString:@"tdie"] && ![label containsString:@"cpu die"] &&
            ![label containsString:@"soc die"] && ![label containsString:@"cpu core"]) continue;
        CFTypeRef sample = event(service, 15, 0, 0);
        if (!sample) continue;
        double celsius = value(sample, 15 << 16);
        CFRelease(sample);
        if (isfinite(celsius) && celsius > 0 && celsius < 130) {
            highest = fmax(highest, celsius);
            count++;
        }
    }
    CFRelease(client);
    if (count) {
        result[@"temperature"] = @(highest);
        result[@"sensor_count"] = @(count);
        result[@"temperature_source"] = @"die";
    }
}

static void power(NSMutableDictionary *result) {
    CFTypeRef source = IOPSCopyPowerSourcesInfo();
    if (!source) return;
    NSArray *list = CFBridgingRelease(IOPSCopyPowerSourcesList(source));
    for (id entry in list) {
        NSDictionary *d = (__bridge NSDictionary *)IOPSGetPowerSourceDescription(source, (__bridge CFTypeRef)entry);
        if (![d[@"Type"] isEqual:@"InternalBattery"]) continue;
        double max = [d[@"Max Capacity"] doubleValue];
        if (max > 0 && d[@"Current Capacity"])
            result[@"battery"] = @([d[@"Current Capacity"] doubleValue] * 100.0 / max);
        result[@"charging"] = @([d[@"Is Charging"] boolValue]);
        result[@"ac"] = @([d[@"Power Source State"] isEqual:@"AC Power"]);
        break;
    }
    CFRelease(source);
    io_service_t battery = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSmartBattery"));
    if (!battery) return;
    NSNumber *mv = CFBridgingRelease(IORegistryEntryCreateCFProperty(battery, CFSTR("Voltage"), NULL, 0));
    NSNumber *ma = CFBridgingRelease(IORegistryEntryCreateCFProperty(battery, CFSTR("Amperage"), NULL, 0));
    IOObjectRelease(battery);
    if ([mv isKindOfClass:NSNumber.class] && [ma isKindOfClass:NSNumber.class] &&
        mv.doubleValue > 0 && mv.doubleValue < 30000 && llabs((long long)ma.intValue) < 30000) {
        double watts = mv.doubleValue * ma.intValue / 1e6;
        if (isfinite(watts) && fabs(watts) <= 300) result[@"battery_watts"] = @(watts);
    }
}

static void processUsage(NSMutableDictionary *result, pid_t collector, pid_t shell) {
    struct rusage_info_v2 a = {0}, b = {0};
    if (proc_pid_rusage(collector, RUSAGE_INFO_V2, (rusage_info_t *)&a)) return;
    if (shell > 1 && proc_pid_rusage(shell, RUSAGE_INFO_V2, (rusage_info_t *)&b)) return;
    mach_timebase_info_data_t tb;
    if (mach_timebase_info(&tb) != KERN_SUCCESS) return;
    uint64_t ticks = a.ri_user_time + a.ri_system_time + a.ri_child_user_time +
        a.ri_child_system_time + b.ri_user_time + b.ri_system_time;
    result[@"app_cpu_seconds"] = @((double)ticks * tb.numer / tb.denom / 1e9);
    result[@"app_memory"] = @(a.ri_phys_footprint + b.ri_phys_footprint);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSProcessInfo *info = NSProcessInfo.processInfo;
        NSOperatingSystemVersion version = info.operatingSystemVersion;
        NSMutableDictionary *result = [@{
            @"os": [NSString stringWithFormat:@"macOS %ld.%ld.%ld", (long)version.majorVersion,
                    (long)version.minorVersion, (long)version.patchVersion],
            @"cpu_name": systemString("machdep.cpu.brand_string"), @"model": systemString("hw.model"),
            @"cores": @(info.processorCount), @"memory_total": @(info.physicalMemory),
            @"thermal": @(info.thermalState), @"low_power": @(info.lowPowerModeEnabled),
            @"uptime": @(info.systemUptime)
        } mutableCopy];
        mach_port_t host = mach_host_self();
        host_cpu_load_info_data_t cpu;
        mach_msg_type_number_t size = HOST_CPU_LOAD_INFO_COUNT;
        if (host_statistics(host, HOST_CPU_LOAD_INFO, (host_info_t)&cpu, &size) == KERN_SUCCESS) {
            uint64_t busy = (uint64_t)cpu.cpu_ticks[CPU_STATE_USER] +
                cpu.cpu_ticks[CPU_STATE_SYSTEM] + cpu.cpu_ticks[CPU_STATE_NICE];
            result[@"busy_ticks"] = @(busy);
            result[@"total_ticks"] = @(busy + cpu.cpu_ticks[CPU_STATE_IDLE]);
        }
        vm_statistics64_data_t vm;
        size = HOST_VM_INFO64_COUNT;
        if (host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&vm, &size) == KERN_SUCCESS) {
            uint64_t pages = (uint64_t)vm.active_count + vm.wire_count + vm.compressor_page_count;
            result[@"memory_used"] = @(pages * vm_kernel_page_size);
        }
        mach_port_deallocate(mach_task_self(), host);
        processUsage(result, getppid(), argc == 2 ? atoi(argv[1]) : 0);
        power(result);
        if (!getenv("FLOW_LEDGER_NO_HID")) temperature(result);
        NSData *data = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
        if (!data) return 1;
        fwrite(data.bytes, 1, data.length, stdout);
    }
    return 0;
}
