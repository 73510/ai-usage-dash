"""Apple Silicon temperature sensors through IOKit's HID event system.

This is the interface that needs no administrator rights (powermetrics does). It is
undocumented, so every step may yield nothing; callers then hide the figure.
"""
import ctypes as C
import sys

UTF8 = 0x08000100
SINT32 = 3
TEMPERATURE = 15                    # kIOHIDEventTypeTemperature
VENDOR_PAGE, SENSOR_USAGE = 0xff00, 5

_reader = None


class Reader:
    def __init__(self):
        root = '/System/Library/Frameworks/'
        io = C.CDLL(root + 'IOKit.framework/IOKit')
        cf = C.CDLL(root + 'CoreFoundation.framework/CoreFoundation')
        P = C.c_void_p

        def bind(library, name, result, *arguments):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
            return function
        self.count = bind(cf, 'CFArrayGetCount', C.c_long, P)
        self.at = bind(cf, 'CFArrayGetValueAtIndex', P, P, C.c_long)
        self.text = bind(cf, 'CFStringGetCString', C.c_bool, P, C.c_char_p, C.c_long, C.c_uint32)
        self.release = bind(cf, 'CFRelease', None, P)
        self.property = bind(io, 'IOHIDServiceClientCopyProperty', P, P, P)
        self.event = bind(io, 'IOHIDServiceClientCopyEvent', P, P, C.c_int64, C.c_int32, C.c_int64)
        self.value = bind(io, 'IOHIDEventGetFloatValue', C.c_double, P, C.c_int32)
        string = bind(cf, 'CFStringCreateWithCString', P, P, C.c_char_p, C.c_uint32)
        number = bind(cf, 'CFNumberCreate', P, P, C.c_long, P)
        dictionary = bind(cf, 'CFDictionaryCreate', P, P, C.POINTER(P), C.POINTER(P), C.c_long, P, P)
        create = bind(io, 'IOHIDEventSystemClientCreate', P, P)
        match = bind(io, 'IOHIDEventSystemClientSetMatching', None, P, P)
        services = bind(io, 'IOHIDEventSystemClientCopyServices', P, P)

        keys = (P * 2)(string(None, b'PrimaryUsagePage', UTF8), string(None, b'PrimaryUsage', UTF8))
        values = (P * 2)(*(number(None, SINT32, C.byref(C.c_int32(v))) for v in (VENDOR_PAGE, SENSOR_USAGE)))
        callbacks = [C.addressof(C.c_char.in_dll(cf, name)) for name in
                     ('kCFTypeDictionaryKeyCallBacks', 'kCFTypeDictionaryValueCallBacks')]
        # Client and services stay alive for the process lifetime and are reused.
        self.client = create(None)
        self.services = None
        if self.client:
            match(self.client, dictionary(None, keys, values, 2, *callbacks))
            self.services = services(self.client)
        product = string(None, b'Product', UTF8)
        self.sensors = []
        for index in range(self.count(self.services) if self.services else 0):
            service = self.at(self.services, index)
            name = self.property(service, product)
            if not name: continue
            buffer = C.create_string_buffer(128)
            if self.text(name, buffer, 128, UTF8): self.sensors.append((buffer.value.decode('utf-8', 'replace'), service))
            self.release(name)

    def read(self):
        readings = []
        for name, service in self.sensors:
            event = self.event(service, TEMPERATURE, 0, 0)
            if not event: continue
            readings.append((name, self.value(event, TEMPERATURE << 16)))
            self.release(event)
        return readings


def summarize(readings):
    """Hottest chip die, SSD and battery sensor. Unconnected sensors report about -22."""
    groups = {'chip': [], 'ssd': [], 'battery': []}
    for name, value in readings:
        if not 0 < value < 130: continue
        if 'tdie' in name or 'MTR Temp' in name: groups['chip'].append(value)
        elif name.startswith('NAND'): groups['ssd'].append(value)
        elif 'battery' in name: groups['battery'].append(value)
    return {key: round(max(values), 1) for key, values in groups.items() if values}


def status():
    global _reader
    if sys.platform != 'darwin': return {}
    try:
        if _reader is None: _reader = Reader()
        return summarize(_reader.read())
    except (OSError, AttributeError, ValueError):
        return {}
