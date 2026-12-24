"""Win32 SendInput keyboard simulator and window helpers.

Uses KEYEVENTF_SCANCODE so games relying on DirectInput / RawInput register
key presses reliably. Stores the exact physical (scancode, extended) tuple
transmitted on press so keys can always be released safely even if the active
keyboard layout changes or the user stops/closes the app.

Safe to import on non-Windows platforms (e.g. Linux/macOS CI); Win32 API calls
raise RuntimeError only if invoked outside Windows.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from typing import Dict, Optional, Set, Tuple

IS_WINDOWS = sys.platform == "win32" and hasattr(ctypes, "WinDLL")

# Win32 constants
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

MAPVK_VK_TO_VSC = 0
LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800

VK_F6 = 0x75
VK_F7 = 0x76
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79
VK_F11 = 0x7A
VK_F12 = 0x7B

HOTKEY_VKS: Dict[str, int] = {
    "F6": VK_F6,
    "F7": VK_F7,
    "F8": VK_F8,
    "F10": VK_F10,
    "F11": VK_F11,
    "F12": VK_F12,
}

# Window style & DWM constants
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

GA_ROOT = 2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020

DWMWA_USE_IMMUTABLE_DARK_MODE = 20

# Hardware Set-1 scancodes (physical keys, identical across QWERTZ and QWERTY
# for WASD, R, Space, Shift, Ctrl, etc.)
# Value format: (scancode, is_extended)
SCANCODES: Dict[str, Tuple[int, bool]] = {
    "W": (0x11, False),
    "A": (0x1E, False),
    "S": (0x1F, False),
    "D": (0x20, False),
    "SPACE": (0x39, False),
    "R": (0x13, False),
    "E": (0x12, False),
    "Q": (0x10, False),
    "F": (0x21, False),
    "C": (0x2E, False),
    "G": (0x22, False),
    "T": (0x14, False),
    "V": (0x2F, False),
    "X": (0x2D, False),
    "Z": (0x2C, False),
    "Y": (0x15, False),
    "B": (0x30, False),
    "H": (0x23, False),
    "I": (0x17, False),
    "J": (0x24, False),
    "K": (0x25, False),
    "L": (0x26, False),
    "M": (0x32, False),
    "N": (0x31, False),
    "O": (0x18, False),
    "P": (0x19, False),
    "U": (0x16, False),
    "SHIFT": (0x2A, False),
    "CTRL": (0x1D, False),
    "TAB": (0x0F, False),
    "0": (0x0B, False),
    "1": (0x02, False),
    "2": (0x03, False),
    "3": (0x04, False),
    "4": (0x05, False),
    "5": (0x06, False),
    "6": (0x07, False),
    "7": (0x08, False),
    "8": (0x09, False),
    "9": (0x0A, False),
    "UP": (0x48, True),
    "DOWN": (0x50, True),
    "LEFT": (0x4B, True),
    "RIGHT": (0x4D, True),
}

KEY_LABELS: Dict[str, str] = {
    "SPACE": "Leertaste",
}

if IS_WINDOWS:
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_union",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_union", _INPUTUNION),
        ]

    HWND_TOPMOST = wintypes.HWND(-1)

    user32 = ctypes.WinDLL(
        "user32",
        use_last_error=True,
        winmode=LOAD_LIBRARY_SEARCH_SYSTEM32,
    )
    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = (
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    )
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetProcessDPIAware.argtypes = ()
    user32.SetProcessDPIAware.restype = wintypes.BOOL

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        _get_window_long = user32.GetWindowLongPtrW
        _set_window_long = user32.SetWindowLongPtrW
        _get_window_long.restype = ctypes.c_longlong
        _set_window_long.restype = ctypes.c_longlong
        _set_window_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_longlong)
    else:
        _get_window_long = user32.GetWindowLongW
        _set_window_long = user32.SetWindowLongW
        _get_window_long.restype = ctypes.c_long
        _set_window_long.restype = ctypes.c_long
        _set_window_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
    _get_window_long.argtypes = (wintypes.HWND, ctypes.c_int)
else:  # pragma: no cover - non-Windows fallback for CI/tests
    user32 = None  # type: ignore[assignment]
    INPUT = None  # type: ignore[assignment]
    KEYBDINPUT = None  # type: ignore[assignment]
    HWND_TOPMOST = None  # type: ignore[assignment]
    _get_window_long = None  # type: ignore[assignment]
    _set_window_long = None  # type: ignore[assignment]


def _require_windows() -> None:
    if not IS_WINDOWS or user32 is None:
        raise RuntimeError("Win32 input simulation is only supported on Windows.")


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so Tkinter renders crisply on Windows."""
    if not IS_WINDOWS or user32 is None:
        return
    try:
        shcore = ctypes.WinDLL(
            "shcore",
            use_last_error=True,
            winmode=LOAD_LIBRARY_SEARCH_SYSTEM32,
        )
        shcore.SetProcessDpiAwareness.argtypes = (ctypes.c_int,)
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except OSError:
        pass
    try:
        user32.SetProcessDPIAware()
    except OSError:
        pass


def get_root_hwnd(widget_id: int) -> int:
    if not IS_WINDOWS or user32 is None:
        return int(widget_id)
    try:
        from ctypes import wintypes as _wt

        root_hwnd = user32.GetAncestor(_wt.HWND(widget_id), GA_ROOT)
        return int(root_hwnd) if root_hwnd else int(widget_id)
    except (OSError, ValueError):
        return int(widget_id)


def set_dark_titlebar(widget_id: int) -> None:
    """Request Windows 10/11 native dark title bar for a Tkinter window."""
    if not IS_WINDOWS:
        return
    try:
        from ctypes import wintypes as _wt

        hwnd = get_root_hwnd(widget_id)
        dwmapi = ctypes.WinDLL(
            "dwmapi",
            use_last_error=True,
            winmode=LOAD_LIBRARY_SEARCH_SYSTEM32,
        )
        dwmapi.DwmSetWindowAttribute.argtypes = (
            _wt.HWND,
            _wt.DWORD,
            ctypes.c_void_p,
            _wt.DWORD,
        )
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        value = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            _wt.HWND(hwnd),
            _wt.DWORD(DWMWA_USE_IMMUTABLE_DARK_MODE),
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
    except OSError:
        pass


def make_overlay_clickthrough(widget_id: int) -> bool:
    """Make an overlay window click-through, hidden from Alt+Tab, and non-activating."""
    if not IS_WINDOWS or user32 is None or _get_window_long is None or _set_window_long is None:
        return False
    try:
        from ctypes import wintypes as _wt

        hwnd = get_root_hwnd(widget_id)
        h = _wt.HWND(hwnd)
        ctypes.set_last_error(0)
        style = _get_window_long(h, GWL_EXSTYLE)
        if style == 0 and ctypes.get_last_error() != 0:
            return False

        new_style = (
            style
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_TOOLWINDOW
            | WS_EX_NOACTIVATE
        )
        ctypes.set_last_error(0)
        prev = _set_window_long(h, GWL_EXSTYLE, new_style)
        if prev == 0 and ctypes.get_last_error() != 0:
            return False

        ok = user32.SetWindowPos(
            h,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return bool(ok)
    except OSError:
        return False


def keep_overlay_topmost(widget_id: int) -> bool:
    """Raise overlay above borderless/windowed apps without stealing keyboard focus."""
    if not IS_WINDOWS or user32 is None:
        return False
    try:
        from ctypes import wintypes as _wt

        hwnd = get_root_hwnd(widget_id)
        return bool(
            user32.SetWindowPos(
                _wt.HWND(hwnd),
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        )
    except OSError:
        return False


def is_running_as_admin() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        shell32 = ctypes.WinDLL(
            "shell32",
            use_last_error=True,
            winmode=LOAD_LIBRARY_SEARCH_SYSTEM32,
        )
        shell32.IsUserAnAdmin.argtypes = ()
        shell32.IsUserAnAdmin.restype = ctypes.c_int
        return bool(shell32.IsUserAnAdmin())
    except OSError:
        return False


def normalize_key_name(key: str) -> str:
    if key == " ":
        return "SPACE"
    stripped = key.strip()
    if stripped == "ß":
        return "ß"
    name = stripped.upper()
    if name in ("LEERTASTE", "SPACEBAR"):
        return "SPACE"
    if name in ("STRG", "LCTRL"):
        return "CTRL"
    if name == "LSHIFT":
        return "SHIFT"
    return name


def display_key_name(key: str) -> str:
    norm = normalize_key_name(key)
    return KEY_LABELS.get(norm, norm)


def resolve_scancode(key: str) -> Optional[Tuple[int, bool]]:
    norm = normalize_key_name(key)
    if norm in SCANCODES:
        return SCANCODES[norm]
    if len(norm) == 1:
        cp = ord(norm)
        # Reject control characters and non-BMP characters (e.g. emojis) that
        # cannot be converted to a single UTF-16 wchar_t for VkKeyScanW.
        if cp < 0x20 or cp == 0x7F or cp > 0xFFFF:
            return None
        if not IS_WINDOWS or user32 is None:
            return None
        vk_result = user32.VkKeyScanW(norm)
        if vk_result == -1:
            return None
        # Reject keys requiring Shift/Ctrl/Alt modifiers because SendInput here
        # sends bare scancodes without synthesizing modifier keys.
        shift_state = (vk_result >> 8) & 0xFF
        if shift_state != 0:
            return None
        vk = vk_result & 0xFF
        sc = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
        if sc:
            return (int(sc), False)
    return None


def is_key_currently_down(vk: int) -> bool:
    if not IS_WINDOWS or user32 is None:
        return False
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


class KeySender:
    """Thread-safe hardware-scancode key sender with stuck-key protection."""

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._lock = threading.Lock()
        # Map normalized key name -> exact (scancode, extended) sent on press
        self._held_by_name: Dict[str, Tuple[int, bool]] = {}
        # Physical refcount keyed by (scancode, extended)
        self._held_counts: Dict[Tuple[int, bool], int] = {}
        self.last_error: int = 0

    def _send_scancode(self, scancode: int, extended: bool, key_up: bool) -> bool:
        if self.dry_run:
            self.last_error = 0
            return True
        _require_windows()
        flags = KEYEVENTF_SCANCODE
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY
        if key_up:
            flags |= KEYEVENTF_KEYUP

        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = KEYBDINPUT(
            wVk=0,
            wScan=scancode,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        ctypes.set_last_error(0)
        sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if sent != 1:
            self.last_error = ctypes.get_last_error()
            return False
        self.last_error = 0
        return True

    def press(self, key: str) -> bool:
        norm = normalize_key_name(key)
        resolved = resolve_scancode(norm)
        if resolved is None:
            return False
        scancode, extended = resolved
        phys = (scancode, extended)
        with self._lock:
            # Already pressed under this exact logical name: keep single hold
            if norm in self._held_by_name:
                return True
            ok = self._send_scancode(scancode, extended, key_up=False)
            if ok:
                self._held_by_name[norm] = phys
                self._held_counts[phys] = self._held_counts.get(phys, 0) + 1
            return ok

    def release(self, key: str) -> bool:
        norm = normalize_key_name(key)
        with self._lock:
            phys = self._held_by_name.pop(norm, None)
            if phys is None:
                resolved = resolve_scancode(norm)
                if resolved is None:
                    return False
                scancode, extended = resolved
                return self._send_scancode(scancode, extended, key_up=True)

            remaining = self._held_counts.get(phys, 1) - 1
            if remaining <= 0:
                self._held_counts.pop(phys, None)
                return self._send_scancode(phys[0], phys[1], key_up=True)
            self._held_counts[phys] = remaining
            return True

    def release_all(self) -> None:
        with self._lock:
            phys_keys = list(self._held_counts.keys())
            self._held_by_name.clear()
            self._held_counts.clear()
            for scancode, extended in phys_keys:
                self._send_scancode(scancode, extended, key_up=True)

    @property
    def held_keys(self) -> Set[str]:
        with self._lock:
            return set(self._held_by_name.keys())
