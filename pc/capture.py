"""Screen capture (DXGI, falls back to GDI), the mouse pointer and H.264 encoding."""
import collections
import ctypes
import fractions
import threading
import time
from ctypes import wintypes as wt

import av
import numpy as np

u32 = ctypes.WinDLL("user32")
g32 = ctypes.WinDLL("gdi32")
H = ctypes.c_void_p


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", H), ("pt", wt.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("x", wt.DWORD), ("y", wt.DWORD), ("mask", H), ("color", H)]


class BMIH(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("w", wt.LONG), ("h", wt.LONG), ("planes", wt.WORD),
                ("bits", wt.WORD), ("comp", wt.DWORD), ("img", wt.DWORD), ("xp", wt.LONG),
                ("yp", wt.LONG), ("used", wt.DWORD), ("imp", wt.DWORD)]


u32.GetIconInfo.argtypes = [H, ctypes.POINTER(ICONINFO)]
u32.DrawIconEx.argtypes = [H, ctypes.c_int, ctypes.c_int, H, ctypes.c_int, ctypes.c_int, wt.UINT, H, wt.UINT]
u32.GetDC.restype = H
u32.GetDC.argtypes = [H]
u32.ReleaseDC.argtypes = [H, H]
g32.CreateCompatibleDC.restype = H
g32.CreateCompatibleDC.argtypes = [H]
g32.CreateDIBSection.restype = H
g32.CreateDIBSection.argtypes = [H, ctypes.POINTER(BMIH), wt.UINT, ctypes.POINTER(H), H, wt.DWORD]
g32.SelectObject.restype = H
g32.SelectObject.argtypes = [H, H]
g32.DeleteObject.argtypes = [H]
g32.DeleteDC.argtypes = [H]


class Cursor:
    """The mouse pointer: desktop capture does not contain it."""
    N = 96

    def __init__(self):
        self.cache = {}

    def state(self):
        ci = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
        if not u32.GetCursorInfo(ctypes.byref(ci)) or not ci.flags & 1 or not ci.hCursor:
            return None
        return ci.pt.x, ci.pt.y, ci.hCursor

    def _draw(self, hcur, bg):
        n = self.N
        dc = g32.CreateCompatibleDC(None)
        bits = H()
        bmi = BMIH(ctypes.sizeof(BMIH), n, -n, 1, 32, 0, 0, 0, 0, 0, 0)
        bmp = g32.CreateDIBSection(dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = g32.SelectObject(dc, bmp)
        buf = np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint8)), (n, n, 4))
        buf[:] = bg
        u32.DrawIconEx(dc, 0, 0, hcur, 0, 0, 0, None, 3)
        g32.GdiFlush()
        out = buf[..., :3].astype(np.int16).copy()
        g32.SelectObject(dc, old)
        g32.DeleteObject(bmp)
        g32.DeleteDC(dc)
        return out

    def shape(self, hcur):
        """-> (hot x, hot y, w, h, rgba bytes), cropped, or None."""
        if hcur not in self.cache:
            if len(self.cache) > 64:
                self.cache.clear()
            ii = ICONINFO()
            if not u32.GetIconInfo(hcur, ctypes.byref(ii)):
                return None
            for b in (ii.mask, ii.color):
                if b:
                    g32.DeleteObject(b)
            # screen = black + background * k  (k: 1 = transparent, 0 = solid, negative = inverts the background)
            black, white = self._draw(hcur, 0), self._draw(hcur, 255)
            k = (white - black).astype(np.float32).mean(axis=2) / 255
            inv = k < -0.5  # the phone can't invert: draw those pixels black with a white edge
            near = np.zeros_like(inv)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    near |= np.roll(np.roll(inv, dy, 0), dx, 1)
            alpha = np.clip(1 - k, 0, 1)
            rgb = np.clip(black[..., ::-1] / np.maximum(alpha, 1 / 255)[..., None], 0, 255)
            edge = near & ~inv & (alpha < 0.5)
            rgb[inv], rgb[edge] = 0, 255
            alpha[inv | edge] = 1
            img = np.dstack([rgb, alpha * 255]).round().astype(np.uint8)
            ys, xs = np.nonzero(img[..., 3])
            if not len(ys):
                img, x0, y0 = img[:1, :1], 0, 0
            else:
                x0, y0 = int(xs.min()), int(ys.min())
                img = img[y0:ys.max() + 1, x0:xs.max() + 1]
            self.cache[hcur] = (int(ii.x) - x0, int(ii.y) - y0, img.shape[1], img.shape[0], img.tobytes())
        return self.cache[hcur]


class Pointer(threading.Thread):
    """Tells the phone where the mouse pointer is and what it looks like. The phone draws it, so it never waits for video."""

    def __init__(self, rect, on_shape, on_pos):
        super().__init__(daemon=True)
        self.rect, self.on_shape, self.on_pos, self.running = rect, on_shape, on_pos, True

    def run(self):
        cur, last, shape = Cursor(), None, None
        try:
            while self.running:
                st = cur.state()
                x, y, w, h = self.rect()
                on = st is not None and x <= st[0] < x + w and y <= st[1] < y + h
                pos = (on, st is not None) + ((st[0] - x, st[1] - y) if on else (0, 0))
                if on and st[2] != shape:
                    s = cur.shape(st[2])
                    if s:
                        shape = st[2]
                        self.on_shape(*s)
                if pos != last:
                    last = pos
                    self.on_pos(on, st is not None, (pos[2] * 65535 + w // 2) // w, (pos[3] * 65535 + h // 2) // h)
                time.sleep(0.008)
        except OSError:
            pass  # client went away


class Grabber:
    """grab() -> fresh BGRA frame, or None if nothing on screen changed.

    Use Grabber.get(): the DXGI capture object is shared and kept until the program ends, because
    releasing it (dxcam 0.3.0) frees the same memory twice and could crash us on some later reconnect.
    """
    _all = {}
    _lock = threading.Lock()

    @classmethod
    def get(cls, device_name, rect):
        with cls._lock:
            g = cls._all.get(device_name)
            if g is None:
                g = cls._all[device_name] = cls(device_name)
            g.rect = rect
            return g

    def __init__(self, device_name):
        self.rect = self.cam = self.last = None
        self.fails = 0
        try:
            import dxcam
            for d, outs in enumerate(getattr(dxcam, "__factory").outputs):
                for o, out in enumerate(outs):
                    if out.devicename == device_name:
                        self.cam = dxcam.create(device_idx=d, output_idx=o, output_color="BGRA", processor_backend="numpy")
        except Exception as e:
            print("dxgi capture unavailable, using gdi:", e)

    def grab(self):
        with self._lock:
            if self.cam is not None and self.fails < 10:
                try:
                    new = self.cam.grab(copy=False)  # valid until the next new frame
                    self.fails = 0
                except Exception:  # UAC prompt, resolution change, display sleep: dxcam recovers by itself
                    self.fails += 1
                    raise
            else:
                import mss
                x, y, w, h = self.rect
                with mss.MSS() as sct:
                    new = np.array(sct.grab({"left": x, "top": y, "width": w, "height": h}))
            if new is not None:
                self.last = new
            return new


# max height, max Mbps, x264 crf (lower = sharper)
QUALITY = {"Low (720p)": (720, 4, 24), "Medium (1080p)": (1080, 10, 21), "High (full res)": (10000, 25, 17)}


def video_size(w, h, height):
    th = min(h, height)
    return round(w * th / h) // 2 * 2, th // 2 * 2


class Encoder:
    def __init__(self, w, h, fps, mbps, crf):
        self.w, self.h = w, h
        c = self.ctx = av.CodecContext.create("libx264", "w")
        c.width, c.height, c.pix_fmt = w, h, "yuv420p"
        c.time_base = fractions.Fraction(1, 1000)
        c.framerate = fps
        c.color_range, c.colorspace, c.color_primaries, c.color_trc = 1, 1, 1, 1  # limited, bt709
        c.options = {
            "preset": "superfast", "tune": "zerolatency", "profile": "main", "crf": str(crf),
            "maxrate": f"{int(mbps * 1000)}k", "bufsize": f"{int(mbps * 150)}k",
            "x264-params": f"keyint={fps * 10}:min-keyint=1:ref=1:force-cfr=0"}
        self.t0 = time.perf_counter()
        self.last_pts = -1
        self.src = None

    def encode(self, bgra, key):
        h, w = bgra.shape[:2]
        if self.src is None or (self.src.width, self.src.height) != (w, h):
            self.src = av.VideoFrame(w, h, "bgra")
        plane = self.src.planes[0]
        np.copyto(np.frombuffer(plane, np.uint8).reshape(h, plane.line_size)[:, :w * 4], bgra.reshape(h, w * 4))
        f = self.src.reformat(
            self.w, self.h, "yuv420p", dst_colorspace="ITU709", dst_color_range="MPEG",
            interpolation="AREA" if self.h < bgra.shape[0] else "FAST_BILINEAR")  # a new frame, src is reused
        self.last_pts = max(self.last_pts + 1, int((time.perf_counter() - self.t0) * 1000))
        f.pts, f.time_base = self.last_pts, self.ctx.time_base
        f.pict_type = 1 if key else 0
        return b"".join(bytes(p) for p in self.ctx.encode(f))


class INFO(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("r", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]


def monitors():
    """{device name: physical (x, y, w, h)}, primary first."""
    out = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hmon, *_):
        i = INFO(cb=ctypes.sizeof(INFO))
        u32.GetMonitorInfoW(wt.HMONITOR(hmon), ctypes.byref(i))
        out.append((not i.flags & 1, i.name, (i.r.left, i.r.top, i.r.right - i.r.left, i.r.bottom - i.r.top)))
        return 1
    u32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return {n: r for _, n, r in sorted(out)}


u32.OpenInputDesktop.restype = H
u32.CloseDesktop.argtypes = [H]


def desktop_blocked():
    """True while Windows shows the lock screen or a permission (UAC) prompt: no program may see or touch those."""
    d = u32.OpenInputDesktop(0, False, 1)
    if d:
        u32.CloseDesktop(d)
    return not d


class Streamer(threading.Thread):
    """Capture -> encode -> send, always with the newest frame. Lives as long as one client.

    cfg() -> {"device", "rect", "quality": (max height, max Mbps, crf), "fps"}, asked again when the screen or the settings change.
    """
    MAX_INFLIGHT = 3
    # What to do when frames start to queue up on slow Wi-Fi: (bitrate factor, crf added, fps divided by)
    LEVELS = ((1, 0, 1), (0.6, 3, 1), (0.35, 6, 1), (0.2, 9, 2))
    IDLE_FPS = 10  # keep refreshing a still screen so the phone's decoder never holds a frame back

    def __init__(self, cfg, on_config, send, on_blocked):
        super().__init__(daemon=True)
        self.cfg, self.on_config, self.send, self.on_blocked = cfg, on_config, send, on_blocked
        self.running, self.want_key = True, True
        self.inflight = 0
        self.cv = threading.Condition()
        self.sent_at = collections.deque()
        self.delay = self.best = 0.03   # seconds from sending a frame until the phone has it: now, and at its best
        self.level, self.level_at = 0, time.perf_counter()
        self.stats = dict(frames=0, bytes=0, busy=0.0)
        self.error = None
        self.dxgi = None

    def ack(self):
        with self.cv:
            self.inflight = max(0, self.inflight - 1)
            if self.sent_at:
                d = time.perf_counter() - self.sent_at.popleft()
                self.delay += (d - self.delay) * 0.1
                self.best = min(d, self.best * 1.0002)
            self.cv.notify()

    def _window(self, fps):
        """Frames under way at once: enough to fill a long round trip, never a long queue."""
        return max(self.MAX_INFLIGHT, min(6, int(self.best * fps) + 2))

    def _adapt(self, now):
        """True if the picture should get lighter or may get better again."""
        since = now - self.level_at
        step = 0
        if self.delay > max(0.07, self.best * 3) and since > 1.5 and self.level < len(self.LEVELS) - 1:
            step = 1
        elif self.delay < max(0.035, self.best * 1.5) and since > 12 and self.level > 0:
            step = -1
        if step:
            self.level, self.level_at = self.level + step, now
        return bool(step)

    def stop(self):
        self.running = False
        with self.cv:
            self.cv.notify()

    def run(self):
        ctypes.windll.winmm.timeBeginPeriod(1)
        try:
            while self.running:
                self._stream(self.cfg())
        except OSError:
            pass  # client went away
        except Exception as e:
            self.error = e
            print("stream error:", repr(e))
        finally:
            ctypes.windll.winmm.timeEndPeriod(1)

    def _stream(self, cfg):
        """Until the screen or the settings change."""
        x, y, w, h = cfg["rect"]
        full_fps = fps = cfg["fps"]
        vw, vh = video_size(w, h, cfg["quality"][0])
        self.on_config(cfg, vw, vh)
        while not cfg.get("see", True) and self.running:  # this phone may not see the screen
            time.sleep(0.2)
            if self.cfg() != cfg:
                return
        self.want_key = True
        enc, mbps, crf = None, *cfg["quality"][1:]
        last_sent, again = 0.0, 0
        grabber = Grabber.get(cfg["device"], cfg["rect"])
        self.dxgi = grabber.cam is not None
        blocked, next_check = None, 0.0
        nxt = time.perf_counter()
        while self.running:
            with self.cv:
                while self.inflight >= self._window(fps) and self.running:
                    if not self.cv.wait(2):
                        self.inflight = 0  # lost acks must not freeze the stream
                        self.sent_at.clear()
            now = time.perf_counter()
            if now < nxt:
                time.sleep(nxt - now)
            nxt = max(nxt + 1 / fps, time.perf_counter() - 1 / fps)
            t = time.perf_counter()
            if self._adapt(t) or enc is None:
                f, more, div = self.LEVELS[self.level]
                fps = full_fps // div
                enc = Encoder(vw, vh, fps, mbps * f, crf + more)
                self.want_key = True
            if t > next_check:
                next_check = t + 0.5
                b = desktop_blocked()
                if b != blocked:
                    blocked = b
                    self.on_blocked(b)
                if self.cfg() != cfg:
                    return
            try:
                new = grabber.grab()
            except Exception as e:  # UAC prompt, resolution change, display sleep...
                print("capture hiccup:", e)
                time.sleep(0.3)
                new = None
            last = grabber.last  # also there right after a reconnect to a still screen
            if new is not None:
                again = 3  # repeat the last change a few times: many phones show a frame only when more follow
            if last is None or (new is None and not again and not self.want_key and t - last_sent < 1 / self.IDLE_FPS):
                nxt = t + 0.002  # nothing new: look again right away, not a whole frame later
                continue
            if new is None and again:
                again -= 1
            last_sent = t
            key, self.want_key = self.want_key, False
            data = enc.encode(last, key)
            self.stats["busy"] += time.perf_counter() - t
            self.stats["frames"] += 1
            self.stats["bytes"] += len(data)
            if data:
                with self.cv:
                    self.inflight += 1
                    self.sent_at.append(time.perf_counter())
                self.send(data)
