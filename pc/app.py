"""PC Remote - PC app: lets paired phones on the same Wi-Fi see and control this PC."""
import ctypes
import os
import sys
import threading
import time
import winreg

if __name__ == "__main__" and sys.stdout is None:  # windowed .exe has no console: keep a small log of this run
    class Log:
        def __init__(self, path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.f, self.fresh, self.n = open(path, "w", encoding="utf8"), True, 0

        def write(self, t):
            if self.n > 1_000_000:
                return
            if self.fresh:
                self.f.write(time.strftime("%H:%M:%S "))
            self.f.write(t)
            self.n += len(t)
            self.fresh = t.endswith("\n")
            self.f.flush()

        def flush(self):
            pass
    try:
        sys.stdout = sys.stderr = Log(os.path.join(os.environ.get("APPDATA", "."), "PCRemote", "log.txt"))
    except OSError:
        sys.stdout = sys.stderr = open(os.devnull, "w")

from PyQt5 import QtCore, QtGui, QtWidgets

import capture
import server
import store

STYLE = """
QWidget { background:#14171c; color:#e8eaed; font-family:'Segoe UI'; font-size:14px }
QPushButton { background:#262b33; border:none; border-radius:8px; padding:9px 14px }
QPushButton:hover { background:#323944 }
QPushButton:disabled { color:#6b727c }
QListWidget, QComboBox, QLineEdit, QSpinBox { background:#1d2128; border:1px solid #2c323b; border-radius:8px; padding:6px }
QCheckBox { spacing:8px }
QLabel#title { font-size:22px; font-weight:600 }
QLabel#status { background:#1d2128; border-radius:10px; padding:14px; font-size:15px }
QWidget#row, QWidget#row QLabel { background:transparent }
QPushButton#gear { padding:0; font-family:'Segoe UI Symbol'; font-size:20px }
QLabel#dim { color:#9aa3ae; font-size:12px }
"""


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart(on=None):
    """Start with Windows: read it, or set it. Only the user's own check box ever sets it."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        if on:
            winreg.SetValueEx(k, "PCRemote", 0, winreg.REG_SZ, f'"{sys.executable}" --hidden')
        elif on is False and autostart():
            winreg.DeleteValue(k, "PCRemote")
        try:
            return sys.executable.lower() in winreg.QueryValueEx(k, "PCRemote")[0].lower()
        except OSError:
            return False


class Banner(QtWidgets.QLabel):
    """Small always-visible note while a phone is connected. Clicks go through it, and the phone doesn't see it."""

    def __init__(self):
        super().__init__(None, QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.Tool
                         | QtCore.Qt.WindowTransparentForInput | QtCore.Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        self.setStyleSheet("background:#1b7f4b;color:white;padding:4px 14px;font:600 13px 'Segoe UI'")
        self.setWindowOpacity(0.85)

    def show_for(self, name):
        self.setText(f"\u25cf  {name} is controlling this PC")
        self.adjustSize()
        g = QtWidgets.QApplication.primaryScreen().geometry()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y())
        # 0x11 = leave it out of screen capture (Windows 10 2004+; on older ones it just shows on the phone too)
        ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(int(self.winId())), 0x11)
        self.show()


# The code typed while the keyboard is still set to Hebrew: the letter printed on the same key.
HEBREW = str.maketrans("\u05e9\u05e0\u05d1\u05d2\u05e7\u05db\u05e2\u05d9\u05df\u05d7\u05dc\u05da\u05e6\u05de\u05dd\u05e4/\u05e8\u05d3\u05d0\u05d5\u05d4'\u05e1\u05d8\u05d6", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


class PairDialog(QtWidgets.QDialog):
    def __init__(self, req, parent):
        super().__init__(parent, QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.WindowTitleHint | QtCore.Qt.WindowCloseButtonHint)
        self.req, self.tries, self.accepted_ = req, 3, False
        self.setWindowTitle("Pair a phone")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        t = QtWidgets.QLabel(textFormat=QtCore.Qt.PlainText, wordWrap=True)
        t.setText(f"\u201c{req.name}\u201d ({req.ip}) wants to see and control this PC.\n\n"
                  + (f"If that is your phone, type the {len(req.code)} {'digits' if req.code.isdigit() else 'letters and numbers'} it shows. If not, press No." if req.ask_code
                     else "Is that your phone, and did you just tap this PC on it?"))
        self.edit = QtWidgets.QLineEdit(alignment=QtCore.Qt.AlignCenter, maxLength=60)
        self.edit.setFont(QtGui.QFont("Consolas"))
        self.edit.setStyleSheet(f"font-size:{30 if len(req.code) <= 12 else 20}px;font-family:Consolas")
        self.edit.setMinimumWidth(300)
        self.edit.textChanged.connect(self.typed)
        self.note = QtWidgets.QLabel("")
        self.note.setStyleSheet("color:#ffaa50")
        no = QtWidgets.QPushButton("No", autoDefault=False)
        no.clicked.connect(self.reject)
        yes = QtWidgets.QPushButton("Allow", autoDefault=False)
        yes.clicked.connect(self.yes)
        self.trust = QtWidgets.QCheckBox("Don't ask this phone again")
        for w in (t, self.edit, self.note, self.trust, no) if req.ask_code else (t, self.trust, no, yes):
            lay.addWidget(w)
        self.finished.connect(lambda _: req.answer(self.accepted_, self.trust.isChecked()))
        self.timer = QtCore.QTimer(self, interval=300, timeout=lambda: req.gone and self.reject())
        self.timer.start()

    def yes(self):
        self.accepted_ = True
        self.accept()

    def typed(self, text):
        d = "".join(c for c in text.upper().translate(HEBREW) if c in server.DIGITS + server.LETTERS)
        if len(d) < len(self.req.code):
            return
        if d == self.req.code:
            self.yes()
            return
        self.tries -= 1
        if not self.tries:
            self.reject()
            return
        self.note.setText("That is not the code on the phone. Try again.")
        self.edit.clear()


class Main(QtWidgets.QWidget):
    state = QtCore.pyqtSignal(str)
    pair = QtCore.pyqtSignal(object)
    clip = QtCore.pyqtSignal(object, object)

    def __init__(self, st, **ports):
        super().__init__()
        self.st, self.dialog = st, None
        self.banner = Banner()
        self.setWindowTitle("PC Remote")
        self.setStyleSheet(STYLE)
        self.state.connect(self.on_state)
        self.pair.connect(self.on_pair)
        self.clip.connect(self.on_clip)

        both = QtWidgets.QHBoxLayout(self)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(0)
        both.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)  # the window always fits what is in it
        main, self.adv = QtWidgets.QWidget(), QtWidgets.QWidget()
        main.setFixedWidth(400)
        self.adv.setFixedWidth(360)
        both.addWidget(main)
        both.addWidget(self.adv)
        lay = QtWidgets.QVBoxLayout(main)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(9)
        lay.addWidget(QtWidgets.QLabel("PC Remote", objectName="title"))
        self.status = QtWidgets.QLabel(objectName="status", wordWrap=True, textFormat=QtCore.Qt.PlainText)
        lay.addWidget(self.status)
        self.off = QtWidgets.QPushButton("Disconnect the phone", clicked=self.disconnect_phone)
        lay.addWidget(self.off)

        lay.addWidget(QtWidgets.QLabel("Phones that may connect", objectName="dim"))
        self.list = QtWidgets.QListWidget(selectionMode=QtWidgets.QAbstractItemView.NoSelection, focusPolicy=QtCore.Qt.NoFocus)
        self.list.setFixedHeight(158)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda it: self.edit_phone(it.data(QtCore.Qt.UserRole)))
        lay.addWidget(self.list)
        lay.addWidget(QtWidgets.QLabel("\u2699  what that phone may do, and if it needs the code", objectName="dim", wordWrap=True))
        self.phone_window()

        form = QtWidgets.QFormLayout()
        self.quality = self.combo({**{k: k for k in capture.QUALITY}, "Custom (see Advanced)": "custom"}, "quality")
        self.quality.currentIndexChanged.connect(lambda _: self.show_custom())
        form.addRow("Picture", self.quality)
        form.addRow("Smoothness", self.combo({"60 fps": 60, "45 fps": 45, "30 fps (lighter)": 30, "20 fps": 20, "15 fps (lightest)": 15}, "fps"))
        mons = {f"{i + 1}: {g[2]}x{g[3]}": n for i, (n, g) in enumerate(capture.monitors().items())}
        if len(mons) > 1:
            form.addRow("Screen", self.combo(mons, "screen"))
        lay.addLayout(form)
        self.adv_btn = QtWidgets.QPushButton("Advanced settings  \u25b8", clicked=lambda: self.show_advanced(self.adv.isHidden()))
        lay.addWidget(self.adv_btn)
        outer = lay
        lay = QtWidgets.QVBoxLayout(self.adv)
        lay.setContentsMargins(4, 18, 20, 18)
        lay.setSpacing(12)
        lay.addWidget(QtWidgets.QLabel("Advanced settings", objectName="title"))
        form = self.code_form = QtWidgets.QFormLayout()
        self.code = self.combo({"New code each time (safest)": "digits", "My own code": "own", "No code, just ask me": "none"}, "code")
        self.code.currentIndexChanged.connect(self.show_code)
        form.addRow("Pairing", self.code)
        self.digits = QtWidgets.QSpinBox(minimum=store.DIGITS[0], maximum=store.DIGITS[-1], value=st.s["digits"])
        self.digits.valueChanged.connect(lambda n: self.set_code("digits", n))
        form.addRow("Length", self.digits)
        self.letters = QtWidgets.QCheckBox("Letters too, not only digits", checked=st.s["letters"])
        self.letters.clicked.connect(lambda on: self.set_code("letters", on))
        form.addRow("Use", self.letters)
        self.own = QtWidgets.QLineEdit(st.own_code(), maxLength=64, placeholderText="any letters, numbers, signs")
        self.own.textChanged.connect(self.set_own)
        form.addRow("My code", self.own)
        lay.addLayout(form)
        self.code_note = QtWidgets.QLabel(objectName="dim", wordWrap=True)
        lay.addWidget(self.code_note)
        self.pairing = QtWidgets.QCheckBox("Let new phones pair", checked=st.s["pairing"])
        self.pairing.clicked.connect(self.set_pairing)
        lay.addWidget(self.pairing)
        self.show_label = QtWidgets.QCheckBox("Show the green label while a phone is connected", checked=st.s["banner"])
        self.show_label.clicked.connect(self.set_label)
        lay.addWidget(self.show_label)
        self.custom_form = QtWidgets.QFormLayout()
        self.custom = [
            ("Resolution", self.combo({"540p": 540, "720p": 720, "900p": 900, "1080p": 1080, "1440p": 1440, "Full": 10000}, "height")),
            ("Most data", self.combo({f"{n} Mbit/s": n for n in (2, 4, 6, 10, 15, 25, 40, 60)}, "mbps")),
            ("Sharpness", self.combo({"Softer (less data)": 27, "Normal": 21, "Sharp": 17, "Very sharp": 13}, "sharp"))]
        for label, box in self.custom:
            self.custom_form.addRow(label, box)
        lay.addLayout(self.custom_form)
        self.auto = QtWidgets.QCheckBox("Start with Windows", checked=autostart(), enabled=bool(getattr(sys, "frozen", False)))
        self.auto.clicked.connect(self.set_auto)
        lay.addWidget(self.auto)
        lay.addStretch()
        lay = outer
        self.adv.hide()
        self.show_code()
        self.show_custom()

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QPushButton("Hide (keep running)", clicked=self.hide_window))
        row.addWidget(QtWidgets.QPushButton("Quit", clicked=self.close))
        lay.addLayout(row)
        self.ip = QtWidgets.QLabel(objectName="dim", alignment=QtCore.Qt.AlignCenter, wordWrap=True)
        lay.addWidget(self.ip)

        self.tray = QtWidgets.QSystemTrayIcon(QtWidgets.QApplication.windowIcon(), self, toolTip="PC Remote")
        menu = self.menu = QtWidgets.QMenu()
        menu.addAction("Open PC Remote", self.open_window)
        self.tray_off = menu.addAction("Disconnect the phone", self.disconnect_phone)
        menu.addSeparator()
        menu.addAction("Quit", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: why == QtWidgets.QSystemTrayIcon.Trigger and self.open_window())

        self.srv = server.Server(st, self.config, self.state.emit, self.pair.emit,
                                 lambda c, t: self.clip.emit(c, t), **ports)
        self.on_state("")
        self.net = QtCore.QTimer(self, interval=10000, timeout=self.show_ip)
        self.net.start()
        self.speed = QtCore.QTimer(self, interval=1000, timeout=self.show_speed)
        self.speed.start()

    def phone_window(self):
        """Settings of one phone, opened by its gear. Every change counts at once."""
        self.editing = None
        d = self.phone = QtWidgets.QDialog(self, QtCore.Qt.WindowTitleHint | QtCore.Qt.WindowCloseButtonHint)
        d.setWindowTitle("Phone settings")
        d.setFixedWidth(380)
        d.finished.connect(lambda _: self.edit_phone(None))
        lay = QtWidgets.QVBoxLayout(d)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(11)
        self.phone_name = QtWidgets.QLabel(objectName="title", wordWrap=True, textFormat=QtCore.Qt.PlainText)
        self.phone_last = QtWidgets.QLabel(objectName="dim")
        lay.addWidget(self.phone_name)
        lay.addWidget(self.phone_last)
        self.trust = QtWidgets.QCheckBox("Never ask this phone for a code")
        self.trust.clicked.connect(self.set_trust)
        lay.addWidget(self.trust)
        lay.addWidget(QtWidgets.QLabel("Only for this phone: it connects right away, with no code and no Allow button. "
                                       "Whoever holds it can then control this PC.", objectName="dim", wordWrap=True))
        lay.addWidget(QtWidgets.QLabel("This phone may", objectName="dim"))
        self.perms = {}
        for k, label in store.PERMS.items():
            b = self.perms[k] = QtWidgets.QCheckBox(label)
            b.clicked.connect(lambda on, k=k: self.editing and self.srv.allow(self.editing, k, on))
            lay.addWidget(b)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QPushButton("Rename", autoDefault=False, clicked=self.rename))
        row.addWidget(QtWidgets.QPushButton("Remove", autoDefault=False, clicked=self.remove))
        row.addWidget(QtWidgets.QPushButton("Done", default=True, clicked=d.accept))
        lay.addLayout(row)

    def edit_phone(self, i):
        self.editing = i if i in self.st.phones() else None
        if not self.editing:
            self.phone.hide()
            return
        last = self.st.last(i)
        self.phone_name.setText(self.st.phones()[i])
        self.phone_last.setText(f"Last here {last}" if last else "Not connected yet")
        self.trust.setChecked(self.st.trusted(i))
        for k, b in self.perms.items():
            b.setChecked(self.st.allowed(i, k))
        self.phone.show()

    def set_trust(self, on):
        self.st.set(self.editing, trust=on)
        self.show_phones()

    def show_phones(self):
        """The list: name, what is special about it, gear."""
        self.list.clear()
        self.gears = {}
        for i, n in self.st.phones().items():
            about = [f"last here {self.st.last(i)}"] if self.st.last(i) else []
            if self.st.trusted(i):
                about.append("never needs a code")
            row = QtWidgets.QWidget(objectName="row")
            row.setFixedSize(326, 46)  # leaves room for the scroll bar
            lay = QtWidgets.QHBoxLayout(row)
            lay.setContentsMargins(8, 2, 4, 2)
            text = QtWidgets.QVBoxLayout()
            text.setSpacing(0)
            for label in (QtWidgets.QLabel(n, textFormat=QtCore.Qt.PlainText, toolTip=n), QtWidgets.QLabel("  \u00b7  ".join(about), objectName="dim")):
                label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)  # a long name must not push the gear away
                text.addWidget(label)
            lay.addLayout(text, 1)
            gear = self.gears[i] = QtWidgets.QPushButton("\u2699", objectName="gear", toolTip="Settings of this phone")
            gear.setAccessibleName(f"Settings of {n}")
            gear.setFixedSize(38, 38)
            gear.clicked.connect(lambda _, i=i: self.edit_phone(i))
            lay.addWidget(gear)
            it = QtWidgets.QListWidgetItem()
            it.setData(QtCore.Qt.UserRole, i)
            it.setSizeHint(QtCore.QSize(326, 48))
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
        if self.editing:
            self.edit_phone(self.editing)

    def combo(self, options, key):
        c = QtWidgets.QComboBox()
        c.addItems(list(options))
        values = list(options.values())
        c.setCurrentIndex(values.index(self.st.s[key]) if self.st.s[key] in values else 0)

        def change(i):  # a running stream notices by itself
            self.st.s[key] = values[i]
            self.st.save()
        c.currentIndexChanged.connect(change)
        return c

    def show_advanced(self, on):
        self.adv.setVisible(on)
        self.adv_btn.setText("Advanced settings  " + ("\u25c2" if on else "\u25b8"))

    def show_code(self, *_):
        m = self.st.s["code"]
        for field, on in ((self.digits, m == "digits"), (self.letters, m == "digits"), (self.own, m == "own")):
            field.setVisible(on)
            self.code_form.labelForField(field).setVisible(on)
        if m == "own":
            good = self.st.code_mode() == "own"
            t = ("Type this code on a new phone. Nobody has to be at the PC, so anyone on your Wi-Fi who knows it gets full "
                 "control. Longer is safer: 8 or more, not a common word." if good
                 else f"At least {store.MIN_CODE} characters. Until then a new code is made each time.")
        elif m == "none":
            t = "Careful: any device on your Wi-Fi can ask, and one click on Allow gives it full control. Press Allow only if you just tapped this PC on your phone."
        else:
            t = "The phone shows the code, you type it here. It is asked again after you leave the app, not when you only minimise it."
        self.code_note.setText(t)

    def set_code(self, key, value):
        self.st.s[key] = value
        self.st.save()

    def set_own(self, text):
        self.st.set_own_code(server.srp.clean(text))
        self.show_code()

    def show_custom(self):
        on = self.st.s["quality"] == "custom"
        for _, box in self.custom:
            box.setVisible(on)
            self.custom_form.labelForField(box).setVisible(on)
        if on and self.isVisible() and self.adv.isHidden():
            self.show_advanced(True)

    def set_label(self, on):
        self.st.s["banner"] = on
        self.st.save()
        self.on_state(self.srv.client.name if self.srv.client else "")

    def set_pairing(self, on):
        self.st.s["pairing"] = on
        self.st.save()

    def set_auto(self, on):
        try:
            autostart(on)
        except OSError as e:
            print("autostart:", e)
        self.auto.setChecked(autostart())

    def rename(self):
        i = self.editing
        name, ok = QtWidgets.QInputDialog.getText(self.phone, "Rename", "Name of this phone", text=self.st.phones().get(i, ""))
        if ok and name.strip():
            self.set_name(i, server.clean(name))

    def set_name(self, i, name):
        self.st.set(i, name=name)
        c = self.srv.client
        if c and c.id == i:
            c.name = name
        self.on_state(c.name if c else "")

    def show_speed(self):
        c = self.srv.client
        if c and c.streamer:
            n, last = c.streamer.stats["frames"], getattr(c, "last_n", 0)
            c.last_n = n
            slow = "  \u00b7  Wi-Fi is slow, picture made lighter" if c.streamer.level else ""
            self.status.setText(f"\u25cf  {c.name} is connected and controls this PC\n"
                                f"{n - last} pictures/s  \u00b7  {c.streamer.delay * 1000:.0f} ms to the phone{slow}")
        elif self.away and not self.srv.waiting():
            self.on_state("")

    def on_clip(self, c, text):
        """text None: send the PC's clipboard to phone c. Otherwise put text there and tell the waiting thread c."""
        board = QtWidgets.QApplication.clipboard()
        if text is None:
            t = board.text()
            if t:
                threading.Thread(target=self.srv.send_clip, args=(c, t), daemon=True).start()
        else:
            board.setText(text)
            c.set()

    def config(self):
        s, mons = self.st.s, capture.monitors()
        dev = s["screen"] if s["screen"] in mons else next(iter(mons))
        q = ((s["height"], s["mbps"], s["sharp"]) if s["quality"] == "custom"
             else capture.QUALITY.get(s["quality"], capture.QUALITY[store.DEFAULTS["quality"]]))
        return {"rect": mons[dev], "device": dev, "fps": s["fps"], "quality": q}

    def show_ip(self):
        self.ip.setText(f"This PC: {self.srv.name}  \u00b7  {', '.join(server.lan_ips()) or 'no network'}")

    def on_state(self, name):
        self.away = "" if name else self.srv.waiting()
        self.status.setText(f"\u25cf  {name} is connected and controls this PC" if name else
                            f"{self.away} is minimised. It can come back without the code, unless you press Disconnect." if self.away else
                            "Ready. Open PC Remote on your phone (same Wi-Fi) and tap this PC.")
        self.status.setStyleSheet("background:#1b7f4b" if name else "")
        self.off.setEnabled(bool(name or self.away))
        self.tray_off.setEnabled(bool(name or self.away))
        self.tray.setToolTip(f"PC Remote: {name} is connected" if name else "PC Remote")
        self.banner.show_for(name) if name and self.st.s["banner"] else self.banner.hide()
        self.show_phones()
        self.show_ip()

    def on_pair(self, req):
        self.dialog = PairDialog(req, None)
        self.dialog.setStyleSheet(STYLE)
        self.dialog.finished.connect(self.pair_done)
        self.dialog.show()
        self.dialog.activateWindow()
        self.dialog.edit.setFocus()

    def pair_done(self):
        # Let Qt delete it on this thread. Left to Python's garbage collector it could happen on another one: crash.
        self.dialog.timer.stop()
        self.dialog.deleteLater()
        self.dialog = None

    def disconnect_phone(self):
        self.srv.disconnect("Disconnected on the PC.")

    def remove(self):
        if self.editing:
            self.srv.forget(self.editing)
        self.on_state(self.srv.client.name if self.srv.client else "")

    def open_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_window(self):
        self.hide()
        self.tray.showMessage("PC Remote is still running", "Click its icon next to the clock to open or quit it.")

    def closeEvent(self, e):
        self.srv.stop()
        self.banner.hide()
        self.tray.hide()
        e.accept()
        QtWidgets.QApplication.quit()


def selftest(out):
    """PCRemote.exe --selftest result.txt : checks capture, encoder and crypto without any window or input."""
    try:
        name, r = next(iter(capture.monitors().items()))
        cfg = {"rect": r, "device": name, "fps": 60, "quality": capture.QUALITY["Medium (1080p)"]}
        got = []
        st = capture.Streamer(lambda: cfg, lambda *a: None, lambda d: (got.append(len(d)), st.ack()), lambda b: None)
        st.start()
        time.sleep(2)
        st.stop()
        st.join(3)
        assert store.unprotect(store.protect(b"x" * 32)) == b"x" * 32
        pcm = []
        snd = server.Sound(pcm.append)
        snd.start()
        time.sleep(1.5)
        snd.stop()
        snd.join(3)
        server.AESGCM(bytes(32)).encrypt(bytes(12), b"x", None)
        text = f"ok screen={r} frames={len(got)} bytes={sum(got)} dxgi={st.dxgi} error={st.error} sound={sum(map(len, pcm))}"
    except Exception as e:
        text = "FAILED " + repr(e)
    with open(out, "w") as f:
        f.write(text)


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        os._exit(0)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps)
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QtGui.QIcon(os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icon.png")))
    try:
        w = Main(store.Store())
    except OSError as e:
        print("cannot start:", e)
        QtWidgets.QMessageBox.information(None, "PC Remote", "PC Remote is already running. Look for its icon next to the clock.")
        os._exit(1)
    w.tray.show()
    if "--hidden" not in sys.argv:
        w.show()
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x8000)  # stay smooth while a game keeps the PC busy
    code = app.exec_()
    os._exit(code)  # skip interpreter teardown: the capture library must not be released (see Grabber)
