package com.pcremote

import org.json.JSONObject
import java.io.DataInputStream
import java.io.EOFException
import java.math.BigInteger
import java.net.Socket
import java.nio.ByteBuffer
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.X509EncodedKeySpec
import java.util.concurrent.Executors
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

class Config(val w: Int, val h: Int, val vw: Int, val vh: Int, val fps: Int)

/** One PC: connects (again and again until close), pairs, receives the picture, sends input. Protocol: see pc/server.py. */
open class Link(
    private val pc: Pc,
    private val phoneId: ByteArray,
    private val phoneName: String,
    @Volatile private var key: ByteArray?,
    private val net: Net,
    private val events: Events,
    private val beaconPort: Int = BEACON_PORT,
    /** Was connected, and the user has not left since: the PC then does not ask for the code again. */
    @Volatile var resume: Boolean = false,
) {
    interface Events {
        fun onStatus(text: String)
        /** Show these digits: the user types them on the PC. */
        fun onCode(code: String)
        /** The PC wants the code its owner chose: call giveCode(). wrong = the last one was not it. */
        fun onAskCode(wrong: Boolean)
        /** The PC only asks Allow or No. */
        fun onAskAllow()
        fun onPaired(key: ByteArray)
        fun onForgotten()
        fun onConfig(c: Config)
        fun onVideo(data: ByteArray)
        fun onBlocked(on: Boolean)
        fun onLost()
        fun onShape(hotX: Int, hotY: Int, w: Int, h: Int, rgba: ByteArray)
        /** here = the pointer is on the streamed screen; shown = Windows shows a pointer at all (games hide it). */
        fun onPointer(here: Boolean, shown: Boolean, x: Float, y: Float)
        fun onAllowed(see: Boolean, off: List<String>)
        fun onClip(text: String)
        /** 48 kHz stereo 16-bit samples. */
        fun onSound(pcm: ByteArray)
        /** Over for good; the link does not try again. */
        fun onEnd(text: String)
    }

    private class Over(text: String) : Exception(text)

    @Volatile private var running = true
    @Volatile private var socket: Socket? = null
    @Volatile private var tx: Sealer? = null
    @Volatile private var ears: Ears? = null
    /** Nobody wants to hear from a link that was closed. */
    private val ev get() = if (running) events else null
    private val codes = java.util.concurrent.LinkedBlockingQueue<String>()
    private var typed: String? = null
    private class NeedCode : Exception()
    private class Again : Exception()

    fun giveCode(c: String) { codes.add(c) }

    private val thread = Thread({ loop() }, "link")

    // Android forbids network writes on the UI thread, and input must stay in order.
    private val sender = Executors.newSingleThreadExecutor()

    fun start() = thread.start()

    /** minimised: the user will be back. */
    fun close(minimised: Boolean = false) {
        running = false
        runCatching { sender.execute {
            // Closing with unread video in the pipe would throw our goodbye away: keep reading until the PC hangs up.
            send(BYE, if (minimised) byteArrayOf(1) else ByteArray(0))
            runCatching { thread.join(700) }
            stop()
        } }
        sender.shutdown()
        ears?.close()
        thread.interrupt()
        if (tx == null) runCatching { socket?.close() }
    }

    private fun stop() { runCatching { socket?.close() } }

    fun requestKeyframe() = send(KEYFRAME)

    private fun post(kind: Int, data: ByteArray) { if (tx != null) runCatching { sender.execute { send(kind, data) } } }

    open fun move(x: Float, y: Float) = post(20, ByteBuffer.allocate(4).putShort(unit(x)).putShort(unit(y)).array())

    open fun button(right: Boolean, down: Boolean, mods: Int, x: Float, y: Float) = post(21, ByteBuffer.allocate(7)
        .put(if (right) 1 else 0).put(if (down) 1 else 0).put(mods.toByte()).putShort(unit(x)).putShort(unit(y)).array())

    open fun scroll(dx: Int, dy: Int) = post(22, ByteBuffer.allocate(4).putShort(dx.toShort()).putShort(dy.toShort()).array())

    open fun text(s: String) { for (part in s.chunked(4000)) post(23, part.toByteArray()) }

    open fun key(vk: Int, mods: Int) = post(24, byteArrayOf(vk.toByte(), mods.toByte()))

    open fun char(c: Char, mods: Int) = post(25, byteArrayOf(mods.toByte()) + c.toString().toByteArray())

    /** Plain movement in PC pixels, for games that hide the pointer. */
    open fun relative(dx: Int, dy: Int) = post(26, ByteBuffer.allocate(4).putShort(dx.toShort()).putShort(dy.toShort()).array())
    open fun copy() = post(14, ByteArray(0))
    open fun paste(s: String) = post(15, s.take(200_000).toByteArray())
    open fun sound(on: Boolean) = post(16, byteArrayOf(if (on) 1 else 0))
    fun stats(json: String) = post(13, json.toByteArray())

    private fun unit(v: Float) = (v * 65535).toInt().coerceIn(0, 65535).toShort()

    private fun send(kind: Int, data: ByteArray = ByteArray(0)) {
        val s = socket ?: return
        val t = tx ?: return
        runCatching {
            synchronized(t) {
                val ct = t.seal(byteArrayOf(kind.toByte()) + data)
                s.getOutputStream().write(ByteBuffer.allocate(4 + ct.size).putInt(ct.size).put(ct).array())
            }
        }
    }

    private fun loop() {
        ev?.onStatus("Connecting to ${pc.name}…")
        while (running) {
            try {
                val s = connect()
                if (s == null) {
                    if (running) ev?.onStatus("Can't reach ${pc.name}.\nIs PC Remote open on it, and is this phone on the same Wi-Fi?\n\nStill trying…")
                    continue
                }
                socket = s
                if (!running) s.close()
                session(s)
            } catch (e: Over) {
                ev?.onEnd(e.message!!)
                running = false
            } catch (e: Again) {
                key = null  // for now; the saved key is replaced when the code was right
                typed = null
            } catch (e: NeedCode) {
                runCatching { socket?.close() }
                val wrong = typed != null
                codes.clear()
                ev?.onAskCode(wrong)
                typed = runCatching { codes.take() }.getOrNull()
                if (running) ev?.onStatus("Checking the code…")
            } catch (e: Exception) {
                if (running) pause(500)
            } finally {
                runCatching { socket?.close() }
                socket = null
                tx = null
            }
        }
        ears?.close()
        sender.shutdown()
    }

    private fun pause(ms: Long) = runCatching { Thread.sleep(ms) }

    private fun connect(): Socket? {
        Lan.dial(net, pc.ip, pc.port, 1500)?.let { return it }
        // Firewall in the way, or the PC has a new address: wait until we hear it again.
        val e = ears ?: Ears(net, beaconPort).also { ears = it }
        val until = System.nanoTime() + 3_000_000_000
        while (running && System.nanoTime() < until) {
            val (p, from) = e.hear(1500) ?: continue
            if (p.id != pc.id) continue
            return Lan.dial(net, p.ip, p.port, 1500) ?: e.callMe(p, from)
        }
        return null
    }

    private fun session(s: Socket) {
        s.tcpNoDelay = true
        s.soTimeout = 6000
        val inp = DataInputStream(s.getInputStream().buffered(1 shl 16))
        val out = s.getOutputStream()
        val hello = Lan.readHello(inp)
        if (hello.id != pc.id) throw Over("A different PC answered at ${pc.ip}. Go back and pick yours again.")
        if (hello.version < 2) throw Over("${pc.name} runs an older PC Remote. Open the new PCRemote.exe on it.")
        val pair = KeyPairGenerator.getInstance("EC").run { initialize(ECGenParameterSpec("secp256r1")); generateKeyPair() }
        val secret = KeyAgreement.getInstance("ECDH").run { init(pair.private); doPhase(decode(hello.point), true); generateSecret() }
        val mine = random(16) + encode(pair.public as ECPublicKey)
        val old = key
        val name = phoneName.toByteArray().let { if (it.size > 200) it.copyOf(200) else it }
        val t: ByteArray
        val k: ByteArray
        if (old != null) {
            k = old
            val msg = byteArrayOf(if (resume && hello.version >= 3) 4 else 1) + phoneId + mine
            t = sha(hello.raw + msg)
            out.write(msg + hmac(k, "client".toByteArray() + t))
            val answer = inp.readByte().toInt()
            if (answer == 6) throw Again()
            if (answer != 1) {
                events.onForgotten()
                throw Over("${pc.name} doesn't know this phone any more. Tap it to pair again.")
            }
        } else if (hello.mode == "own") {
            val srp = Srp(typed ?: throw NeedCode())
            val msg = byteArrayOf(3) + phoneId + byteArrayOf(name.size.toByte()) + name + srp.public
            out.write(msg)
            when (inp.readByte().toInt()) {
                1 -> Unit
                5 -> throw Over("Too many wrong codes. Wait a few minutes and try again.")
                else -> throw Over(NO_NEW)
            }
            val salt = ByteArray(16).also { inp.readFully(it) }
            val b = ByteArray(384).also { inp.readFully(it) }
            val sec = srp.secret(salt, b)
            t = sha(hello.raw + msg + salt + b + mine)
            out.write(mine + hmac(sec, "client".toByteArray() + t))
            if (inp.readByte().toInt() != 1) throw NeedCode()
            typed = null
            k = hmac(sec, "pair".toByteArray() + secret + t)
        } else {
            val msg = byteArrayOf(2) + phoneId + sha(mine) + byteArrayOf(name.size.toByte()) + name
            out.write(msg)
            val n2 = ByteArray(16).also { inp.readFully(it) }
            out.write(mine)
            t = sha(hello.raw + msg + n2 + mine)
            k = hmac(secret, "pair".toByteArray() + t)
            if (hello.mode == "none") ev?.onAskAllow() else ev?.onCode(code(t, hello.digits, hello.letters))
            s.soTimeout = 130_000
            when (inp.readByte().toInt()) {
                1 -> Unit
                2 -> throw Over("Pairing was cancelled on the PC, or the code was wrong. Tap the PC to try again.")
                4 -> throw Over(NO_NEW)
                else -> throw Over("The PC is busy with another pairing. Wait a moment and try again.")
            }
            s.soTimeout = 6000
        }
        val proof = ByteArray(32).also { inp.readFully(it) }
        if (!MessageDigest.isEqual(proof, hmac(k, "server".toByteArray() + t)))
            throw Over("This is not the PC you paired with. Not connecting.")
        if (old == null) { key = k; events.onPaired(k) }
        resume = true
        val prk = hmac(k, secret + t)
        val rx = Sealer(hmac(prk, "s2c".toByteArray()))
        tx = Sealer(hmac(prk, "c2s".toByteArray()))
        ev?.onStatus("")
        try {
            while (true) {  // until the socket closes
                val n = inp.readInt()
                if (n < 17 || n > 32 shl 20) throw EOFException()
                val pt = rx.open(ByteArray(n).also { inp.readFully(it) })
                when (pt[0].toInt()) {
                    1 -> ev?.onConfig(JSONObject(String(pt, 1, pt.size - 1)).run {
                        Config(getInt("w"), getInt("h"), getInt("vw"), getInt("vh"), getInt("fps"))
                    })
                    2 -> { ev?.onVideo(pt.copyOfRange(1, pt.size)); send(ACK) }
                    3 -> send(3)
                    4 -> ev?.onBlocked(pt[1].toInt() != 0)
                    6 -> ByteBuffer.wrap(pt, 1, pt.size - 1).run {
                        val hx = short.toInt(); val hy = short.toInt(); val w = get().toInt() and 255; val h = get().toInt() and 255
                        val px = java.util.zip.InflaterInputStream(pt.inputStream(7, pt.size - 7)).readBytes()
                        if (w > 0 && h > 0 && px.size == w * h * 4) ev?.onShape(hx, hy, w, h, px)
                    }
                    7 -> ByteBuffer.wrap(pt, 1, 5).run {
                        val f = get().toInt()
                        ev?.onPointer(f and 1 != 0, f and 2 != 0, (short.toInt() and 65535) / 65535f, (short.toInt() and 65535) / 65535f)
                    }
                    8 -> JSONObject(String(pt, 1, pt.size - 1)).run {
                        val names = mapOf("mouse" to "mouse", "type" to "typing", "clip" to "copy and paste", "sound" to "sound")
                        ev?.onAllowed(optBoolean("see", true), names.filter { !optBoolean(it.key, true) }.values.toList())
                    }
                    10 -> ev?.onSound(pt.copyOfRange(1, pt.size))
                    9 -> ev?.onClip(String(pt, 1, pt.size - 1))
                    5 -> String(pt, 1, pt.size - 1).let { if (it.isNotEmpty()) throw Over(it) }
                }
            }
        } finally {
            tx = null
            ev?.onLost()
            if (running) ev?.onStatus("Connection lost. Looking for ${pc.name}…")
        }
    }

    private class Sealer(key: ByteArray) {
        private val k = SecretKeySpec(key, "AES")
        private val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        private var n = 0L

        private fun run(mode: Int, data: ByteArray): ByteArray {
            cipher.init(mode, k, GCMParameterSpec(128, ByteBuffer.allocate(12).putInt(0).putLong(n++).array()))
            return cipher.doFinal(data)
        }

        fun seal(d: ByteArray) = run(Cipher.ENCRYPT_MODE, d)
        fun open(d: ByteArray) = run(Cipher.DECRYPT_MODE, d)
    }

    companion object {
        private const val NO_NEW = "New phones are turned off on the PC. Tick \"Let new phones pair\" in its Advanced settings."
        private const val ACK = 10
        private const val KEYFRAME = 11
        private const val BYE = 12
        /** Fixed start of every P-256 public key in X.509 form; the 65-byte point follows. */
        private val X509 = "3059301306072a8648ce3d020106082a8648ce3d030107034200".chunked(2).map { it.toInt(16).toByte() }.toByteArray()

        fun random(n: Int) = ByteArray(n).also { SecureRandom().nextBytes(it) }
        private fun sha(d: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(d)
        private fun hmac(key: ByteArray, data: ByteArray): ByteArray =
            Mac.getInstance("HmacSHA256").run { init(SecretKeySpec(key, "HmacSHA256")); doFinal(data) }

        private fun code(t: ByteArray, n: Int, letters: Boolean): String {
            val h = sha("code".toByteArray() + t)
            var v = BigInteger(1, if (letters || n > 10) h else h.copyOf(8))
            val abc = if (letters) "ABCDEFGHJKMNPQRSTUVWXYZ23456789" else "0123456789"
            return CharArray(n).also { for (i in n - 1 downTo 0) { val (q, r) = v.divideAndRemainder(BigInteger.valueOf(abc.length.toLong())); it[i] = abc[r.toInt()]; v = q } }.concatToString()
        }

        private fun decode(point: ByteArray) = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(X509 + point))

        private fun encode(k: ECPublicKey): ByteArray {
            fun fixed(b: BigInteger) = b.toByteArray().let { a -> ByteArray(32).also { o ->
                val n = minOf(32, a.size); a.copyInto(o, 32 - n, a.size - n) } }
            return byteArrayOf(4) + fixed(k.w.affineX) + fixed(k.w.affineY)
        }
    }
}
