"""Finding other windows and typing into them, on X11 and Windows. Uses only what the system already has."""
import ctypes
import ctypes.util
import os
import sys


class DesktopError(Exception):
    pass


def open_desktop():
    """Returns a Desktop, or raises DesktopError where the system does not allow this."""
    if sys.platform == "win32":
        return WinDesktop()
    if os.environ.get("WAYLAND_DISPLAY"):
        raise DesktopError("Wayland does not let programs type into other windows. Use run_command or write_file instead.")
    if sys.platform.startswith("linux") and os.environ.get("DISPLAY"):
        return X11Desktop()
    raise DesktopError("Typing into other windows only works on X11 and Windows.")


# ---------------------------------------------------------------- X11
class _Attrs(ctypes.Structure):
    _fields_ = [("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte), ("base_group", ctypes.c_ushort),
                ("latched_group", ctypes.c_ushort), ("mods", ctypes.c_ubyte), ("base_mods", ctypes.c_ubyte),
                ("latched_mods", ctypes.c_ubyte), ("locked_mods", ctypes.c_ubyte), ("pad", ctypes.c_ubyte * 16)]


class _Hint(ctypes.Structure):
    _fields_ = [("name", ctypes.c_void_p), ("cls", ctypes.c_void_p)]


class _Message(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
                ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong), ("format", ctypes.c_int), ("data", ctypes.c_long * 5),
                ("pad", ctypes.c_long * 24)]


_quiet = None                                       # keeps the error callback alive


class X11Desktop:
    def __init__(self):
        global _quiet
        try:
            x = self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            self.t = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        except OSError as e:
            raise DesktopError(f"Missing X11 library: {e}") from None
        p, w, i, u = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
        ptr = ctypes.POINTER
        for name, res, args in (
                ("XOpenDisplay", p, [ctypes.c_char_p]), ("XCloseDisplay", i, [p]), ("XDefaultRootWindow", w, [p]),
                ("XInternAtom", w, [p, ctypes.c_char_p, i]), ("XFree", i, [p]), ("XSync", i, [p, i]), ("XFlush", i, [p]),
                ("XGetWindowProperty", i, [p, w, w, ctypes.c_long, ctypes.c_long, i, w, ptr(w), ptr(i), ptr(w), ptr(w), ptr(p)]),
                ("XGetGeometry", i, [p, w, ptr(w), ptr(i), ptr(i), ptr(u), ptr(u), ptr(u), ptr(u)]),
                ("XTranslateCoordinates", i, [p, w, w, i, i, ptr(i), ptr(i), ptr(w)]), ("XGetClassHint", i, [p, w, ptr(_Hint)]),
                ("XSendEvent", i, [p, w, i, ctypes.c_long, ptr(_Message)]), ("XRaiseWindow", i, [p, w]),
                ("XWarpPointer", i, [p, w, w, i, i, u, u, i, i]), ("XkbGetState", i, [p, u, ptr(_Attrs)]),
                ("XkbKeycodeToKeysym", w, [p, u, i, i]), ("XChangeKeyboardMapping", i, [p, i, i, ptr(w), i]),
                ("XDisplayKeycodes", i, [p, ptr(i), ptr(i)])):
            f = getattr(x, name)
            f.restype, f.argtypes = res, args
        self.t.XTestFakeKeyEvent.argtypes = [p, u, i, w]
        if _quiet is None:                          # Xlib's own handler would end the whole program
            _quiet = ctypes.CFUNCTYPE(i, p, p)(lambda d, e: 0)
            x.XSetErrorHandler.argtypes = [p]
            x.XSetErrorHandler(ctypes.cast(_quiet, p))
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise DesktopError("Cannot connect to the X server.")
        self.root = x.XDefaultRootWindow(self.d)
        self.keys, self.spare = {}, []

    def close(self):
        if self.d:
            self.release()
            self.x.XCloseDisplay(self.d)
            self.d = None

    def _atom(self, name):
        return self.x.XInternAtom(self.d, name.encode(), 0)

    def _prop(self, win, name):
        kind, fmt, n, left, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        if self.x.XGetWindowProperty(self.d, win, self._atom(name), 0, 4096, 0, 0, ctypes.byref(kind), ctypes.byref(fmt),
                                     ctypes.byref(n), ctypes.byref(left), ctypes.byref(data)) or not data:
            return None
        try:
            if fmt.value == 32:
                return list((ctypes.c_ulong * n.value).from_address(data.value))
            return ctypes.string_at(data, n.value)
        finally:
            self.x.XFree(data)

    def active(self):
        got = self._prop(self.root, "_NET_ACTIVE_WINDOW")
        return got[0] if got else 0

    def windows(self):
        return self._prop(self.root, "_NET_CLIENT_LIST") or []

    def describe(self, win):
        """(class name, title)"""
        hint, cls = _Hint(), ""
        if self.x.XGetClassHint(self.d, win, ctypes.byref(hint)):
            cls = ctypes.string_at(hint.cls).decode("utf-8", "replace") if hint.cls else ""
            for h in (hint.name, hint.cls):
                if h:
                    self.x.XFree(h)
        title = self._prop(win, "_NET_WM_NAME") or self._prop(win, "WM_NAME") or b""
        return cls or "window", title.decode("utf-8", "replace") if isinstance(title, bytes) else ""

    def rect(self, win):
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        x, y, ax, ay = (ctypes.c_int() for _ in range(4))
        w, h, b, depth = (ctypes.c_uint() for _ in range(4))
        if not self.x.XGetGeometry(self.d, win, *map(ctypes.byref, (root, x, y, w, h, b, depth))):
            raise DesktopError("That window is gone.")
        self.x.XTranslateCoordinates(self.d, win, self.root, 0, 0, ctypes.byref(ax), ctypes.byref(ay), ctypes.byref(child))
        return ax.value, ay.value, w.value, h.value

    def focus(self, win):
        """Polite request. Some window managers ignore it, see point_at()."""
        m = _Message(type=33, window=win, message_type=self._atom("_NET_ACTIVE_WINDOW"), format=32)
        m.data[0] = 2
        self.x.XSendEvent(self.d, self.root, 0, (1 << 19) | (1 << 20), ctypes.byref(m))
        self.x.XSync(self.d, 0)

    def point_at(self, win):
        """Focus by moving the mouse there, for window managers such as dwm where focus follows the mouse."""
        _, _, w, h = self.rect(win)
        self.x.XWarpPointer(self.d, 0, win, 0, 0, 0, 0, w // 2, h // 2)
        self.x.XSync(self.d, 0)

    @staticmethod
    def _sym(ch):
        o = ord(ch)
        return 0xFF0D if ch == "\n" else o if 0x20 <= o <= 0x7E or 0xA0 <= o <= 0xFF else 0x01000000 + o

    def _state(self):
        s = _Attrs()
        self.x.XkbGetState(self.d, 0x100, ctypes.byref(s))
        return s

    def prepare(self, text):
        """Learn where each character is on the current layout, and lend spare keys to those that are not on it."""
        group, lo, hi = self._state().group, ctypes.c_int(), ctypes.c_int()
        self.x.XDisplayKeycodes(self.d, ctypes.byref(lo), ctypes.byref(hi))
        self.keys, free = {}, []
        for code in range(lo.value, hi.value + 1):
            syms = [self.x.XkbKeycodeToKeysym(self.d, code, group, level) for level in (0, 1)]
            if not any(syms) and not self.x.XkbKeycodeToKeysym(self.d, code, 0, 0):
                free.append(code)
            for level, sym in enumerate(syms):
                if sym:
                    self.keys.setdefault(sym, (code, level))
        missing = sorted({self._sym(c) for c in text} - set(self.keys))
        if len(missing) > len(free):
            raise DesktopError("That text has too many characters which are not on the current keyboard layout.")
        for sym, code in zip(missing, reversed(free)):
            self._remap(code, sym)
            self.spare.append(code)
            self.keys[sym] = (code, 0)
        self.shift = self.keys.get(0xFFE1, (50, 0))[0]
        self.x.XSync(self.d, 0)
        return bool(missing)                        # True: give programs a moment to notice

    def _remap(self, code, sym):
        self.x.XChangeKeyboardMapping(self.d, code, 4, (ctypes.c_ulong * 4)(sym, sym, sym, sym), 1)

    def release(self):
        for code in self.spare:
            self._remap(code, 0)
        self.spare = []
        self.x.XSync(self.d, 0)

    def keys_held(self):
        s = self._state()
        return bool((s.base_mods | s.latched_mods) & ~2)

    def type(self, ch):
        sym = self._sym(ch)
        code, shift = self.keys[sym]
        if self._state().locked_mods & 2 and ch.isalpha() and code not in self.spare:
            shift = not shift                       # caps lock is on
        for key, down in ([(self.shift, 1)] if shift else []) + [(code, 1), (code, 0)] + ([(self.shift, 0)] if shift else []):
            self.t.XTestFakeKeyEvent(self.d, key, down, 0)
        self.x.XSync(self.d, 0)


# ---------------------------------------------------------------- Windows
class WinDesktop:
    def __init__(self):
        from ctypes import wintypes as wt
        self.u, self.wt = ctypes.WinDLL("user32", use_last_error=True), wt
        self.u.GetForegroundWindow.restype = wt.HWND
        for name in ("SetForegroundWindow", "IsWindowVisible", "GetWindowTextLengthW"):
            getattr(self.u, name).argtypes = [wt.HWND]
        self.u.GetWindowTextW.argtypes = self.u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        self.u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        self.u.GetAsyncKeyState.restype = ctypes.c_short
        size = ctypes.c_size_t                      # ULONG_PTR

        class Key(ctypes.Structure):
            _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", size)]

        class Mouse(ctypes.Structure):              # only here to give the union its true size
            _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", size)]

        class Either(ctypes.Union):
            _fields_ = [("ki", Key), ("mi", Mouse)]

        class Input(ctypes.Structure):
            _fields_ = [("type", wt.DWORD), ("u", Either)]
        self.Key, self.Either, self.Input = Key, Either, Input
        self.u.SendInput.argtypes = [wt.UINT, ctypes.POINTER(Input), ctypes.c_int]

    def close(self):
        pass

    def active(self):
        return self.u.GetForegroundWindow() or 0

    def windows(self):
        found = []
        kind = ctypes.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def each(h, _):
            if self.u.IsWindowVisible(h) and self.u.GetWindowTextLengthW(h):
                found.append(h)
            return True
        self.u.EnumWindows(kind(each), 0)
        return found

    def describe(self, win):
        a, b = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(512)
        self.u.GetClassNameW(win, a, 256)
        self.u.GetWindowTextW(win, b, 512)
        return a.value or "window", b.value

    def rect(self, win):
        r = self.wt.RECT()
        if not self.u.GetWindowRect(win, ctypes.byref(r)):
            raise DesktopError("That window is gone.")
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def focus(self, win):
        self.u.SetForegroundWindow(win)

    point_at = focus

    def prepare(self, text):
        return False

    def release(self):
        pass

    def keys_held(self):
        return any(self.u.GetAsyncKeyState(k) & 0x8000 for k in (0x10, 0x11, 0x12, 0x5B, 0x5C))

    def type(self, ch):
        raw = ch.encode("utf-16-le")
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        pairs = [(0x0D, 0, 0), (0x0D, 0, 2)] if ch == "\n" else [(0, u, 4 | up) for u in units for up in (0, 2)]
        arr = (self.Input * len(pairs))(*[self.Input(1, self.Either(ki=self.Key(vk, sc, fl, 0, 0))) for vk, sc, fl in pairs])
        if self.u.SendInput(len(arr), arr, ctypes.sizeof(self.Input)) != len(arr):
            raise DesktopError("Windows blocked the typing. Is that window running as administrator?")


def usable(window_id, desk):
    try:
        _, _, w, h = desk.rect(window_id)
        return w > 40 and h > 20
    except DesktopError:
        return False

