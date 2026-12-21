"""LAN side: discovery beacon, pairing, encrypted connection.

After TCP connect (the PC always plays the "server" role, whoever dialled):
  PC -> phone    "PCR1" + u16 length + json {id, name, digits, letters, mode, v} + nonceS[16] + ecdhS[65]
Paired phone:
  phone -> PC    1 (or 4 = "I was only minimised", v3) + phoneId[16] + nonceC[16] + ecdhC[65] + HMAC(key, "client" + T)
  PC -> phone    1 + HMAC(key, "server" + T)     or 0 = "I don't know this phone",
                 6 = "I do, but its owner wants the code each time": pair again. Not after a short Wi-Fi drop or minimising.
Pairing (needs a person at the PC):
  phone -> PC    2 + phoneId[16] + SHA256(nonceC + ecdhC) + u8 length + phone name
  PC -> phone    nonce2[16]
  phone -> PC    nonceC[16] + ecdhC[65]
  Both sides now work out the same code (4 to 20 digits, or letters too: the PC decides) from T. The phone shows them, the user types them on the PC.
  PC -> phone    1 + HMAC(key, "server" + T)     or 2 = refused, 3 = busy, 4 = new phones not allowed
  key = HMAC(ecdh secret, "pair" + T), remembered by both.
  With "No code" on the PC it is the same, but the PC only asks Allow or No.
Pairing with the user's own code (typed on the phone; nobody needed at the PC). S = SRP-6a secret, see srp.py:
  phone -> PC    3 + phoneId[16] + u8 length + phone name + srpA[384]
  PC -> phone    1 + salt[16] + srpB[384]        or 4 = new phones not allowed, 5 = too many wrong codes, wait
  phone -> PC    nonceC[16] + ecdhC[65] + HMAC(S, "client" + T)
  PC -> phone    1 + HMAC(key, "server" + T)     or 2 = wrong code;   key = HMAC(S, "pair" + ecdh secret + T)
T = SHA256 of everything sent before. Somebody in the middle ends up with different digits on the two sides, and
because the phone commits to its half first, cannot search for matching ones: one blind guess (in a million, with 6 digits).

Then records: u32 length + AES-256-GCM(type byte + payload), nonce = record counter, one key per direction,
made from the pairing key AND this connection's ECDH, so recorded traffic stays secret even if a key leaks.
PC sends 1=config json, 2=video, 3=ping, 4=screen blocked (u8), 5=goodbye (text), 6=pointer shape (hot x, hot y i16,
w, h u8, zlib rgba), 7=pointer (u8 flags: 1 on this screen, 2 shown; x, y u16), 8=permissions json, 9=clipboard text,
10=sound (48 kHz stereo 16-bit little endian).
Phone sends 10=ack, 11=need keyframe, 12=bye (payload 1 = only minimised), 3=ping reply, 13=stats json, 14=copy (Ctrl+C, then send me the clipboard),
15=paste this text, 16=sound on/off (u8), 20..26=input (see inject.py). What a phone may do is checked here, for every message.
"""
import ctypes
import hashlib
import hmac
import ipaddress
import json
import os
import select
import socket
import struct
import threading
import time
import zlib

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import inject
import srp
from sound import Sound
from capture import Pointer, Streamer
from store import PERMS

PORT, BEACON_PORT = 47821, 47822
VERSION = 3
CONFIG, VIDEO, PING, BLOCKED, GOODBYE, SHAPE, POINTER, ALLOWED, CLIP, SOUND = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
ACK, KEYFRAME, BYE, STATS, COPY, PASTE, WANT_SOUND = 10, 11, 12, 13, 14, 15, 16
PAIR_SECONDS = 120
DROP_SECONDS = 120  # back within this time after a lost connection: no code
PAUSE_SECONDS = 12 * 3600  # the same for an app that was minimised, not left
DIGITS, LETTERS = "0123456789", "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without the ones that look alike


def make_code(t, n, letters):
    """The code both sides work out from T. Up to 10 digits: as in version 2."""
    h = hashlib.sha256(b"code" + t).digest()
    v, abc, out = int.from_bytes(h if letters or n > 10 else h[:8], "big"), LETTERS if letters else DIGITS, ""
    for _ in range(n):
        v, i = divmod(v, len(abc))
        out = abc[i] + out
    return out


def mac(key, *parts):
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


def lan_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # sends nothing, just asks which interface is the default
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
        if ip not in ips:
            ips.append(ip)
    return [ip for ip in ips if is_local(ip) and not ip.startswith(("127.", "169.254."))]


def is_local(ip):
    """Home network addresses only: even a forwarded router port would not let the internet in."""
    a = ipaddress.ip_address(ip)
    return a.is_private or a.is_loopback


def clean(name):
    return "".join(c for c in name if c.isprintable())[:40].strip() or "Phone"


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("closed")
        buf += part
    return bytes(buf)


class Channel:
    def __init__(self, sock, k_tx, k_rx):
        self.sock, self.tx, self.rx = sock, AESGCM(k_tx), AESGCM(k_rx)
        self.ntx = self.nrx = 0
        self.lock = threading.Lock()

    def send(self, kind, payload=b""):
        with self.lock:
            ct = self.tx.encrypt(self.ntx.to_bytes(12, "big"), bytes([kind]) + payload, None)
            self.ntx += 1
            self.sock.sendall(struct.pack(">I", len(ct)) + ct)

    def recv(self):
        n = struct.unpack(">I", recv_exact(self.sock, 4))[0]
        if not 17 <= n <= 1 << 20:
            raise ConnectionError("bad record")
        pt = self.rx.decrypt(self.nrx.to_bytes(12, "big"), recv_exact(self.sock, n), None)
        self.nrx += 1
        return pt[0], pt[1:]


class PairRequest:
    """Handed to the window: it asks the user for the digits on the phone and calls answer()."""

    def __init__(self, name, ip, code, ask_code):
        self.name, self.ip, self.code, self.ask_code = name, ip, code, ask_code
        self.done, self.ok, self.gone, self.trust = threading.Event(), False, False, False

    def answer(self, ok, trust=False):
        self.ok, self.trust = ok, trust
        self.done.set()


class Client:
    def __init__(self, ch, phone_id, name):
        self.ch, self.id, self.name = ch, phone_id, name
        self.streamer = self.pointer = None
        self.stats = {}
        self.leaving, self.gone = False, threading.Event()
        self.sound, self.want_sound, self.lock = None, False, threading.Lock()

    def set_sound(self, allowed):
        with self.lock:
            on = allowed and self.want_sound and not self.leaving
            if on and not self.sound:
                self.sound = Sound(lambda d: self.ch.send(SOUND, d))
                self.sound.start()
            elif not on and self.sound:
                self.sound.stop()
                self.sound = None

    def close(self):
        self.want_sound = False
        self.set_sound(False)
        if self.streamer:
            self.streamer.stop()
        if self.pointer:
            self.pointer.running = False
        try:
            self.ch.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Server:
    """cfg() -> stream settings. on_state(phone name or "") and on_pair(PairRequest) come from worker threads."""

    def __init__(self, store, cfg, on_state, on_pair, on_clip, port=PORT, beacon_port=BEACON_PORT, name=None):
        self.store, self.cfg, self.on_state, self.on_pair = store, cfg, on_state, on_pair
        self.on_clip = on_clip  # (client, text to paste, or None = copy)
        self.port, self.beacon_port = port, beacon_port
        self.name = name or socket.gethostname()
        self.running = True
        self.lock = threading.Lock()
        self.client = None
        self.injector = inject.Injector
        self.slots = threading.BoundedSemaphore(16)  # connections that have not proved who they are
        self.pairing = threading.Lock()              # one question on the screen at a time
        self.dropped = {}                            # phone id -> until when it may return without the code
        self.paused = {}                             # phone id -> until when its minimised app may return without the code
        self.again = {}                              # phone id -> until when it may give the code again
        self.ignore = {}                             # ip -> until when, after "No"
        self.wrong, self.locked_until = 0, 0.0       # own code: guesses get slower and slower
        self.dialing = False
        self.lsock = socket.socket()
        # On Windows SO_REUSEADDR would let another program share (steal) the port.
        self.lsock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.lsock.bind(("0.0.0.0", port))
        self.lsock.listen(8)
        for f in (self._accept, self._beacon, self._pinger):
            threading.Thread(target=f, daemon=True).start()

    # -- used by the window
    def stop(self):
        self.disconnect("PC Remote was closed on the PC.")
        self.running = False
        self.lsock.close()

    def disconnect(self, why, phone_id=None):
        with self.lock:
            c = self.client
            for i in [phone_id] if phone_id else list(self.paused):
                self.paused.pop(i, None)
            if c and phone_id not in (None, c.id):
                return
            if not c:
                self.on_state("")
                return
            self.client = None
            self.dropped.pop(c.id, None)
        self._goodbye(c, why)
        self.on_state("")

    def waiting(self):
        """Name of a phone whose app is only minimised, or ""."""
        now, names = time.monotonic(), self.store.phones()
        return next((names[i] for i, t in reversed(list(self.paused.items())) if t > now and i in names), "")

    def forget(self, phone_id):
        self.store.remove(phone_id)
        self.disconnect("This phone was removed on the PC.", phone_id)

    def allow(self, phone_id, what, on):
        self.store.allow(phone_id, what, on)
        c = self.client
        if c and c.id == phone_id:
            c.set_sound(self.store.allowed(phone_id, "sound"))
            threading.Thread(target=self._tell_allowed, args=(c,), daemon=True).start()

    def _tell_allowed(self, c):
        try:
            c.ch.send(ALLOWED, json.dumps({k: self.store.allowed(c.id, k) for k in PERMS}).encode())
        except OSError:
            pass

    @staticmethod
    def send_clip(c, text):
        try:
            c.ch.send(CLIP, text.encode("utf-8", "ignore")[:1_000_000])
        except OSError:
            pass

    @staticmethod
    def _goodbye(c, why):
        # Closing at once would throw the goodbye away, and the phone would simply come back: let it hang up first.
        c.leaving = True
        if c.streamer:
            c.streamer.stop()
        if c.pointer:
            c.pointer.running = False
        c.set_sound(False)

        def go():  # a stuck phone must not hold up the window
            try:
                c.ch.send(GOODBYE, why.encode())
                c.gone.wait(1)
            except OSError:
                pass
            c.close()
        threading.Thread(target=go, daemon=True).start()
        c.gone.wait(0.5)

    # -- finding each other
    def _accept(self):
        while self.running:
            try:
                s, addr = self.lsock.accept()
            except OSError:
                if self.running:
                    time.sleep(0.2)
                continue
            if not is_local(addr[0]) or not self.slots.acquire(blocking=False):
                s.close()
                continue
            threading.Thread(target=self._serve, args=(s, addr[0]), daemon=True).start()

    def _beacon(self):
        """Broadcast who we are once a second. A phone that wants us answers with a port to dial:
        that way it works even when Windows Firewall blocks incoming connections."""
        msg = json.dumps({"pcr": 1, "id": self.store.s["id"], "name": self.name, "port": self.port}).encode()
        socks, refresh = [], 0.0
        while self.running:
            if time.monotonic() > refresh:
                for s in socks:
                    s.close()
                socks, refresh = [], time.monotonic() + 30
                for ip in lan_ips():
                    try:
                        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        s.bind((ip, 0))
                        s.setblocking(False)
                        socks.append(s)
                    except OSError:
                        pass
            for s in socks:
                try:
                    s.sendto(msg, ("255.255.255.255", self.beacon_port))
                    # some routers only pass on the network's own broadcast address
                    s.sendto(msg, (s.getsockname()[0].rsplit(".", 1)[0] + ".255", self.beacon_port))
                except OSError:
                    refresh = 0
            for _ in range(10):
                time.sleep(0.1)
                for s in socks:
                    try:
                        data, addr = s.recvfrom(512)
                        m = json.loads(data)
                        if m.get("want") == self.store.s["id"] and not self.dialing and is_local(addr[0]) \
                                and self.slots.acquire(blocking=False):
                            self.dialing = True
                            threading.Thread(target=self._dial, args=(addr[0], m.get("port")), daemon=True).start()
                    except (OSError, ValueError, AttributeError):
                        pass
        for s in socks:
            s.close()

    def _dial(self, ip, port):
        try:
            s = socket.create_connection((ip, int(port)), timeout=2)
        except (OSError, OverflowError, TypeError, ValueError):
            self.slots.release()
            return
        finally:
            self.dialing = False
        self._serve(s, ip)

    # -- one phone
    def _handshake(self, s, ip):
        s.settimeout(5)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        digits, letters, mode_now = self.store.s["digits"], self.store.s["letters"], self.store.code_mode()
        info = json.dumps({"id": self.store.s["id"], "name": self.name, "digits": digits, "letters": letters,
                           "mode": mode_now, "v": VERSION}).encode()
        priv = ec.generate_private_key(ec.SECP256R1())
        hello = (b"PCR1" + struct.pack(">H", len(info)) + info + os.urandom(16)
                 + priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
        s.sendall(hello)
        mode = recv_exact(s, 1)
        phone_id = recv_exact(s, 16)
        pid = phone_id.hex()

        def shared(point):
            return priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point))

        if mode in (b"\x01", b"\x04"):
            nc, pk = recv_exact(s, 16), recv_exact(s, 65)
            proof = recv_exact(s, 32)
            t = hashlib.sha256(hello + mode + phone_id + nc + pk).digest()
            key = self.store.key(pid)
            if key is None or not hmac.compare_digest(proof, mac(key, b"client", t)):
                s.sendall(b"\x00")
                raise PermissionError("unknown phone")
            c, now = self.client, time.monotonic()
            back = mode == b"\x04" and self.paused.get(pid, 0) > now
            if not (back or self.store.trusted(pid) or self.dropped.get(pid, 0) > now or (c and c.id == pid)):
                self.again[pid] = now + 300
                s.sendall(b"\x06")
                raise PermissionError("code needed again")
            secret = shared(pk)
            name = self.store.phones().get(pid, "Phone")
        elif mode == b"\x02":
            commit = recv_exact(s, 32)
            raw = recv_exact(s, recv_exact(s, 1)[0])
            n2 = os.urandom(16)
            s.sendall(n2)
            reveal = recv_exact(s, 81)
            if not self._may_pair(pid) or mode_now == "own":
                s.sendall(b"\x04")
                raise PermissionError("new phones are not allowed")
            if not hmac.compare_digest(hashlib.sha256(reveal).digest(), commit):
                raise PermissionError("bad commitment")
            secret = shared(reveal[16:])
            t = hashlib.sha256(hello + mode + phone_id + commit + bytes([len(raw)]) + raw + n2 + reveal).digest()
            name = clean(raw.decode("utf-8", "ignore"))
            trust = self._ask(s, ip, name, make_code(t, digits, letters), mode_now != "none")
            key = mac(secret, b"pair", t)
            self.store.add(pid, name, key)
            if trust:
                self.store.set(pid, trust=True)
            name = self.store.phones().get(pid, name)
        elif mode == b"\x03":
            raw = recv_exact(s, recv_exact(s, 1)[0])
            a = recv_exact(s, srp.SIZE)
            now = time.monotonic()
            if not self._may_pair(pid) or mode_now != "own" or now < self.locked_until:
                s.sendall(b"\x05" if now < self.locked_until else b"\x04")
                raise PermissionError("not now")
            with self.lock:  # count the try before it is made, so parallel guesses do not slip through
                self.wrong += 1
                if self.wrong >= 5:  # 1, 2, 4 ... 60 minutes; phones that are already paired are not affected
                    self.locked_until = now + min(60 * 2 ** min(self.wrong - 5, 6), 3600)
            half = srp.Server(self.store.own_code())
            s.sendall(b"\x01" + half.salt + half.B)
            mine, proof = recv_exact(s, 81), recv_exact(s, 32)
            t = hashlib.sha256(hello + mode + phone_id + bytes([len(raw)]) + raw + a + half.salt + half.B + mine).digest()
            sec = half.secret(a)
            if not hmac.compare_digest(proof, mac(sec, b"client", t)):
                s.sendall(b"\x02")
                raise PermissionError("wrong code")
            with self.lock:
                self.wrong, self.locked_until = 0, 0.0
            secret = shared(mine[16:])
            name = clean(raw.decode("utf-8", "ignore"))
            key = mac(sec, b"pair", secret, t)
            self.store.add(pid, name, key)
            name = self.store.phones().get(pid, name)
        else:
            raise PermissionError("bad hello")
        s.sendall(b"\x01" + mac(key, b"server", t))
        prk = mac(key, secret, t)
        return Client(Channel(s, mac(prk, b"s2c"), mac(prk, b"c2s")), pid, name)

    def _may_pair(self, pid):
        """New phones if allowed; a known one that was just told to give the code again, always."""
        return self.store.s["pairing"] or self.again.get(pid, 0) > time.monotonic()

    def _ask(self, s, ip, name, code, ask_code):
        now = time.monotonic()
        if self.ignore.get(ip, 0) > now or not self.pairing.acquire(blocking=False):
            s.sendall(b"\x03")
            raise PermissionError("busy")
        try:
            req = PairRequest(name, ip, code, ask_code)
            self.on_pair(req)
            while not req.done.wait(0.3) and self.running and time.monotonic() < now + PAIR_SECONDS:
                if select.select([s], [], [], 0)[0]:  # the phone has nothing to say now: it hung up
                    req.gone = True
                    raise ConnectionError("phone gave up")
            if not req.ok:
                req.gone = True
                self.ignore[ip] = time.monotonic() + 20
                s.sendall(b"\x02")
                raise PermissionError("refused")
            return req.trust
        finally:
            self.pairing.release()

    def _serve(self, s, ip):
        c = inj = None
        left = paused = False
        try:
            try:
                c = self._handshake(s, ip)
            finally:
                self.slots.release()
            s.settimeout(8)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
            inj = self.injector(self.cfg()["rect"])

            def on_config(cfg, vw, vh):
                inj.rect = cfg["rect"]
                c.ch.send(CONFIG, json.dumps({"w": cfg["rect"][2], "h": cfg["rect"][3], "vw": vw, "vh": vh,
                                              "fps": cfg["fps"]}).encode())
            c.streamer = Streamer(lambda: {**self.cfg(), "see": self.store.allowed(c.id, "see")}, on_config, lambda d: c.ch.send(VIDEO, d),
                                  lambda b: c.ch.send(BLOCKED, bytes([b])))
            c.pointer = Pointer(lambda: inj.rect,
                                lambda hx, hy, w, h, px: c.ch.send(SHAPE, struct.pack(">hhBB", hx, hy, w, h) + zlib.compress(px)),
                                lambda on, shown, x, y: c.ch.send(POINTER, struct.pack(">BHH", on | shown << 1, x, y)))
            with self.lock:  # a newer phone (or the same one, back again) takes over
                old, self.client = self.client, c
            if old:
                self._goodbye(old, "" if old.id == c.id else "Another phone connected to this PC.")
            self.store.seen(c.id)
            print("connected:", c.name, ip)
            self.on_state(c.name)
            self._tell_allowed(c)
            c.streamer.start()
            c.pointer.start()
            # a connected phone keeps the PC and its screen awake, like someone sitting there
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)
            while self.running and (self.client is c or c.leaving):
                kind, p = c.ch.recv()
                if c.leaving:
                    inj.release()
                elif kind in inject.MOUSE_KINDS:
                    if self.store.allowed(c.id, "mouse"):
                        inj.handle(kind, p)
                    else:
                        inj.release()
                elif kind in inject.TYPE_KINDS:
                    if self.store.allowed(c.id, "type"):
                        inj.handle(kind, p)
                elif kind in (COPY, PASTE):
                    if self.store.allowed(c.id, "clip"):
                        if kind == COPY:
                            inj.handle(inject.KEY, bytes([0x43, inject.CTRL]))
                            time.sleep(0.25)  # the program needs a moment to fill the clipboard
                            self.on_clip(c, None)
                        else:
                            done = threading.Event()
                            self.on_clip(done, p.decode("utf-8", "ignore"))
                            if done.wait(2):
                                inj.handle(inject.KEY, bytes([0x56, inject.CTRL]))
                elif kind == WANT_SOUND:
                    c.want_sound = p == b"\x01"
                    c.set_sound(self.store.allowed(c.id, "sound"))
                elif kind == STATS:
                    c.stats = json.loads(p)
                    st = c.streamer
                    print(f"phone: {c.stats}  pc: delay {st.delay * 1000:.0f} ms, best {st.best * 1000:.0f} ms, level {st.level}")
                elif kind == ACK:
                    c.streamer.ack()
                elif kind == KEYFRAME:
                    c.streamer.want_key = True
                elif kind == BYE:
                    left, paused = True, p == b"\x01"
                    break
        except Exception as e:
            print("connection ended:", ip, repr(e))
        finally:
            if inj:
                inj.release()
            if c:
                c.gone.set()
                c.close()
                with self.lock:
                    mine = self.client is c
                    if mine:
                        self.client = None
                        self.paused.pop(c.id, None)
                        if left:
                            self.dropped.pop(c.id, None)
                            if paused:
                                self.paused[c.id] = time.monotonic() + PAUSE_SECONDS
                        else:
                            self.dropped[c.id] = time.monotonic() + DROP_SECONDS
                if mine:
                    self.on_state("")
            s.close()

    def _pinger(self):
        while self.running:
            time.sleep(2)
            c = self.client
            if c:
                try:
                    c.ch.send(PING)
                except OSError:
                    c.close()
