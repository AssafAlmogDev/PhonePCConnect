package com.pcremote

import java.io.File

/** The phone's real network code on a desktop, driven by pc/test_e2e.py: one command per line on stdin, events on stdout. */
object LinkMain {
    @JvmStatic fun main(a: Array<String>) {
        val port = a[0].toInt(); val beacon = a[1].toInt()
        val net = object : Net() { override fun localIp(): String? = System.getProperty("me") }
        val id = ByteArray(16) { 7 }
        var key: ByteArray? = null; var link: Link? = null; var pc: Pc? = null; var frames = 0; var resume = false; var slow = 0L; var heard = 0; var sounds = 0
        val out = File(a[2]).outputStream()
        fun say(s: String) = synchronized(System.out) { println(s.replace("\n", " ")); System.out.flush() }
        val ev = object : Link.Events {
            override fun onStatus(text: String) = say("status $text")
            override fun onCode(code: String) = say("code $code")
            override fun onAskCode(wrong: Boolean) = say("askcode $wrong")
            override fun onAskAllow() = say("askallow")
            override fun onPaired(k: ByteArray) { key = k; say("paired") }
            override fun onForgotten() { key = null; say("forgotten") }
            override fun onConfig(c: Config) = say("config ${c.w} ${c.h} ${c.vw} ${c.vh} ${c.fps}")
            override fun onVideo(data: ByteArray) { if (slow > 0) Thread.sleep(slow); if (frames++ == 0) say("video " + VideoDecoder.hasSps(data)); out.write(data) }
            override fun onBlocked(on: Boolean) = say("blocked $on")
            override fun onLost() = say("lost")
            override fun onShape(hotX: Int, hotY: Int, w: Int, h: Int, rgba: ByteArray) = say("shape $w $h")
            override fun onPointer(here: Boolean, shown: Boolean, x: Float, y: Float) = say("pointer $here $shown $x $y")
            override fun onAllowed(see: Boolean, off: List<String>) = say("allowed $see $off")
            override fun onSound(pcm: ByteArray) { if (heard == 0 && pcm.any { it.toInt() != 0 }) { heard = pcm.size; say("sound ${pcm.size}") } ; sounds += pcm.size }
            override fun onClip(text: String) = say("clip $text")
            override fun onEnd(text: String) = say("end $text")
        }
        for (line in generateSequence(::readLine)) {
            val w = line.split(" ", limit = 2); val p = w.getOrElse(1) { "" }.split(" ")
            when (w[0]) {
                "find" -> { lateinit var f: Finder; f = Finder(net, { if (pc == null) { pc = it; say("found ${it.name} ${it.ip} ${it.port}") }; f.stop() }, port, beacon); f.start() }
                "wrongport" -> pc = pc!!.let { Pc(it.id, it.name, it.ip, 1) }
                "badkey" -> key = ByteArray(32)
                "connect" -> link = Link(pc!!, id, "Test phone", key, net, ev, beacon, resume).also { it.start() }
                "close" -> { link!!.close(); say("closed") }
                "minimise" -> { resume = link!!.resume; link!!.close(true); say("closed") }
                "fresh" -> resume = false
                "die" -> Runtime.getRuntime().halt(1)
                "frames" -> say("frames $frames")
                "move" -> link!!.move(p[0].toFloat(), p[1].toFloat())
                "button" -> link!!.button(p[0] == "R", p[1] == "down", p[2].toInt(), p[3].toFloat(), p[4].toFloat())
                "scroll" -> link!!.scroll(p[0].toInt(), p[1].toInt())
                "text" -> link!!.text(w[1].replace("\\n", "\n"))
                "key" -> link!!.key(p[0].toInt(16), p[1].toInt())
                "give" -> link!!.giveCode(w[1])
                "sound" -> link!!.sound(p[0] == "1")
                "sounds" -> say("sounds $sounds")
                "slow" -> slow = p[0].toLong()
                "rel" -> link!!.relative(p[0].toInt(), p[1].toInt())
                "copy" -> link!!.copy()
                "paste" -> link!!.paste(w[1])
                "stats" -> link!!.stats("{\"test\":1}")
                "char" -> link!!.char(p[0][0], p[1].toInt())
            }
        }
        out.close(); System.exit(0)
    }
}
