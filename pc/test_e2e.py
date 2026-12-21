"""End-to-end check on this PC: the real window, server and input code against the phone's real network code (LinkMain).

  venv\\Scripts\\python test_e2e.py <java classpath>

Input goes to a test window only: every click and key is checked first, and refused if it would land anywhere else.
Uses its own ports and settings folder, so a PC Remote that is in use is not disturbed.
"""
import ctypes
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes as wt

ctypes.windll.shcore.SetProcessDpiAwareness(2)
from PyQt5 import QtCore, QtGui, QtWidgets

import app as pcapp
import inject
import store

u32 = ctypes.windll.user32
u32.WindowFromPoint.argtypes, u32.WindowFromPoint.restype = [wt.POINT], ctypes.c_void_p
u32.GetForegroundWindow.restype = ctypes.c_void_p
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]


def ours(hwnd):
    pid = wt.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


refused, sent = [], []


class Guarded(inject.Injector):
    target = None

    def _to(self, x, y):
        rx, ry, rw, rh = self.rect
        self.target = wt.POINT(rx + min(x * rw // 65536, rw - 1), ry + min(y * rh // 65536, rh - 1))
        return super()._to(x, y)

    def emit(self, items):
        p, self.target = self.target, None
        if p is None:
            p = wt.POINT()
            u32.GetCursorPos(ctypes.byref(p))
        for i in items:
            ok = ours(u32.WindowFromPoint(p)) if i.type == 0 else ours(u32.GetForegroundWindow())
            if i.type == 1 and i.ki.vk in (0x5B, 0x12):
                ok = False  # never press Win or Alt for real here
            if not ok:
                refused.append((i.type, i.ki.vk if i.type else (p.x, p.y)))
                return
        sent.append(len(items))
        super().emit(items)


class Pad(QtWidgets.QWidget):
    """Test window: a drawing area that logs the mouse, and a text box."""

    def __init__(self):
        super().__init__(None, QtCore.Qt.WindowStaysOnTopHint)
        self.log = []
        self.setWindowTitle("PC Remote test")
        self.resize(640, 420)
        self.text = QtWidgets.QPlainTextEdit(self)
        self.text.setGeometry(0, 210, 640, 210)

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        for i in range(16):
            p.fillRect(i * 40, 0, 40, 210, QtGui.QColor.fromHsv(i * 22, 200, 230))

    def mousePressEvent(self, e): self.log.append(("down", e.button(), e.x(), e.y()))
    def mouseReleaseEvent(self, e): self.log.append(("up", e.button(), e.x(), e.y()))
    def mouseDoubleClickEvent(self, e): self.log.append(("double", e.button(), e.x(), e.y()))
    def mouseMoveEvent(self, e): self.log.append(("drag", e.buttons(), e.x(), e.y()))
    def wheelEvent(self, e): self.log.append(("wheel", e.angleDelta().x(), e.angleDelta().y()))


class Phone:
    def __init__(self, cp, video, me):
        self.p = subprocess.Popen(["java", "-Dme=" + me, "-Dfile.encoding=UTF-8", "-Dstdin.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", cp,
                                   "com.pcremote.LinkMain", "47831", "47832", video],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8", bufsize=1)
        self.q = queue.Queue()
        threading.Thread(target=lambda: [self.q.put(l.strip()) for l in self.p.stdout], daemon=True).start()

    def do(self, s):
        self.p.stdin.write(s + "\n")
        self.p.stdin.flush()

    def drain(self):
        while not self.q.empty():
            self.q.get()

    def wait(self, start, secs=15):
        end, heard = time.time() + secs, []
        while time.time() < end:
            QtWidgets.QApplication.processEvents()
            try:
                l = self.q.get(timeout=0.01)
            except queue.Empty:
                continue
            heard.append(l)
            if l.startswith(start):
                return l[len(start):].strip()
        raise AssertionError(f"phone never said: {start}, but: {heard[-12:]}")


def spin(secs):
    end = time.time() + secs
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.005)


def until(f, secs=5):
    end = time.time() + secs
    while time.time() < end and not f():
        spin(0.02)
    return f()


results = []


def check(name, ok, info=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name, info, flush=True)


def main():
    qt = QtWidgets.QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    folder = tempfile.mkdtemp()
    st = store.Store(folder)
    w = pcapp.Main(st, port=47831, beacon_port=47832)
    w.srv.injector = Guarded
    video = os.path.join(folder, "v.h264")
    ph = Phone(sys.argv[1], video, pcapp.server.lan_ips()[0])
    old_pos, old_win = wt.POINT(), u32.GetForegroundWindow()
    u32.GetCursorPos(ctypes.byref(old_pos))
    pad = Pad()
    try:
        w.grab().save(os.path.join(folder, "window.png"))
        ph.do("find")
        check("discovery", ph.wait("found").startswith(w.srv.name))

        # pairing refused, wrong digits, then right
        ph.do("connect"); ph.wait("code")
        check("pair window", until(lambda: w.dialog and w.dialog.isVisible()))
        w.dialog.reject()
        check("refused", "cancelled" in ph.wait("end") and not st.phones())
        ph.do("connect")
        check("no second question right after No", "busy" in ph.wait("end"))
        w.srv.ignore.clear()
        for n in (4, 10):
            st.s["digits"] = n; ph.do("connect"); c = ph.wait("code"); until(lambda: w.dialog)
            check(f"{n} digit code", len(c) == n == len(w.dialog.req.code) and c == w.dialog.req.code); w.dialog.reject(); ph.wait("end"); w.srv.ignore.clear()
        st.s["digits"] = 6
        w.pairing.click(); ph.do("connect"); check("new phones turned off", "New phones are turned off" in ph.wait("end") and not w.dialog); w.pairing.click()
        ph.do("connect"); code = ph.wait("code")
        until(lambda: w.dialog and w.dialog.isVisible())
        w.dialog.edit.setText("%06d" % ((int(code) + 1) % 1000000))
        check("wrong digits don't pair", not st.phones() and w.dialog.isVisible())
        w.dialog.grab().save(os.path.join(folder, "pair.png"))
        w.dialog.edit.setText(code[:3] + " " + code[3:])
        ph.wait("paired")
        spin(0.2)
        cfg = ph.wait("config").split(); st.set("07" * 16, trust=True)
        check("paired and streaming", ph.wait("video") == "true", " ".join(cfg))
        check("shown on the PC", until(lambda: w.banner.isVisible() and "Test phone" in w.status.text()) and len(st.phones()) == 1)
        w.grab().save(os.path.join(folder, "connected.png"))
        raw = open(st.file, encoding="utf8").read()
        check("key not stored in the clear", st.key("07" * 16).hex() not in raw)

        # input
        x, y, W, H = w.config()["rect"]
        pad.move(x + W // 2 - 320, y + H // 2 - 210); pad.show(); spin(0.5)
        o = pad.mapToGlobal(QtCore.QPoint(0, 0))
        at = lambda px, py: f"{(o.x() + px + .5 - x) / W} {(o.y() + py + .5 - y) / H}"
        L, R = QtCore.Qt.LeftButton, QtCore.Qt.RightButton

        def click(b, px, py, mods=0):
            ph.do(f"button {b} down {mods} {at(px, py)}"); ph.do(f"button {b} up 0 {at(px, py)}")
        click("L", 100, 50); until(lambda: len(pad.log) >= 2); spin(0.1)
        check("left click, right pixel", pad.log[:2] == [("down", L, 100, 50), ("up", L, 100, 50)], pad.log)
        spin(0.7); pad.log.clear()
        click("R", 333, 77); until(lambda: len(pad.log) >= 2)
        check("right click", pad.log[:2] == [("down", R, 333, 77), ("up", R, 333, 77)], pad.log)
        spin(0.7); pad.log.clear()
        click("L", 60, 60); click("L", 60, 60); until(lambda: len(pad.log) >= 4)
        check("double click", ("double", L, 60, 60) in pad.log)
        spin(0.7); pad.log.clear()
        ph.do(f"button L down 0 {at(50, 50)}")
        for i in range(1, 11):
            ph.do(f"move {at(50 + 20 * i, 50 + 10 * i)}")
        ph.do(f"button L up 0 {at(250, 150)}"); until(lambda: ("up", L, 250, 150) in pad.log)
        check("drag", pad.log[0] == ("down", L, 50, 50) and pad.log[-1] == ("up", L, 250, 150) and any(e[0] == "drag" for e in pad.log))
        pad.log.clear()
        ph.do("scroll 0 -120"); ph.do("scroll 120 0"); until(lambda: len(pad.log) >= 2)
        check("scroll", ("wheel", 0, -120) in pad.log and any(e[0] == "wheel" and e[1] for e in pad.log), pad.log)

        click("L", 300, 300); until(pad.text.hasFocus)
        s = "Hello \u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd 123 \u00e9\u00f1 \u4f60\u597d!"
        ph.do("text " + s + "\\nline 2"); until(lambda: pad.text.toPlainText().endswith("line 2"))
        check("typing Hebrew, Unicode, Enter", pad.text.toPlainText() == s + "\nline 2", ascii(pad.text.toPlainText()))
        ph.do("key 8 0"); ph.do("key 25 0"); ph.do("text X"); until(lambda: "X" in pad.text.toPlainText())
        check("backspace and arrow", pad.text.toPlainText().endswith("\nlineX "), ascii(pad.text.toPlainText()[-8:]))
        n = len(ascii(u32.GetKeyboardLayoutList(0, None)))
        ph.do("char \u05e9 1"); spin(0.3); ph.do("text all gone"); spin(0.4)  # Hebrew shin sits on the A key
        check("Ctrl+A typed on a Hebrew keyboard", pad.text.toPlainText() == "all gone", ascii(pad.text.toPlainText()))
        ph.do("char a 1"); spin(0.3); ph.do("text ok"); spin(0.4)
        check("Ctrl+A", pad.text.toPlainText() == "ok", ascii(pad.text.toPlainText()))
        # emoji, in a plain Windows text box (Qt 5's own puts them in the wrong place)
        u32.CreateWindowExW.restype = ctypes.c_void_p
        u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4
        u32.SendMessageW.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_size_t, ctypes.c_wchar_p]
        ed = u32.CreateWindowExW(0, "EDIT", "", 0x50800004, 0, 0, 640, 100, int(pad.winId()), None, None, None)
        buf = ctypes.create_unicode_buffer(200)
        read = lambda: (u32.SendMessageW(ed, 13, 200, buf), buf.value)[1]
        spin(0.7); click("L", 300, 50); ph.do("text a\U0001F600b \u05e9\u05dc"); until(lambda: read().endswith("\u05dc"))
        check("emoji", read() == "a\U0001F600b \u05e9\u05dc", ascii(read()))
        u32.DestroyWindow(ctypes.c_void_p(ed)); spin(0.7); click("L", 300, 300); until(pad.text.hasFocus); pad.log.clear()
        check("nothing landed outside the test window", not refused, refused)

        # the pointer is sent on its own, not in the video
        ph.wait("shape"); ph.drain(); ph.do(f"move {at(200, 100)}"); ph.do(f"move {at(260, 120)}")
        want = [float(v) for v in at(260, 120).split()]
        def near():
            p = ph.wait("pointer").split()
            return p[0] == "true" and abs(float(p[2]) - want[0]) < .001 and abs(float(p[3]) - want[1]) < .001
        check("phone knows the pointer", any(near() for _ in range(2)))
        p0, p1 = wt.POINT(), wt.POINT()
        u32.GetCursorPos(ctypes.byref(p0)); ph.do("rel 20 10"); spin(0.3); u32.GetCursorPos(ctypes.byref(p1))
        check("plain movement for games", p1.x > p0.x and p1.y > p0.y, (p1.x - p0.x, p1.y - p0.y))
        pad.log.clear(); ph.do("button L down 128 0 0"); ph.do("button L up 128 0 0"); until(lambda: len(pad.log) >= 2)
        check("click without moving", pad.log and pad.log[0][0] == "down" and pad.log[0][2] > 200, pad.log)

        # copy and paste (the real clipboard is put back)
        board = qt.clipboard(); old = QtCore.QMimeData()
        for f in board.mimeData().formats():
            old.setData(f, board.mimeData().data(f))
        try:
            click("L", 300, 300); until(pad.text.hasFocus); pad.text.clear()
            ph.do("paste \u05e9\u05dc\u05d5\u05dd paste"); ok = until(lambda: pad.text.toPlainText() == "\u05e9\u05dc\u05d5\u05dd paste")
            check("paste from the phone", ok, ascii(pad.text.toPlainText()))
            pad.text.setPlainText("take me"); pad.text.selectAll(); ph.do("copy")
            check("copy to the phone", ph.wait("clip") == "take me")
        finally:
            board.setMimeData(old)

        # permissions, one by one, while connected
        ph.drain()
        w.edit_phone("07" * 16); spin(0.2); w.phone.move(0, 0)
        check("permission boxes follow the phone", all(b.isEnabled() and b.isChecked() for b in w.perms.values()))
        w.perms["type"].click(); check("phone is told", "typing" in ph.wait("allowed"))
        pad.text.clear(); ph.do("text no"); ph.do("key 25 0"); ph.do("char a 1"); spin(0.4)
        check("typing off", pad.text.toPlainText() == ""); w.perms["type"].click(); ph.wait("allowed")
        w.perms["mouse"].click(); ph.wait("allowed"); pad.log.clear(); click("L", 100, 50); ph.do("scroll 0 -120"); spin(0.4)
        check("mouse off", not pad.log); w.perms["mouse"].click(); ph.wait("allowed")
        w.perms["clip"].click(); ph.wait("allowed"); ph.do("paste no"); ph.do("copy"); spin(0.5)
        check("copy and paste off", pad.text.toPlainText() == ""); w.perms["clip"].click(); ph.wait("allowed")
        w.perms["see"].click(); ph.wait("allowed"); spin(0.8); ph.do("frames"); a = ph.wait("frames"); spin(0.7); ph.do("frames"); b = ph.wait("frames")
        check("screen off: no picture leaves the PC", a == b, (a, b)); w.perms["see"].click(); ph.wait("config"); spin(0.5)
        ph.do("frames"); check("screen back on", int(ph.wait("frames")) > int(b))
        ph.do("text after"); until(lambda: "after" in pad.text.toPlainText()); check("typing back on", "after" in pad.text.toPlainText())

        # picture: something always moves for a moment, to measure the speed
        t = w.srv.client.streamer; f0, b0, by0, t0 = t.stats["frames"], t.stats["busy"], t.stats["bytes"], time.time()
        timer = QtCore.QTimer(); k = [0]
        timer.timeout.connect(lambda: (k.__setitem__(0, k[0] + 1), pad.text.setPlainText("frame %d\n" % k[0] * 9)))
        timer.start(8); spin(4); timer.stop()
        n = t.stats["frames"] - f0
        print(f"     {n / (time.time() - t0):.0f} fps, {(t.stats['busy'] - b0) / n * 1000:.1f} ms capture+encode, "
              f"{(t.stats['bytes'] - by0) / 125000 / (time.time() - t0):.1f} Mbit/s, dxgi={t.dxgi}")
        check("smooth enough", n > 80)
        ph.do("stats"); check("speed shown", until(lambda: w.srv.client.stats.get("test") == 1 and "pictures/s" in w.status.text()))
        ph.do("slow 60"); timer.start(8); ok = until(lambda: w.srv.client.streamer.level >= 1, 8); ph.do("slow 0"); spin(1); timer.stop()
        check("lighter picture on slow Wi-Fi", ok, f"level {w.srv.client.streamer.level}, {w.srv.client.streamer.delay * 1000:.0f} ms")
        w.quality.setCurrentIndex(0)
        c = ph.wait("config").split()
        check("quality change while connected", c[3] == "720" or int(c[3]) <= 720, " ".join(c))
        w.quality.setCurrentIndex(1); ph.wait("config")

        # a lost phone never leaves a button pressed
        pad.log.clear(); ph.do(f"button L down 0 {at(200, 50)}"); until(lambda: pad.log)
        ph.do("close"); ok = until(lambda: ("up", L, 200, 50) in pad.log or any(e[0] == "up" for e in pad.log))
        check("button let go when the phone leaves", ok, pad.log)
        check("banner gone", until(lambda: not w.banner.isVisible()))
        pad.hide()

        ph.do("connect"); ph.wait("config"); check("reconnects without pairing", True)
        ph.do("frames"); a = ph.wait("frames"); spin(1); ph.do("frames"); check("picture flows again", int(ph.wait("frames")) > int(a))
        w.disconnect_phone(); check("disconnect button", "Disconnected on the PC" in ph.wait("end"))
        ph.do("wrongport"); ph.do("connect"); ph.wait("config", 20); check("blocked by firewall: PC dials the phone", True)
        w.edit_phone("07" * 16); w.remove()
        check("removing a phone kicks it out", "removed" in ph.wait("end") and not st.phones())
        ph.do("find"); ph.do("connect"); check("and it can't come back", "doesn't know" in ph.wait("end", 25))

        ph.do("connect"); code = ph.wait("code", 25); until(lambda: w.dialog and w.dialog.isVisible()); d = w.dialog; ph.do("close")
        check("pair window closes when the phone gives up", until(lambda: w.dialog is not d))
        ph.do("connect"); code = ph.wait("code", 25); until(lambda: w.dialog and w.dialog is not d and w.dialog.isVisible()); w.dialog.edit.setText(code); ph.wait("config")
        ph.do("close"); ph.wait("closed"); ph.do("badkey"); ph.do("connect")
        check("wrong key refused", "doesn't know" in ph.wait("end", 25))
    finally:
        pad.close()
        u32.SetCursorPos(old_pos.x, old_pos.y)
        u32.SetForegroundWindow(ctypes.c_void_p(old_win))
        ph.p.kill()
        w.close()
        spin(0.3)
    print("files in", folder)
    print("ALL OK" if all(results) else "SOME FAILED", f"{sum(results)}/{len(results)}")
    sys.stdout.flush()
    os._exit(not all(results))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(2)
