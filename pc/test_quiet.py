"""Like test_e2e.py, but usable while somebody works on the PC: windows stay hidden, input is only recorded.

  venv\\Scripts\\python test_quiet.py <java classpath>
"""
import os
import subprocess
import sys
import tempfile

from test_e2e import Phone, QtCore, QtWidgets, check, inject, pcapp, results, spin, store, until

HIDDEN = QtCore.Qt.WA_DontShowOnScreen


class Recorder(inject.Injector):
    log = []

    def emit(self, items):
        for i in items:
            self.log.append(("m", i.mi.flags, i.mi.dx, i.mi.dy) if i.type == 0 else ("k", i.ki.vk, i.ki.scan, i.ki.flags))


class Board:
    value = "from the PC"

    def text(self): return self.value
    def setText(self, t): Board.value = t


def main():
    qt = QtWidgets.QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    pcapp.QtWidgets.QApplication.clipboard = staticmethod(lambda: Board())
    show = pcapp.PairDialog.show
    pcapp.PairDialog.show = lambda d: (d.setAttribute(HIDDEN), show(d))
    pcapp.PairDialog.activateWindow = lambda d: None
    folder = tempfile.mkdtemp()
    st = store.Store(folder)
    w = pcapp.Main(st, port=47831, beacon_port=47832)
    w.banner.setAttribute(HIDDEN); w.phone.setAttribute(HIDDEN)
    w.srv.injector, log = Recorder, Recorder.log
    ph = Phone(sys.argv[1], os.devnull, pcapp.server.lan_ips()[0])
    up = lambda: until(lambda: w.dialog)
    # a message the phone answers only after everything before it was handled
    def did(*cmds):
        log.clear()
        for c in cmds:
            ph.do(c)
        spin(0.4)
        return list(log)
    try:
        ph.do("find"); check("discovery", ph.wait("found").startswith(w.srv.name))
        for n, abc in ((4, False), (10, False), (13, False), (5, True), (20, True)):
            w.digits.setValue(n); w.letters.isChecked() == abc or w.letters.click(); ph.do("connect"); c = ph.wait("code"); up()
            check(f"code of {n}" + (" with letters" if abc else ""), len(c) == n and c == w.dialog.req.code and (abc or c.isdigit()), c)
            w.dialog.reject(); check("refused", "cancelled" in ph.wait("end")); w.srv.ignore.clear()
        heb = {v: k for k, v in pcapp.HEBREW.items()}
        ph.do("connect"); c = ph.wait("code"); up(); w.dialog.edit.setText("".join(chr(heb[ord(x)]) if ord(x) in heb else x for x in c)[:9] + " " + c[9:].lower())
        ph.wait("paired"); check("typed small, with a space, on a Hebrew keyboard", len(st.phones()) == 1); w.srv.forget("07" * 16); ph.wait("end"); ph.do("connect"); ph.wait("forgotten"); ph.wait("end")
        w.digits.setValue(6); w.letters.click()
        st.s["code"] = "none"; ph.do("connect"); ph.wait("askallow"); up()
        check("no code: PC asks", not w.dialog.req.ask_code and not st.phones()); w.dialog.reject(); ph.wait("end"); w.srv.ignore.clear()
        ph.do("connect"); ph.wait("askallow"); up(); w.dialog.yes(); ph.wait("paired"); ph.wait("video"); check("Allow pairs", len(st.phones()) == 1)
        w.srv.forget("07" * 16); ph.wait("end"); ph.do("connect"); ph.wait("forgotten"); ph.wait("end")
        w.code.setCurrentIndex(1); check("empty own code falls back to digits", st.code_mode() == "digits")
        w.own.setText("abc"); check("too short falls back", st.code_mode() == "digits")
        own = "p\u00e4ss \u05e9\u05dc\u05d5\u05dd #1!"; w.own.setText(own)
        check("own code hidden in the file", st.own_code() == own and own not in open(st.file, encoding="utf8").read())
        ph.do("connect"); check("own code asked", ph.wait("askcode") == "false" and not w.dialog)
        ph.do("give nope"); check("wrong own code", ph.wait("askcode") == "true" and not st.phones())
        ph.do("give " + own); ph.wait("paired"); ph.wait("config"); check("own code pairs", len(st.phones()) == 1 and w.srv.wrong == 0)
        w.srv.forget("07" * 16); ph.wait("end"); ph.do("connect"); ph.wait("forgotten"); ph.wait("end"); ph.do("connect"); ph.wait("askcode")
        for _ in range(5):
            ph.do("give guess"); last = ph.wait("")
            while last.startswith(("status", "lost")):
                last = ph.wait("")
        ph.do("give " + own); check("guessing gets locked", "Too many" in ph.wait("end") and not st.phones()); w.srv.locked_until = 0; w.srv.wrong = 0
        w.code.setCurrentIndex(0)
        w.pairing.click(); ph.do("connect")
        check("new phones turned off", "New phones are turned off" in ph.wait("end") and not w.dialog); w.pairing.click()
        ph.do("connect"); c = ph.wait("code"); up(); w.dialog.edit.setText("x" + "%06d" % ((int(c) + 1) % 10**6))
        check("wrong digits", w.dialog and not st.phones()); w.dialog.edit.setText(c); ph.wait("paired")
        check("streaming", ph.wait("config")); check("phone knows the pointer", ph.wait("pointer"))

        r = did("rel 20 -10"); check("plain movement for games", r == [("m", 1, 20, -10)], r)
        r = did("button L down 128 0 0", "button L up 128 0 0"); check("click without moving", [x[1] for x in r] == [2, 4], r)
        r = did("button R down 0 .5 .5", "button R up 0 .5 .5"); check("right click", [x[1] for x in r] == [0xC001, 8, 0xC001, 16], r)
        r = did("key af 0"); check("volume key", [x[1] for x in r] == [0xAF, 0xAF], r)
        r = did("copy"); check("copy", ph.wait("clip") == "from the PC" and [x[1] for x in r] == [0x11, 0x43, 0x43, 0x11], r)
        r = did("paste \u05e9\u05dc\u05d5\u05dd"); check("paste", Board.value == "\u05e9\u05dc\u05d5\u05dd" and [x[1] for x in r] == [0x11, 0x56, 0x56, 0x11], r)

        pid = "07" * 16; spin(.1); w.gears[pid].click(); check("gear opens this phone", w.phone.isVisible() and w.editing == pid and not w.trust.isChecked())
        tests = {"type": ("text a", "key 25 0", "char a 1"), "mouse": ("move .5 .5", "button L down 0 .5 .5", "scroll 0 -120", "rel 5 5"), "clip": ("copy", "paste no")}
        for k, cmds in tests.items():
            box = w.perms[k]
            check(f"{k} box on", box.isEnabled() and box.isChecked())
            ph.drain(); box.click(); ph.wait("allowed"); check(f"{k} off", not did(*cmds) and Board.value != "no")
            box.click(); ph.wait("allowed"); check(f"{k} back on", did(cmds[0]))
        did("button L down 0 .5 .5"); w.perms["mouse"].click(); ph.wait("allowed")
        check("button let go when the mouse is turned off", any(x[1] == 4 for x in did("move .1 .1"))); w.perms["mouse"].click()
        ph.drain(); w.perms["see"].click(); ph.wait("allowed"); spin(0.9); ph.do("frames"); a = ph.wait("frames"); spin(0.7); ph.do("frames"); b = ph.wait("frames")
        check("screen off: no picture leaves the PC", a == b, (a, b)); w.perms["see"].click(); ph.wait("config"); spin(0.6)
        ph.do("frames"); check("screen back on", int(ph.wait("frames")) > int(b))

        # sound: a tone far too quiet to hear, unless the PC is playing something anyway
        ph.do("sounds"); check("no sound unless asked", ph.wait("sounds") == "0")
        tone = subprocess.Popen(["ffplay", "-v", "quiet", "-nodisp", "-autoexit", "-f", "lavfi", "-i", "sine=f=300:d=8,volume=0.004"])
        ph.do("sound 1"); check("sound reaches the phone", int(ph.wait("sound ", 6)) > 0)
        ph.do("sounds"); a = int(ph.wait("sounds")); spin(1); ph.do("sounds"); b = int(ph.wait("sounds"))
        check("at the right speed", 170_000 < b - a < 215_000, b - a)
        ph.drain(); w.perms["sound"].click(); ph.wait("allowed"); spin(0.2); ph.do("sounds"); a = ph.wait("sounds"); spin(0.5); ph.do("sounds")
        check("sound off on the PC", a == ph.wait("sounds")); w.perms["sound"].click(); ph.wait("allowed"); ph.do("sound 0"); tone.kill()

        st.s.update(quality="custom", height=540, mbps=4, sharp=27); ph.drain(); c = ph.wait("config").split()
        check("custom picture", c[2:4] == ["960", "540"], c); st.s["quality"] = "Medium (1080p)"; ph.wait("config")
        w.show_label.click(); check("label can be hidden", not w.banner.isVisible()); w.show_label.click(); check("label back", w.banner.isVisible())

        ph.do("stats"); check("speed shown", until(lambda: w.srv.client.stats.get("test") == 1 and "pictures/s" in w.status.text()), w.status.text().replace("\n", " | ").encode("ascii", "replace").decode())
        s = w.srv.client.streamer; n0 = s.stats["frames"]; ph.do("slow 90"); ok = until(lambda: s.level >= 1, 9)
        check("lighter picture on slow Wi-Fi", ok, f"level {s.level}, {s.delay * 1000:.0f} ms"); ph.do("slow 0")
        check("and full quality again", until(lambda: s.level == 0, 40), f"{s.delay * 1000:.0f} ms, error {s.error}")
        pid = "07" * 16
        w.set_name(pid, "Kitchen phone"); w.perms["clip"].click()
        back = lambda: (ph.do("close"), ph.wait("closed"), until(lambda: not w.srv.client), ph.drain(), ph.do("connect"))
        back(); c = ph.wait("code"); up(); check("asks again each time", not w.srv.client); w.dialog.edit.setText(c); ph.wait("config")
        check("name and permissions stay", "Kitchen phone" in w.status.text() and not st.allowed(pid, "clip") and w.phone_last.text().startswith("Last here") and len(st.phones()) == 1)
        away = lambda: (ph.do("minimise"), ph.wait("closed"), until(lambda: not w.srv.client), ph.drain())
        w.srv.dropped.clear()
        for _ in range(2):
            away(); check("minimised", until(lambda: "minimised" in w.status.text()) and w.off.isEnabled()); ph.do("connect"); ph.wait("config"); check("comes back without the code", not w.dialog)
        away(); ph.do("fresh"); ph.do("connect"); c = ph.wait("code"); up(); check("closed after minimising: asks", not w.srv.client); w.dialog.edit.setText(c); ph.wait("config")
        away(); w.disconnect_phone(); check("disconnected while minimised", "Ready" in w.status.text() and not w.off.isEnabled())
        ph.do("connect"); c = ph.wait("code"); up(); w.dialog.edit.setText(c); ph.wait("config")
        away(); w.srv.paused[pid] = 0; ph.do("connect"); c = ph.wait("code"); up(); check("too long ago: asks", True); w.dialog.edit.setText(c); ph.wait("config")
        w.srv.client.ch.sock.close(); ph.drain(); ph.wait("config"); check("a Wi-Fi drop does not ask", not w.dialog)
        st.s["pairing"] = False; back(); c = ph.wait("code"); up(); check("known phone may give the code though new ones are off", True)
        w.dialog.trust.click(); w.dialog.edit.setText(c); ph.wait("config"); st.s["pairing"] = True
        back(); ph.wait("config"); check("don't ask again", st.trusted(pid) and w.trust.isChecked() and not w.dialog)
        ph.drain(); w.disconnect_phone(); check("disconnected, and stays so", "Disconnected on the PC" in ph.wait("end")); spin(1); check("really", not w.srv.client)
        ph.do("connect"); ph.wait("config"); w.trust.click(); w.disconnect_phone(); ph.wait("end"); ph.drain(); ph.do("connect"); ph.wait("code"); up(); check("unticked: asks again", not st.trusted(pid)); w.dialog.reject(); ph.wait("end")
        w.srv.ignore.clear()
        for i in ("cc", "dd", "ee"): st.add(i * 16, "A phone with a very long name, 40 letters!", b"y" * 32)
        w.show_advanced(False); w.on_state(""); spin(.1); g = w.gears["cc" * 16]; spot = g.mapTo(w.list, g.rect().topRight()).x(); name = g.parent().findChild(QtWidgets.QLabel).width()
        check("name and gear in view, also with a long name", 270 < spot < 345 and name > 200, (spot, name)); w.grab().save(os.path.join(folder, "many.png"))
        for i in ("cc", "dd", "ee"): w.srv.forget(i * 16)
        st.add("bb" * 16, "Tablet", b"y" * 32); w.on_state(""); w.gears["bb" * 16].click(); check("other gear, other phone", w.phone_name.text() == "Tablet" and all(b.isChecked() for b in w.perms.values()))
        w.perms["type"].click(); w.trust.click(); check("only that phone changes", st.trusted("bb" * 16) and not st.trusted(pid) and st.allowed(pid, "type") and not st.allowed("bb" * 16, "type"))
        ph.do("connect"); ph.wait("code"); up(); check("the first one is still asked", True); w.dialog.reject(); ph.wait("end"); w.srv.ignore.clear()
        w.remove(); check("removed only that one", list(st.phones()) == [pid] and not w.phone.isVisible())
        w.gears[pid].click(); w.trust.click(); ph.do("connect"); ph.wait("config"); check("no code for this one", not w.dialog)
        w.phone.accept(); check("Done closes it", not w.phone.isVisible() and w.editing is None); w.gears[pid].click()
        w.remove(); check("removed", "removed" in ph.wait("end") and not st.phones())
    finally:
        if len(st.phones()) == 0:
            for i, n in (("aa", "My phone"), ("bb", "Tablet")):
                st.add(i * 16, n, b"x" * 32); st.seen(i * 16)
            st.set("aa" * 16, trust=True); w.on_state(""); w.edit_phone("aa" * 16); spin(.1); w.phone.grab().save(os.path.join(folder, "phone.png"))
        w.srv.name = "MY-PC"; pcapp.server.lan_ips = lambda: ["192.168.1.20"]; w.show_ip(); w.show_advanced(True); w.code.setCurrentIndex(0); w.letters.click(); w.digits.setValue(8); spin(.1); w.adjustSize()
        w.grab().save(os.path.join(folder, "window.png")); w.quality.setCurrentIndex(w.quality.count() - 1); spin(.1); w.grab().save(os.path.join(folder, "custom.png")); print("files in", folder)
        ph.p.kill(); w.close(); spin(0.3)
    print("ALL OK" if all(results) else "SOME FAILED", f"{sum(results)}/{len(results)}", flush=True)
    os._exit(not all(results))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(2)
