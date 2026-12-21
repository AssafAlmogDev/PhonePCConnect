"""Settings and paired phones, in %APPDATA%\\PCRemote. Phone keys are encrypted for this Windows user (DPAPI)."""
import base64
import ctypes
import json
import os
import threading
import time
import uuid
from ctypes import wintypes as wt

DIR = os.path.join(os.environ.get("APPDATA", "."), "PCRemote")
DEFAULTS = {"quality": "Medium (1080p)", "fps": 60, "screen": "", "digits": 6, "letters": False, "pairing": True, "code": "digits", "own": "",
            "height": 1080, "mbps": 15, "sharp": 21, "banner": True}
MIN_CODE = 4
DIGITS = range(4, 21)
PERMS = {"see": "See the screen", "mouse": "Use the mouse", "type": "Type", "clip": "Copy and paste", "sound": "Hear the sound"}


class BLOB(ctypes.Structure):
    _fields_ = [("n", wt.DWORD), ("p", ctypes.c_void_p)]


ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]


def _dpapi(fn, data):
    buf, out = ctypes.create_string_buffer(data, len(data)), BLOB()
    src = BLOB(len(data), ctypes.addressof(buf))
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("dpapi")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        ctypes.windll.kernel32.LocalFree(out.p)


def protect(b):
    return base64.b64encode(_dpapi(ctypes.windll.crypt32.CryptProtectData, b)).decode()


def unprotect(s):
    return _dpapi(ctypes.windll.crypt32.CryptUnprotectData, base64.b64decode(s))


class Store:
    def __init__(self, folder=DIR):
        self.dir, self.file = folder, os.path.join(folder, "settings.json")
        self.lock = threading.Lock()
        self.s = dict(DEFAULTS)
        try:
            with open(self.file, encoding="utf8") as f:
                self.s.update(json.load(f))
        except (OSError, ValueError):
            pass
        if self.s["fps"] not in (15, 20, 30, 45, 60):
            self.s["fps"] = 60
        if self.s["digits"] not in DIGITS:
            self.s["digits"] = 6
        self.s.setdefault("id", uuid.uuid4().hex)
        self.s.setdefault("phones", {})  # id -> {"name", "key"}
        self.save()

    def save(self):
        os.makedirs(self.dir, exist_ok=True)
        with self.lock:
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf8") as f:
                json.dump(self.s, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.file)

    def code_mode(self):
        """digits = made fresh each time, own = the user's own code, none = only an Allow button."""
        m = self.s["code"]
        return m if m == "none" or (m == "own" and self.own_code()) else "digits"

    def own_code(self):
        try:
            return unprotect(self.s["own"]).decode() if self.s["own"] else ""
        except (ValueError, UnicodeDecodeError):
            return ""

    def set_own_code(self, code):
        self.s["own"] = protect(code.encode()) if len(code) >= MIN_CODE else ""
        self.save()

    def phones(self):
        return {i: p["name"] for i, p in list(self.s["phones"].items())}

    def key(self, phone_id):
        p = self.s["phones"].get(phone_id)
        try:
            return unprotect(p["key"]) if p else None
        except (ValueError, KeyError):
            return None

    def add(self, phone_id, name, key):
        """A phone that comes back with the code keeps its name, permissions and trust."""
        p = self.s["phones"].setdefault(phone_id, {"name": name, "trust": False})
        p["key"] = protect(key)
        self.save()

    def trusted(self, phone_id):
        return bool(self.s["phones"].get(phone_id, {}).get("trust"))

    def set(self, phone_id, **values):
        if phone_id in self.s["phones"]:
            self.s["phones"][phone_id].update(values)
            self.save()

    def seen(self, phone_id):
        self.set(phone_id, last=int(time.time()))

    def last(self, phone_id):
        t = self.s["phones"].get(phone_id, {}).get("last")
        return time.strftime("%d %b, %H:%M", time.localtime(t)) if t else ""

    def allowed(self, phone_id, what):
        return what not in self.s["phones"].get(phone_id, {}).get("deny", ())

    def allow(self, phone_id, what, on):
        p = self.s["phones"].get(phone_id)
        if p:
            p["deny"] = sorted(set(p.get("deny", ())) - {what} | (set() if on else {what}))
            self.save()

    def remove(self, phone_id):
        self.s["phones"].pop(phone_id, None)
        self.save()
