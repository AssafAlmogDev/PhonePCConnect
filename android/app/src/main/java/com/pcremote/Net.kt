package com.pcremote

import org.json.JSONObject
import java.io.DataInputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketAddress
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

const val PORT = 47821
const val BEACON_PORT = 47822

/** What Android knows about the network. bind = force a socket onto Wi-Fi (not mobile data or a VPN). */
open class Net {
    open fun localIp(): String? = null
    open fun bind(s: Any) {}
}

class Pc(val id: String, val name: String, val ip: String, val port: Int)

/** First thing the PC says on a connection. raw = the exact bytes, they are part of the pairing check. */
class Hello(val raw: ByteArray, val id: String, val name: String, val point: ByteArray, val digits: Int, val letters: Boolean, val version: Int, val mode: String)

object Lan {
    fun dial(net: Net, ip: String, port: Int, timeout: Int): Socket? {
        val s = Socket()
        return try {
            net.bind(s)
            s.connect(InetSocketAddress(InetAddress.getByName(ip), port), timeout)
            s
        } catch (e: Exception) {
            s.close()
            null
        }
    }

    fun readHello(i: DataInputStream): Hello {
        val head = ByteArray(6).also { i.readFully(it) }
        if (String(head, 0, 4) != "PCR1") throw java.io.IOException("not PC Remote")
        val n = (head[4].toInt() and 255 shl 8) or (head[5].toInt() and 255)
        val rest = ByteArray(n + 16 + 65).also { i.readFully(it) }
        val o = JSONObject(String(rest, 0, n))
        return Hello(head + rest, o.getString("id"), o.getString("name"), rest.copyOfRange(n + 16, rest.size),
            o.optInt("digits", 6).coerceIn(4, 20), o.optBoolean("letters"), o.optInt("v", 1), o.optString("mode", "digits"))
    }

    /** Is there a PC Remote at this address? */
    fun ask(net: Net, ip: String, port: Int, timeout: Int): Pc? = dial(net, ip, port, timeout)?.use {
        runCatching {
            it.soTimeout = 1500
            val h = readHello(DataInputStream(it.getInputStream()))
            Pc(h.id, h.name, ip, port)
        }.getOrNull()
    }
}

/** Listens for the PCs' once-a-second announcement. */
class Ears(net: Net, port: Int) {
    private val udp = DatagramSocket(null as SocketAddress?).apply {
        reuseAddress = true
        broadcast = true
        bind(InetSocketAddress(port))
        net.bind(this)
    }

    fun hear(ms: Int): Pair<Pc, SocketAddress>? = try {
        udp.soTimeout = ms
        val p = DatagramPacket(ByteArray(512), 512)
        udp.receive(p)
        val m = JSONObject(String(p.data, 0, p.length))
        if (m.optInt("pcr") != 1) null
        else Pc(m.getString("id"), m.getString("name"), p.address.hostAddress!!, m.getInt("port")) to p.socketAddress
    } catch (e: java.net.SocketTimeoutException) {
        null
    } catch (e: org.json.JSONException) {
        null
    }

    /** The PC's firewall blocks us: ask the PC to connect to the phone instead. */
    fun callMe(pc: Pc, to: SocketAddress): Socket? = ServerSocket(0).use { l ->
        l.soTimeout = 2500
        val ask = JSONObject().put("want", pc.id).put("port", l.localPort).toString().toByteArray()
        udp.send(DatagramPacket(ask, ask.size, to))
        try { l.accept() } catch (e: java.net.SocketTimeoutException) { null }
    }

    fun close() = udp.close()
}

/** Finds PCs for the start screen until stop(). found() is called from worker threads, also again for a known PC. */
class Finder(private val net: Net, private val found: (Pc) -> Unit, private val port: Int = PORT, private val beaconPort: Int = BEACON_PORT) {
    @Volatile private var running = true
    @Volatile private var ears: Ears? = null
    @Volatile private var heard = false

    fun start() {
        Thread({
            while (running) try {
                val e = ears ?: Ears(net, beaconPort).also { ears = it }
                if (!running) e.close()
                e.hear(1500)?.let { if (running) { heard = true; found(it.first) } }
            } catch (e: Exception) {
                ears?.close(); ears = null
                if (running) runCatching { Thread.sleep(500) }
            }
        }, "ears").start()
        // Some routers and phones swallow announcements, so also knock on every address of our own home network.
        Thread({
            runCatching { Thread.sleep(2500) }
            while (running) {
                if (!heard) scan()
                runCatching { Thread.sleep(6000) }
            }
        }, "scan").start()
    }

    private fun scan() {
        val base = (net.localIp() ?: return).substringBeforeLast('.') + "."
        val pool = Executors.newFixedThreadPool(48)
        for (i in 1..254) pool.execute {
            if (running) Lan.ask(net, base + i, port, 800)?.let { if (running) found(it) }
        }
        pool.shutdown()
        runCatching { pool.awaitTermination(20, TimeUnit.SECONDS) }
    }

    fun stop() {
        running = false
        ears?.close()
    }
}
