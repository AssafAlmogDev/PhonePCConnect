"""Turns messages from the phone into mouse and keyboard input (SendInput)."""
import ctypes
import struct
from ctypes import wintypes as wt

u32 = ctypes.WinDLL("user32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t


class MOUSE(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ULONG_PTR)]


class KEYBD(ctypes.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSE), ("ki", KEYBD)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


u32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
u32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
u32.VkKeyScanExW.argtypes = [wt.WCHAR, ctypes.c_void_p]
u32.VkKeyScanExW.restype = ctypes.c_short
u32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]

# message types from the phone
MOVE, BUTTON, SCROLL, TEXT, KEY, CHAR, RELATIVE = 20, 21, 22, 23, 24, 25, 26
MOUSE_KINDS, TYPE_KINDS = (MOVE, BUTTON, SCROLL, RELATIVE), (TEXT, KEY, CHAR)
STAY = 0x80  # with the modifiers of a BUTTON: click where the pointer is (games hide it and only want movement)

CTRL, ALT, SHIFT, WIN = 1, 2, 4, 8
MOD_KEYS = ((CTRL, 0x11), (ALT, 0x12), (SHIFT, 0x10), (WIN, 0x5B))
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C,
            0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}  # arrows, Home, Win...
KEYUP, UNICODE = 2, 4
M_MOVE, M_WHEEL, M_HWHEEL, M_VDESK, M_ABS = 1, 0x800, 0x1000, 0x4000, 0x8000
M_BUTTON = {0: (2, 4), 1: (8, 16)}  # left, right: (down, up)


def key(vk, up=False):
    flags = (1 if vk in EXTENDED else 0) | (KEYUP if up else 0)
    return INPUT(1, _U(ki=KEYBD(vk, u32.MapVirtualKeyW(vk, 0), flags, 0, 0)))


def uni(unit, up=False):
    return INPUT(1, _U(ki=KEYBD(0, unit, UNICODE | (KEYUP if up else 0), 0, 0)))


def mouse(flags, dx=0, dy=0, data=0):
    return INPUT(0, _U(mi=MOUSE(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)))


def char_to_key(c):
    """The key a character sits on, in any installed keyboard language (Ctrl + Hebrew shin = Ctrl+A)."""
    n = u32.GetKeyboardLayoutList(0, None)
    arr = (ctypes.c_void_p * n)()
    u32.GetKeyboardLayoutList(n, arr)
    for h in arr:
        r = u32.VkKeyScanExW(c, h)
        if r != -1:
            return r & 0xFF
    return None


class Injector:
    """One per connected phone. rect is the streamed monitor in real pixels."""

    def __init__(self, rect):
        self.rect = rect
        self.buttons = {}  # button -> modifiers held down with it

    def emit(self, items):
        if items:
            u32.SendInput(len(items), (INPUT * len(items))(*items), ctypes.sizeof(INPUT))

    def _to(self, x, y):
        rx, ry, rw, rh = self.rect
        px, py = rx + min(x * rw // 65536, rw - 1), ry + min(y * rh // 65536, rh - 1)
        vx, vy, vw, vh = (u32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        # the middle of the pixel, so rounding never lands on its neighbour
        return mouse(M_MOVE | M_ABS | M_VDESK, ((px - vx) * 2 + 1) * 32768 // vw, ((py - vy) * 2 + 1) * 32768 // vh)

    @staticmethod
    def _mods(mods, up=False):
        ks = [key(vk, up) for m, vk in MOD_KEYS if mods & m]
        return ks[::-1] if up else ks

    def _button(self, b, down):
        if u32.GetSystemMetrics(23):  # left-handed mouse: Windows swaps the buttons back
            b = 1 - b
        return mouse(M_BUTTON[b][0 if down else 1])

    def _tap(self, vk, mods):
        return self._mods(mods) + [key(vk), key(vk, True)] + self._mods(mods, True)

    def handle(self, kind, p):
        if kind == MOVE:
            self.emit([self._to(*struct.unpack(">HH", p))])
        elif kind == BUTTON:
            b, down, mods, x, y = struct.unpack(">BBBHH", p)
            if b not in M_BUTTON:
                return
            to = [] if mods & STAY else [self._to(x, y)]
            mods &= 0x7F
            if down and b not in self.buttons:
                self.buttons[b] = mods
                self.emit(to + self._mods(mods) + [self._button(b, True)])
            elif not down and b in self.buttons:
                self.emit(to + [self._button(b, False)] + self._mods(self.buttons.pop(b), True))
        elif kind == RELATIVE:
            self.emit([mouse(M_MOVE, *struct.unpack(">hh", p))])
        elif kind == SCROLL:
            dx, dy = struct.unpack(">hh", p)
            self.emit(([mouse(M_WHEEL, data=dy)] if dy else []) + ([mouse(M_HWHEEL, data=dx)] if dx else []))
        elif kind == TEXT:
            self.text(p.decode("utf-8", "ignore"))
        elif kind == KEY:
            vk, mods = struct.unpack(">BB", p)
            if vk:
                self.emit(self._tap(vk, mods))
        elif kind == CHAR:  # a letter typed while Ctrl / Alt / Win is on
            c = p[1:].decode("utf-8", "ignore")
            vk = char_to_key(c) if len(c) == 1 and ord(c) < 0x10000 else None
            if vk is not None:
                self.emit(self._tap(vk, p[0]))

    def text(self, s):
        units = struct.unpack(f"<{len(s.encode('utf-16-le')) // 2}H", s.encode("utf-16-le"))
        for i in range(0, len(units), 100):
            out = []
            for n in units[i:i + 100]:
                if n == 13:
                    continue
                if n in (9, 10):
                    vk = 0x0D if n == 10 else 9
                    out += [key(vk), key(vk, True)]
                else:
                    out += [uni(n), uni(n, True)]
            self.emit(out)

    def release(self):
        """The phone is gone: nothing may stay pressed."""
        out = []
        for b in list(self.buttons):
            out += [self._button(b, False)] + self._mods(self.buttons.pop(b), True)
        self.emit(out)
