"""Read-only display facts for the environment check (Windows DisplayConfig); never changes any setting."""
import ctypes
from ctypes import wintypes

QDC_ONLY_ACTIVE_PATHS = 2
GET_SOURCE_NAME = 1
GET_ADVANCED_COLOR_INFO = 9


class LUID(ctypes.Structure):
    _fields_ = [('LowPart', wintypes.DWORD), ('HighPart', wintypes.LONG)]


class PathSource(ctypes.Structure):
    _fields_ = [('adapterId', LUID), ('id', ctypes.c_uint32), ('modeInfoIdx', ctypes.c_uint32),
                ('statusFlags', ctypes.c_uint32)]


class PathTarget(ctypes.Structure):
    _fields_ = [('adapterId', LUID), ('id', ctypes.c_uint32), ('modeInfoIdx', ctypes.c_uint32),
                ('outputTechnology', ctypes.c_uint32), ('rotation', ctypes.c_uint32), ('scaling', ctypes.c_uint32),
                ('refreshNumerator', ctypes.c_uint32), ('refreshDenominator', ctypes.c_uint32),
                ('scanLineOrdering', ctypes.c_uint32), ('targetAvailable', wintypes.BOOL),
                ('statusFlags', ctypes.c_uint32)]


class PathInfo(ctypes.Structure):
    _fields_ = [('sourceInfo', PathSource), ('targetInfo', PathTarget), ('flags', ctypes.c_uint32)]


class ModeInfo(ctypes.Structure):
    _fields_ = [('infoType', ctypes.c_uint32), ('id', ctypes.c_uint32), ('adapterId', LUID),
                ('data', ctypes.c_byte * 48)]


class Header(ctypes.Structure):
    _fields_ = [('type', ctypes.c_uint32), ('size', ctypes.c_uint32), ('adapterId', LUID), ('id', ctypes.c_uint32)]


class SourceName(ctypes.Structure):
    _fields_ = [('header', Header), ('viewGdiDeviceName', ctypes.c_wchar * 32)]


class AdvancedColor(ctypes.Structure):
    _fields_ = [('header', Header), ('value', ctypes.c_uint32), ('colorEncoding', ctypes.c_uint32),
                ('bitsPerColorChannel', ctypes.c_uint32)]


class AdvancedColor2(ctypes.Structure):  # Windows 11 24H2+: activeColorMode 0 SDR, 1 WCG, 2 HDR
    _fields_ = [('header', Header), ('value', ctypes.c_uint32), ('colorEncoding', ctypes.c_uint32),
                ('bitsPerColorChannel', ctypes.c_uint32), ('activeColorMode', ctypes.c_uint32)]


GET_ADVANCED_COLOR_INFO_2 = 15


class MonitorInfoEx(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD), ('szDevice', ctypes.c_wchar * 32)]


def window_display(hwnd):
    """GDI device name (e.g. \\\\.\\DISPLAY1) of the monitor showing most of the window."""
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfoEx(cbSize=ctypes.sizeof(MonitorInfoEx))
    if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    return info.szDevice


def hdr_displays():
    """{GDI device name: HDR (advanced colour) on} for active displays; raises OSError when unreadable."""
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    paths, modes = ctypes.c_uint32(), ctypes.c_uint32()
    if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(paths), ctypes.byref(modes)):
        raise OSError('GetDisplayConfigBufferSizes failed')
    path_array, mode_array = (PathInfo * paths.value)(), (ModeInfo * modes.value)()
    if user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(paths), path_array,
                                 ctypes.byref(modes), mode_array, None):
        raise OSError('QueryDisplayConfig failed')
    result = {}
    for path in path_array[:paths.value]:
        name = SourceName()
        name.header = Header(GET_SOURCE_NAME, ctypes.sizeof(SourceName), path.sourceInfo.adapterId, path.sourceInfo.id)
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(name)):
            continue
        target = path.targetInfo
        mode = AdvancedColor2()
        mode.header = Header(GET_ADVANCED_COLOR_INFO_2, ctypes.sizeof(AdvancedColor2), target.adapterId, target.id)
        if not user32.DisplayConfigGetDeviceInfo(ctypes.byref(mode)):
            result[name.viewGdiDeviceName] = mode.activeColorMode == 2
            continue
        colour = AdvancedColor()
        colour.header = Header(GET_ADVANCED_COLOR_INFO, ctypes.sizeof(AdvancedColor), target.adapterId, target.id)
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(colour)):
            continue
        # Bit 1 advancedColorEnabled is also set by auto colour management (wide gamut, SDR);
        # bit 2 wideColorEnforced marks that case, so HDR is enabled without it.
        result[name.viewGdiDeviceName] = bool(colour.value & 0b10) and not colour.value & 0b100
    return result


def hdr_state(hwnd):
    """True/False for the game's monitor, None when Windows does not say."""
    try:
        displays = hdr_displays()
        device = window_display(hwnd)
    except (OSError, AttributeError):
        return None
    if device in displays:
        return displays[device]
    return True if any(displays.values()) else (False if displays else None)
