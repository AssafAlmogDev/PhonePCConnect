package com.pcremote

import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.view.Surface

/** H.264 -> Surface with as little buffering as the phone allows. feed() is called from the link thread. */
class VideoDecoder(private val surface: Surface, private val needKeyframe: () -> Unit) {
    private var codec: MediaCodec? = null
    private var out: Thread? = null
    private var cfg: Config? = null
    @Volatile private var broken = false
    private var pts = 0L
    private val fedAt = java.util.concurrent.ConcurrentHashMap<Long, Long>()
    /** For the PC's log: pictures shown so far, and how long the decoder takes. */
    @Volatile var shown = 0; private set
    @Volatile var ms = 0f; private set
    private var asked = 0L

    @Synchronized fun configure(c: Config?) {
        stop()
        cfg = c
    }

    @Synchronized fun feed(data: ByteArray) {
        val c = cfg ?: return
        if (broken) stop()
        val key = hasSps(data)
        if (codec == null) {
            if (!key) return askKey()
            start(c)
        }
        val mc = codec ?: return
        try {
            val i = mc.dequeueInputBuffer(30_000)
            if (i < 0) return askKey()
            val buf = mc.getInputBuffer(i)!!
            if (data.size > buf.capacity()) {
                mc.queueInputBuffer(i, 0, 0, 0, 0)
                return askKey()
            }
            buf.clear()
            buf.put(data)
            pts += 1_000_000L / c.fps
            fedAt[pts] = System.nanoTime()
            mc.queueInputBuffer(i, 0, data.size, pts, 0)
        } catch (e: IllegalStateException) {
            broken = true
            askKey()
        }
    }

    private fun askKey() {
        val now = System.nanoTime()
        if (now - asked > 300_000_000L) { asked = now; needKeyframe() }
    }

    private fun start(c: Config) {
        broken = false
        var mc = open(c, true)
        if (mc == null) mc = open(c, false)
        if (mc == null) { askKey(); return }
        codec = mc
        val m = mc
        out = Thread({
            val info = MediaCodec.BufferInfo()
            try {
                while (true) {
                    val i = m.dequeueOutputBuffer(info, 100_000)
                    if (i < 0) continue
                    // Only the newest picture counts: skip any that queued up behind it.
                    var newest = i
                    var at = info.presentationTimeUs
                    while (true) {
                        val j = m.dequeueOutputBuffer(info, 0)
                        if (j < 0) break
                        m.releaseOutputBuffer(newest, false)
                        newest = j
                        at = info.presentationTimeUs
                    }
                    m.releaseOutputBuffer(newest, true)
                    shown++
                    fedAt.remove(at)?.let { ms += ((System.nanoTime() - it) / 1e6f - ms) * 0.1f }
                    if (fedAt.size > 100) fedAt.clear()
                }
            } catch (e: IllegalStateException) {
                if (codec === m) broken = true  // stop() clears codec first, so this was a real failure
            }
        }, "decoder").also { it.start() }
    }

    private fun open(c: Config, lowLatency: Boolean): MediaCodec? {
        var mc: MediaCodec? = null
        return try {
            mc = MediaCodec.createDecoderByType("video/avc")
            val f = MediaFormat.createVideoFormat("video/avc", c.vw, c.vh)
            f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, maxOf(2_000_000, c.vw * c.vh))
            if (lowLatency) {
                f.setInteger(MediaFormat.KEY_PRIORITY, 0)
                if (Build.VERSION.SDK_INT >= 30) f.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            }
            mc.configure(f, surface, null, 0)
            mc.start()
            mc
        } catch (e: Exception) {
            mc?.release()
            null
        }
    }

    @Synchronized fun stop() {
        val mc = codec ?: return
        codec = null
        runCatching { mc.stop() }
        out?.join(500)
        out = null
        runCatching { mc.release() }
        broken = false
    }

    companion object {
        /** Our encoder puts the stream header (SPS, type 7) in front of every keyframe. */
        fun hasSps(d: ByteArray): Boolean {
            for (i in 0 until minOf(d.size - 3, 256))
                if (d[i].toInt() == 0 && d[i + 1].toInt() == 0 && d[i + 2].toInt() == 1 && (d[i + 3].toInt() and 31) == 7) return true
            return false
        }
    }
}
